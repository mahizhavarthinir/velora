"""Phase 10J Warehouse, Inventory Adjustment, Inter-Warehouse Transfer, PO & Goods Receipt Service."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import uuid
from sqlalchemy import func
from database import db
from models.operations import (
    CenterInventory,
    FulfillmentCenter,
    PurchaseOrder,
    StockMovement,
    Supplier,
)
from models.product import Product
from models.supply_chain import GoodsReceipt, PO_STATUSES, StockTransfer, TRANSFER_STATUSES
from services.quick_commerce_service import (
    _INVENTORY_LOCK,
    _lock_center_inventory_row,
    _supports_for_update,
)


class SupplyChainError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _gen_number(prefix: str) -> str:
    return f"{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _lock_product_row(product_id: int) -> Product | None:
    q = Product.query.filter_by(id=product_id)
    if _supports_for_update():
        q = q.with_for_update()
    return q.first()


def get_warehouse_inventory_summary(center_id: int | None = None) -> list[dict]:
    """Return aggregate warehouse inventory & capacity utilization metrics via SQL."""
    centers = (
        [db.session.get(FulfillmentCenter, center_id)]
        if center_id
        else FulfillmentCenter.query.order_by(FulfillmentCenter.id.asc()).all()
    )
    out = []
    for c in centers:
        if not c:
            continue
        row = (
            db.session.query(
                func.count(CenterInventory.id),
                func.coalesce(func.sum(CenterInventory.stock_quantity), 0),
                func.coalesce(func.sum(CenterInventory.reserved_quantity), 0),
                func.coalesce(func.sum(CenterInventory.allocated_quantity), 0),
                func.coalesce(func.sum(CenterInventory.damaged_quantity), 0),
                func.coalesce(func.sum(CenterInventory.quarantined_quantity), 0),
                func.coalesce(func.sum(CenterInventory.in_transit_quantity), 0),
            )
            .filter(CenterInventory.fulfillment_center_id == c.id)
            .first()
        )
        phys = int(row[1] or 0)
        resv = int(row[2] or 0)
        alloc = int(row[3] or 0)
        dmg = int(row[4] or 0)
        quar = int(row[5] or 0)
        transit = int(row[6] or 0)
        cap = int(c.capacity_units) if c.capacity_units else None
        util_pct = round(((phys + quar) / cap) * 100.0, 2) if cap and cap > 0 else None
        out.append(
            {
                **c.to_dict(),
                "sku_count": int(row[0] or 0),
                "physical_stock": phys,
                "reserved_quantity": resv,
                "allocated_quantity": alloc,
                "available_quantity": max(0, phys - resv - alloc),
                "damaged_quantity": dmg,
                "quarantined_quantity": quar,
                "in_transit_quantity": transit,
                "capacity_utilization_pct": util_pct,
            }
        )
    return out


def adjust_inventory_with_audit(
    *,
    product_id: int,
    fulfillment_center_id: int | None,
    delta: int | None = None,
    set_quantity: int | None = None,
    reason: str = "",
    movement_type: str = "admin_adjustment",
    reorder_level: int | None = None,
    admin_user_id: int | None = None,
) -> dict:
    """Safely adjust global or warehouse stock with mandatory reason, row lock & full audit trail."""
    clean_reason = (reason or "").strip()[:255]
    if len(clean_reason) < 3:
        raise SupplyChainError("A stock adjustment reason (at least 3 characters) is mandatory.", 400)
    if delta is None and set_quantity is None:
        raise SupplyChainError("Specify either quantity delta or target physical stock.", 400)

    with _INVENTORY_LOCK:
        prod = _lock_product_row(product_id)
        if not prod:
            raise SupplyChainError("Product not found.", 404)

        if fulfillment_center_id is not None:
            center = db.session.get(FulfillmentCenter, fulfillment_center_id)
            if not center:
                raise SupplyChainError("Fulfilment centre not found.", 404)
            inv = _lock_center_inventory_row(fulfillment_center_id, product_id, create_missing=True)
            prev_qty = int(inv.stock_quantity or 0)
            committed = int(inv.reserved_quantity or 0) + int(inv.allocated_quantity or 0)
            if set_quantity is not None:
                target = int(set_quantity)
                qty_delta = target - prev_qty
            else:
                qty_delta = int(delta)
                target = prev_qty + qty_delta

            if target < 0:
                raise SupplyChainError("Negative stock is strictly prohibited.", 400)
            if target < committed:
                raise SupplyChainError(
                    f"Stock ({target}) cannot be reduced below reserved/allocated units ({committed}).",
                    400,
                )

            inv.stock_quantity = target
            if reorder_level is not None:
                if int(reorder_level) < 0:
                    raise SupplyChainError("Reorder level cannot be negative.", 400)
                inv.reorder_level = int(reorder_level)
            db.session.flush()
            mv = StockMovement(
                product_id=product_id,
                fulfillment_center_id=fulfillment_center_id,
                change_amount=qty_delta,
                previous_quantity=prev_qty,
                new_quantity=target,
                balance_after=inv.available_quantity,
                movement_type=movement_type,
                reference_type="admin_adjustment",
                reference_id=center.code,
                reason=clean_reason,
                notes=clean_reason,
                created_by_user_id=admin_user_id,
            )
            db.session.add(mv)
            db.session.commit()
            return {"scope": "warehouse", "inventory": inv.to_dict(), "movement": mv.to_dict()}

        # Global storefront product stock adjustment
        prev_qty = int(prod.stock or 0)
        committed = int(prod.reserved_stock or 0)
        if set_quantity is not None:
            target = int(set_quantity)
            qty_delta = target - prev_qty
        else:
            qty_delta = int(delta)
            target = prev_qty + qty_delta
        if target < 0:
            raise SupplyChainError("Negative stock is strictly prohibited.", 400)
        if target < committed:
            raise SupplyChainError(
                f"Stock ({target}) cannot drop below checkout reserved stock ({committed}).",
                400,
            )
        prod.stock = target
        db.session.flush()
        mv = StockMovement(
            product_id=product_id,
            fulfillment_center_id=None,
            change_amount=qty_delta,
            previous_quantity=prev_qty,
            new_quantity=target,
            balance_after=prod.available_stock,
            movement_type=movement_type,
            reference_type="global_adjustment",
            reference_id=str(product_id),
            reason=clean_reason,
            notes=clean_reason,
            created_by_user_id=admin_user_id,
        )
        db.session.add(mv)
        db.session.commit()
        return {"scope": "global", "product": prod.to_dict(), "movement": mv.to_dict()}


# ----------------- Inter-Warehouse Stock Transfers -----------------
def create_stock_transfer_request(
    *,
    from_center_id: int,
    to_center_id: int,
    product_id: int,
    quantity: int,
    reason: str,
    admin_user_id: int | None = None,
    idempotency_key: str | None = None,
) -> StockTransfer:
    clean_idem = (idempotency_key or "").strip()[:120] or None
    if clean_idem:
        existing = StockTransfer.query.filter_by(idempotency_key=clean_idem).first()
        if existing:
            return existing

    if from_center_id == to_center_id:
        raise SupplyChainError("Source and destination warehouses must be different.", 400)
    if int(quantity) <= 0:
        raise SupplyChainError("Transfer quantity must be at least 1.", 400)
    clean_reason = (reason or "").strip()[:255]
    if len(clean_reason) < 3:
        raise SupplyChainError("Transfer reason (3+ chars) is required.", 400)

    src = db.session.get(FulfillmentCenter, from_center_id)
    dst = db.session.get(FulfillmentCenter, to_center_id)
    prod = db.session.get(Product, product_id)
    if not src or not dst:
        raise SupplyChainError("Source or destination warehouse not found.", 404)
    if not dst.is_active:
        raise SupplyChainError("Destination warehouse must be active.", 400)
    if not prod:
        raise SupplyChainError("Product not found.", 404)

    src_inv = CenterInventory.query.filter_by(
        fulfillment_center_id=from_center_id, product_id=product_id
    ).first()
    avail = src_inv.available_quantity if src_inv else 0
    if avail < int(quantity):
        raise SupplyChainError(
            f"Insufficient available stock at '{src.name}' (Available: {avail}, Requested: {quantity}).",
            400,
        )

    tr = StockTransfer(
        transfer_number=_gen_number("TRF"),
        from_center_id=from_center_id,
        to_center_id=to_center_id,
        product_id=product_id,
        requested_quantity=int(quantity),
        status="Requested",
        reason=clean_reason,
        idempotency_key=clean_idem,
        requested_by_user_id=admin_user_id,
    )
    db.session.add(tr)
    db.session.commit()
    return tr


def review_stock_transfer(
    *, transfer_id: int, decision: str, admin_user_id: int | None = None, notes: str = ""
) -> StockTransfer:
    tr = db.session.get(StockTransfer, transfer_id)
    if not tr:
        raise SupplyChainError("Stock transfer not found.", 404)
    dec = (decision or "").strip().capitalize()
    if dec not in ("Approved", "Rejected", "Cancelled"):
        raise SupplyChainError("Decision must be 'Approved', 'Rejected', or 'Cancelled'.", 400)

    if dec == "Cancelled":
        if tr.status not in ("Requested", "Approved"):
            raise SupplyChainError(f"Cannot cancel transfer already in '{tr.status}' state.", 409)
        tr.status = "Cancelled"
        tr.discrepancy_notes = (notes or "Cancelled by admin")[:300]
        db.session.commit()
        return tr

    if tr.status != "Requested":
        raise SupplyChainError(f"Transfer is already in '{tr.status}' status.", 409)

    now = datetime.now(timezone.utc)
    if dec == "Approved":
        src_inv = CenterInventory.query.filter_by(
            fulfillment_center_id=tr.from_center_id, product_id=tr.product_id
        ).first()
        avail = src_inv.available_quantity if src_inv else 0
        if avail < int(tr.requested_quantity):
            raise SupplyChainError(
                f"Cannot approve: source available stock ({avail}) is below requested ({tr.requested_quantity}).",
                400,
            )
        tr.status = "Approved"
        tr.approved_by_user_id = admin_user_id
        tr.approved_at = now
    else:
        tr.status = "Rejected"
        tr.approved_by_user_id = admin_user_id
        tr.approved_at = now
        tr.discrepancy_notes = (notes or "Transfer request rejected.")[:300]

    db.session.commit()
    return tr


def dispatch_stock_transfer(
    *, transfer_id: int, mark_in_transit: bool = True, admin_user_id: int | None = None
) -> StockTransfer:
    """Deduct source stock atomically and move quantity into destination in-transit."""
    with _INVENTORY_LOCK:
        q = StockTransfer.query.filter_by(id=transfer_id)
        if _supports_for_update():
            q = q.with_for_update()
        tr = q.first()
        if not tr:
            raise SupplyChainError("Stock transfer not found.", 404)
        if tr.status in ("Dispatched", "In Transit", "Partially Received", "Received"):
            raise SupplyChainError(f"Duplicate dispatch blocked: transfer is already '{tr.status}'.", 409)
        if tr.status != "Approved":
            raise SupplyChainError(
                f"Transfer must be 'Approved' before dispatch (current: '{tr.status}').",
                400,
            )

        if tr.from_center_id < tr.to_center_id:
            src_inv = _lock_center_inventory_row(tr.from_center_id, tr.product_id, create_missing=False)
            dst_inv = _lock_center_inventory_row(tr.to_center_id, tr.product_id, create_missing=True)
        else:
            dst_inv = _lock_center_inventory_row(tr.to_center_id, tr.product_id, create_missing=True)
            src_inv = _lock_center_inventory_row(tr.from_center_id, tr.product_id, create_missing=False)

        qty = int(tr.requested_quantity)
        avail = src_inv.available_quantity if src_inv else 0
        if avail < qty:
            raise SupplyChainError(
                f"Insufficient available source stock for dispatch (Available: {avail}, Needed: {qty}).",
                400,
            )

        prev_src = int(src_inv.stock_quantity or 0)
        src_inv.stock_quantity = prev_src - qty
        dst_inv.in_transit_quantity = int(dst_inv.in_transit_quantity or 0) + qty
        now = datetime.now(timezone.utc)
        tr.dispatched_quantity = qty
        tr.status = "In Transit" if mark_in_transit else "Dispatched"
        tr.dispatched_by_user_id = admin_user_id
        tr.dispatched_at = now
        db.session.flush()

        db.session.add(
            StockMovement(
                product_id=tr.product_id,
                fulfillment_center_id=tr.from_center_id,
                change_amount=-qty,
                previous_quantity=prev_src,
                new_quantity=src_inv.stock_quantity,
                balance_after=src_inv.available_quantity,
                movement_type="transfer_dispatch_out",
                reference_type="stock_transfer",
                reference_id=tr.transfer_number,
                reason=tr.reason,
                notes=f"Dispatched {qty} units to centre #{tr.to_center_id}",
                created_by_user_id=admin_user_id,
            )
        )
        db.session.commit()
        return tr


def receive_stock_transfer(
    *,
    transfer_id: int,
    accepted_quantity: int,
    damaged_quantity: int = 0,
    discrepancy_notes: str = "",
    admin_user_id: int | None = None,
    idempotency_key: str | None = None,
) -> StockTransfer:
    """Receive full or partial transfer quantity into destination stock / damaged quarantine."""
    clean_idem = (idempotency_key or "").strip()[:80] or None
    if clean_idem:
        dup_mv = StockMovement.query.filter_by(
            reference_type="transfer_receipt_idem", reference_id=clean_idem
        ).first()
        if dup_mv:
            raise SupplyChainError("Duplicate transfer receipt blocked.", 409)

    acc = int(accepted_quantity or 0)
    dmg = int(damaged_quantity or 0)
    total_rec = acc + dmg
    if acc < 0 or dmg < 0 or total_rec <= 0:
        raise SupplyChainError("Received accepted + damaged quantities must be positive.", 400)

    with _INVENTORY_LOCK:
        q = StockTransfer.query.filter_by(id=transfer_id)
        if _supports_for_update():
            q = q.with_for_update()
        tr = q.first()
        if not tr:
            raise SupplyChainError("Stock transfer not found.", 404)
        if tr.status == "Received":
            raise SupplyChainError("Duplicate receipt blocked: transfer already fully received.", 409)
        if tr.status not in ("Dispatched", "In Transit", "Partially Received"):
            raise SupplyChainError(
                f"Cannot receive transfer in '{tr.status}' status.",
                400,
            )

        remaining_in_transit = max(
            0,
            int(tr.dispatched_quantity or 0)
            - int(tr.received_quantity or 0)
            - int(tr.damaged_quantity or 0),
        )
        if total_rec > remaining_in_transit:
            raise SupplyChainError(
                f"Receipt qty ({total_rec}) exceeds remaining in-transit quantity ({remaining_in_transit}).",
                400,
            )

        dst_inv = _lock_center_inventory_row(tr.to_center_id, tr.product_id, create_missing=True)
        dst_inv.in_transit_quantity = max(0, int(dst_inv.in_transit_quantity or 0) - total_rec)
        prev_dst = int(dst_inv.stock_quantity or 0)
        if acc > 0:
            dst_inv.stock_quantity = prev_dst + acc
        if dmg > 0:
            dst_inv.damaged_quantity = int(dst_inv.damaged_quantity or 0) + dmg
            dst_inv.quarantined_quantity = int(dst_inv.quarantined_quantity or 0) + dmg

        tr.received_quantity = int(tr.received_quantity or 0) + acc
        tr.damaged_quantity = int(tr.damaged_quantity or 0) + dmg
        if discrepancy_notes:
            tr.discrepancy_notes = discrepancy_notes.strip()[:300]

        new_rem = max(
            0,
            int(tr.dispatched_quantity or 0) - int(tr.received_quantity) - int(tr.damaged_quantity),
        )
        now = datetime.now(timezone.utc)
        tr.status = "Received" if new_rem == 0 else "Partially Received"
        tr.received_by_user_id = admin_user_id
        if new_rem == 0:
            tr.received_at = now
        db.session.flush()

        if acc > 0:
            db.session.add(
                StockMovement(
                    product_id=tr.product_id,
                    fulfillment_center_id=tr.to_center_id,
                    change_amount=acc,
                    previous_quantity=prev_dst,
                    new_quantity=dst_inv.stock_quantity,
                    balance_after=dst_inv.available_quantity,
                    movement_type="transfer_receipt_in",
                    reference_type="transfer_receipt_idem" if clean_idem else "stock_transfer",
                    reference_id=clean_idem or tr.transfer_number,
                    reason=discrepancy_notes or tr.reason,
                    notes=f"Accepted {acc} transfer units (damaged={dmg})",
                    created_by_user_id=admin_user_id,
                )
            )
        if dmg > 0:
            db.session.add(
                StockMovement(
                    product_id=tr.product_id,
                    fulfillment_center_id=tr.to_center_id,
                    change_amount=0,
                    previous_quantity=dst_inv.stock_quantity,
                    new_quantity=dst_inv.stock_quantity,
                    balance_after=dst_inv.available_quantity,
                    movement_type="transfer_damaged_quarantine",
                    reference_type="transfer_receipt_idem" if clean_idem and acc == 0 else "stock_transfer",
                    reference_id=clean_idem if (clean_idem and acc == 0) else tr.transfer_number,
                    reason=discrepancy_notes or "Transit damage quarantined",
                    notes=f"Quarantined {dmg} damaged transfer units (excluded from sellable stock)",
                    created_by_user_id=admin_user_id,
                )
            )
        db.session.commit()
        return tr


# ----------------- Purchase Orders & Goods Receipts -----------------
def create_purchase_order_record(
    *,
    supplier_id: int,
    product_id: int,
    quantity: int,
    unit_cost,
    fulfillment_center_id: int | None = None,
    expected_delivery_date: str | None = None,
    notes: str = "",
    submit: bool = False,
    admin_user_id: int | None = None,
) -> PurchaseOrder:
    sup = db.session.get(Supplier, supplier_id)
    if not sup or not sup.is_active:
        raise SupplyChainError("Active supplier not found.", 404)
    prod = db.session.get(Product, product_id)
    if not prod:
        raise SupplyChainError("Product not found.", 404)
    if fulfillment_center_id is not None:
        fc = db.session.get(FulfillmentCenter, fulfillment_center_id)
        if not fc:
            raise SupplyChainError("Target warehouse not found.", 404)
    if int(quantity) <= 0:
        raise SupplyChainError("Purchase order quantity must be positive.", 400)

    try:
        dec_cost = Decimal(str(unit_cost)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        raise SupplyChainError("Invalid unit cost value.", 400)
    if dec_cost < Decimal("0.00"):
        raise SupplyChainError("Unit cost cannot be negative.", 400)

    exp_dt = None
    if expected_delivery_date:
        try:
            exp_dt = datetime.strptime(expected_delivery_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise SupplyChainError("expected_delivery_date must use YYYY-MM-DD.", 400)

    po = PurchaseOrder(
        po_number=_gen_number("PO"),
        supplier_id=supplier_id,
        fulfillment_center_id=fulfillment_center_id,
        product_id=product_id,
        quantity=int(quantity),
        received_quantity=0,
        unit_cost=dec_cost,
        expected_delivery_date=exp_dt,
        status="Submitted" if submit else "Draft",
        notes=(notes or "").strip()[:300] or None,
        created_by_user_id=admin_user_id,
    )
    db.session.add(po)
    db.session.commit()
    return po


def transition_purchase_order(
    *, po_id: int, target_status: str, admin_user_id: int | None = None, notes: str = ""
) -> PurchaseOrder:
    po = db.session.get(PurchaseOrder, po_id)
    if not po:
        raise SupplyChainError("Purchase order not found.", 404)
    target = (target_status or "").strip()
    if target not in PO_STATUSES:
        raise SupplyChainError(f"Invalid PO status '{target}'.", 400)

    allowed_transitions = {
        "Draft": ("Submitted", "Cancelled"),
        "Submitted": ("Approved", "Rejected", "Cancelled"),
        "Approved": ("Cancelled",),
    }
    if target not in allowed_transitions.get(po.status, ()):
        raise SupplyChainError(
            f"Cannot transition Purchase Order from '{po.status}' to '{target}'.",
            409 if po.status == target else 400,
        )
    if target == "Cancelled" and int(po.received_quantity or 0) > 0:
        raise SupplyChainError("Cannot cancel a Purchase Order with goods already received.", 409)

    po.status = target
    if notes:
        po.notes = notes.strip()[:300]
    if target == "Approved":
        po.approved_by_user_id = admin_user_id
        po.approved_at = datetime.now(timezone.utc)
    db.session.commit()
    return po


def record_goods_receipt(
    *,
    po_id: int,
    received_quantity: int,
    accepted_quantity: int,
    damaged_quantity: int = 0,
    rejected_quantity: int = 0,
    inspection_notes: str = "",
    discrepancy_notes: str = "",
    admin_user_id: int | None = None,
    idempotency_key: str | None = None,
) -> GoodsReceipt:
    """Verify & record goods receipt against an Approved/Partially Received PO; updates stock ONLY for accepted units."""
    clean_idem = (idempotency_key or "").strip()[:120] or None
    if clean_idem:
        dup = GoodsReceipt.query.filter_by(idempotency_key=clean_idem).first()
        if dup:
            raise SupplyChainError(
                f"Duplicate goods receipt submission blocked (existing {dup.receipt_number}).",
                409,
            )

    rec = int(received_quantity or 0)
    acc = int(accepted_quantity or 0)
    dmg = int(damaged_quantity or 0)
    rej = int(rejected_quantity or 0)
    if rec <= 0 or acc < 0 or dmg < 0 or rej < 0:
        raise SupplyChainError("Quantities must be non-negative and received_quantity > 0.", 400)
    if (acc + dmg + rej) != rec:
        raise SupplyChainError(
            f"accepted ({acc}) + damaged ({dmg}) + rejected ({rej}) must equal received_quantity ({rec}).",
            400,
        )

    with _INVENTORY_LOCK:
        q = PurchaseOrder.query.filter_by(id=po_id)
        if _supports_for_update():
            q = q.with_for_update()
        po = q.first()
        if not po:
            raise SupplyChainError("Purchase order not found.", 404)
        if po.status == "Received":
            raise SupplyChainError("Duplicate receipt blocked: PO is already completely Received.", 409)
        if po.status not in ("Approved", "Partially Received"):
            raise SupplyChainError(
                f"Purchase Order must be 'Approved' or 'Partially Received' before goods receipt (current: '{po.status}').",
                400,
            )

        outstanding = max(0, int(po.quantity) - int(po.received_quantity or 0))
        if rec > outstanding:
            raise SupplyChainError(
                f"Received quantity ({rec}) exceeds PO outstanding quantity ({outstanding}).",
                400,
            )

        grn = GoodsReceipt(
            receipt_number=_gen_number("GRN"),
            purchase_order_id=po.id,
            supplier_id=po.supplier_id,
            fulfillment_center_id=po.fulfillment_center_id,
            product_id=po.product_id,
            received_quantity=rec,
            accepted_quantity=acc,
            damaged_quantity=dmg,
            rejected_quantity=rej,
            inspection_notes=(inspection_notes or "").strip()[:300] or None,
            discrepancy_notes=(discrepancy_notes or "").strip()[:300] or None,
            idempotency_key=clean_idem,
            received_by_user_id=admin_user_id,
        )
        db.session.add(grn)

        if po.product_id:
            if po.fulfillment_center_id:
                inv = _lock_center_inventory_row(po.fulfillment_center_id, po.product_id, create_missing=True)
                prev_qty = int(inv.stock_quantity or 0)
                if acc > 0:
                    inv.stock_quantity = prev_qty + acc
                if dmg > 0:
                    inv.damaged_quantity = int(inv.damaged_quantity or 0) + dmg
                    inv.quarantined_quantity = int(inv.quarantined_quantity or 0) + dmg
                db.session.flush()
                if acc > 0:
                    db.session.add(
                        StockMovement(
                            product_id=po.product_id,
                            fulfillment_center_id=po.fulfillment_center_id,
                            change_amount=acc,
                            previous_quantity=prev_qty,
                            new_quantity=inv.stock_quantity,
                            balance_after=inv.available_quantity,
                            movement_type="po_goods_receipt",
                            reference_type="goods_receipt",
                            reference_id=grn.receipt_number,
                            reason=inspection_notes or f"PO {po.po_number} goods receipt",
                            notes=f"Accepted {acc}, Damaged {dmg}, Rejected {rej}",
                            created_by_user_id=admin_user_id,
                        )
                    )
                if dmg > 0:
                    db.session.add(
                        StockMovement(
                            product_id=po.product_id,
                            fulfillment_center_id=po.fulfillment_center_id,
                            change_amount=0,
                            previous_quantity=inv.stock_quantity,
                            new_quantity=inv.stock_quantity,
                            balance_after=inv.available_quantity,
                            movement_type="po_damaged_quarantine",
                            reference_type="goods_receipt",
                            reference_id=grn.receipt_number,
                            reason=discrepancy_notes or "PO receipt damaged units quarantined",
                            notes=f"Quarantined {dmg} damaged units on {grn.receipt_number}",
                            created_by_user_id=admin_user_id,
                        )
                    )
            else:
                prod = _lock_product_row(po.product_id)
                if prod:
                    prev_qty = int(prod.stock or 0)
                    if acc > 0:
                        prod.stock = prev_qty + acc
                    if dmg > 0:
                        prod.damaged_quarantine_stock = int(prod.damaged_quarantine_stock or 0) + dmg
                    db.session.flush()
                    if acc > 0:
                        db.session.add(
                            StockMovement(
                                product_id=po.product_id,
                                fulfillment_center_id=None,
                                change_amount=acc,
                                previous_quantity=prev_qty,
                                new_quantity=prod.stock,
                                balance_after=prod.available_stock,
                                movement_type="po_goods_receipt",
                                reference_type="goods_receipt",
                                reference_id=grn.receipt_number,
                                reason=inspection_notes or f"PO {po.po_number} goods receipt",
                                notes=f"Accepted {acc}, Damaged {dmg}, Rejected {rej}",
                                created_by_user_id=admin_user_id,
                            )
                        )

        po.received_quantity = int(po.received_quantity or 0) + rec
        if po.received_quantity >= int(po.quantity):
            po.status = "Received"
            po.received_at = datetime.now(timezone.utc)
        else:
            po.status = "Partially Received"

        db.session.commit()
        return grn


def get_low_stock_alerts_and_suggestions(*, global_threshold: int = 5, center_id: int | None = None) -> dict:
    """Return actual low/out-of-stock warehouse & global SKUs with reorder suggestions (never auto-orders)."""
    global_threshold = max(0, int(global_threshold or 5))

    wh_q = CenterInventory.query
    if center_id:
        wh_q = wh_q.filter_by(fulfillment_center_id=center_id)
    wh_alerts = []
    for inv in wh_q.order_by(CenterInventory.stock_quantity.asc()).all():
        avail = inv.available_quantity
        thresh = int(inv.reorder_level or 5)
        if avail <= thresh:
            target = max(thresh * 2, thresh + 10)
            wh_alerts.append(
                {
                    "scope": "warehouse",
                    "fulfillment_center_id": inv.fulfillment_center_id,
                    "fulfillment_center_code": inv.fulfillment_center.code if inv.fulfillment_center else "",
                    "product_id": inv.product_id,
                    "product_name": inv.product.name if inv.product else "",
                    "available_stock": avail,
                    "reorder_threshold": thresh,
                    "alert_type": "out_of_stock" if avail == 0 else "low_stock",
                    "suggested_reorder_qty": max(1, target - avail),
                }
            )

    global_rows = (
        Product.query.filter((Product.stock - Product.reserved_stock) <= global_threshold)
        .order_by(Product.stock.asc(), Product.id.asc())
        .limit(200)
        .all()
    )
    global_alerts = []
    out_of_stock_items = []
    for p in global_rows:
        avail = p.available_stock
        target = max(global_threshold * 2, 15)
        row = {
            "scope": "global",
            "product_id": p.id,
            "product_name": p.name,
            "category": p.category,
            "supplier_id": p.supplier_id,
            "available_stock": avail,
            "reserved_stock": int(p.reserved_stock or 0),
            "damaged_quarantine_stock": int(p.damaged_quarantine_stock or 0),
            "reorder_threshold": global_threshold,
            "alert_type": "out_of_stock" if avail == 0 else "low_stock",
            "suggested_reorder_qty": max(1, target - avail),
        }
        global_alerts.append(row)
        if avail == 0:
            out_of_stock_items.append(row)

    return {
        "warehouse_alerts": wh_alerts,
        "global_alerts": global_alerts,
        "out_of_stock": out_of_stock_items,
        "summary": {
            "warehouse_low_count": len(wh_alerts),
            "global_low_count": len(global_alerts),
            "out_of_stock_count": len(out_of_stock_items),
        },
    }
