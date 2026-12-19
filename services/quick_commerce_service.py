"""Phase 10D Quick Commerce, Delivery Zone, Fulfilment Centre, Inventory Concurrency & Order Tracking service."""
import re
import threading
from decimal import Decimal
from database import db
from models.operations import (
    CenterInventory,
    DeliveryPartner,
    DeliveryZone,
    FulfillmentCenter,
    OrderStatusHistory,
    StockMovement,
)
from models.product import Product

INDIAN_PIN_REGEX = re.compile(r"^[1-9]\d{5}$")
_INVENTORY_LOCK = threading.RLock()


class QuickCommerceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_indian_pincode(pincode: str) -> tuple[bool, str]:
    pin = (pincode or "").strip()
    if not INDIAN_PIN_REGEX.match(pin):
        return (
            False,
            "Please enter a valid 6-digit Indian PIN code (first digit 1-9, digits only, e.g. 560001).",
        )
    return True, pin


def _supports_for_update() -> bool:
    return db.engine.dialect.name != "sqlite"


def _lock_center_inventory_row(center_id: int, product_id: int, create_missing: bool = False) -> CenterInventory | None:
    q = CenterInventory.query.filter_by(
        fulfillment_center_id=center_id, product_id=product_id
    )
    if _supports_for_update():
        q = q.with_for_update()
    inv = q.first()
    if inv is None and create_missing:
        inv = CenterInventory(
            fulfillment_center_id=center_id,
            product_id=product_id,
            stock_quantity=0,
            reserved_quantity=0,
            allocated_quantity=0,
            reorder_level=5,
        )
        db.session.add(inv)
        db.session.flush()
    return inv


def format_zone_eta(zone: DeliveryZone) -> str:
    """Return realistic delivery ETA strictly from configured DeliveryZone settings."""
    if zone.is_quick_eligible and zone.estimated_minutes:
        mins = int(zone.estimated_minutes)
        return f"Estimated {mins}-{mins + 15} mins via Quick Commerce"
    days = max(1, int(zone.estimated_days or 2))
    return f"Estimated {days} day{'s' if days != 1 else ''} delivery"


def resolve_zone_and_center(pincode: str, require_quick: bool = False) -> dict:
    """Resolve active DeliveryZone + active FulfillmentCenter strictly from DB configuration."""
    ok, pin_or_err = validate_indian_pincode(pincode)
    if not ok:
        return {
            "valid": False,
            "serviceable": False,
            "pincode": (pincode or "").strip(),
            "zone": None,
            "fulfillment_center": None,
            "reason": pin_or_err,
        }

    pin = pin_or_err
    zones = (
        DeliveryZone.query.filter_by(pincode=pin)
        .order_by(
            DeliveryZone.is_active.desc(),
            DeliveryZone.is_quick_eligible.desc(),
            DeliveryZone.id.asc(),
        )
        .all()
    )
    if not zones:
        return {
            "valid": True,
            "serviceable": False,
            "pincode": pin,
            "zone": None,
            "fulfillment_center": None,
            "reason": f"Delivery is currently unavailable for PIN {pin}: no active delivery zone configured.",
        }

    inactive_zone_seen = False
    inactive_center_seen = False
    non_quick_only = False

    for zone in zones:
        if not zone.is_active:
            inactive_zone_seen = True
            continue
        if require_quick and not zone.is_quick_eligible:
            non_quick_only = True
            continue
        center = zone.fulfillment_center
        if not center or not center.is_active:
            inactive_center_seen = True
            continue
        if require_quick and not center.supports_quick_commerce:
            non_quick_only = True
            continue

        return {
            "valid": True,
            "serviceable": True,
            "pincode": pin,
            "zone": zone,
            "fulfillment_center": center,
            "eta_label": format_zone_eta(zone),
            "reason": f"Deliverable via {center.name} ({zone.zone_name}).",
        }

    if inactive_zone_seen:
        reason = f"Delivery zone for PIN {pin} is currently inactive."
    elif inactive_center_seen:
        reason = f"No active fulfilment centre is currently operating for PIN {pin}."
    elif non_quick_only:
        reason = f"Quick-commerce delivery is not enabled for PIN {pin}."
    else:
        reason = f"PIN {pin} is not currently serviceable."

    return {
        "valid": True,
        "serviceable": False,
        "pincode": pin,
        "zone": None,
        "fulfillment_center": None,
        "reason": reason,
    }


def check_cart_serviceability(
    pincode: str,
    line_specs: list[tuple[Product, int]],
    require_quick: bool = False,
) -> dict:
    """Check operational zone, centre, min order, delivery fee, and per-item centre stock."""
    resolved = resolve_zone_and_center(pincode, require_quick=require_quick)
    if not resolved["serviceable"]:
        return {
            **resolved,
            "zone": None,
            "fulfillment_center": None,
            "min_order_met": False,
            "min_order_amount": 0.0,
            "delivery_fee": 0.0,
            "all_items_available": False,
            "unavailable_items": [],
            "item_checks": [],
        }

    zone: DeliveryZone = resolved["zone"]
    center: FulfillmentCenter = resolved["fulfillment_center"]

    subtotal = Decimal("0.00")
    item_checks = []
    unavailable_items = []

    for entry in line_specs:
        product = entry[0]
        qty = int(entry[1])
        subtotal += Decimal(f"{product.effective_price:.2f}") * qty

        inv = CenterInventory.query.filter_by(
            fulfillment_center_id=center.id, product_id=product.id
        ).first()
        avail = inv.available_quantity if inv else 0
        ok_stock = avail >= qty
        row_info = {
            "product_id": product.id,
            "product_name": product.name,
            "requested_qty": qty,
            "available_qty": avail,
            "in_stock_at_center": ok_stock,
        }
        item_checks.append(row_info)
        if not ok_stock:
            unavailable_items.append(row_info)

    min_order = Decimal(f"{float(zone.min_order_amount or 0):.2f}")
    min_order_met = subtotal >= min_order
    min_shortfall = float(max(Decimal("0.00"), min_order - subtotal))

    fee = Decimal(f"{float(zone.delivery_fee or 0):.2f}")
    if (
        zone.free_delivery_threshold is not None
        and subtotal >= Decimal(f"{float(zone.free_delivery_threshold):.2f}")
    ):
        fee = Decimal("0.00")

    all_ok = len(unavailable_items) == 0
    reason = resolved["reason"]
    if not all_ok:
        names = ", ".join(item["product_name"] for item in unavailable_items[:3])
        reason = f"Insufficient stock at {center.name} for: {names}."
    elif not min_order_met:
        reason = f"Minimum order amount of ₹{float(min_order):,.0f} required for {zone.zone_name}."

    return {
        "valid": True,
        "serviceable": bool(all_ok),
        "zone_active": True,
        "pincode": resolved["pincode"],
        "zone": zone.to_dict(),
        "fulfillment_center": center.to_dict(),
        "eta_label": resolved["eta_label"],
        "subtotal": float(subtotal),
        "min_order_amount": float(min_order),
        "min_order_met": bool(min_order_met),
        "min_order_shortfall": min_shortfall,
        "delivery_fee": float(fee),
        "all_items_available": all_ok,
        "unavailable_items": unavailable_items,
        "item_checks": item_checks,
        "reason": reason,
    }


def adjust_center_inventory(
    *,
    center_id: int,
    product_id: int,
    delta: int,
    movement_type: str = "adjustment",
    notes: str = "",
    actor_user_id: int | None = None,
    reorder_level: int | None = None,
) -> CenterInventory:
    """Safely adjust physical stock at a centre while preventing negative available/total stock."""
    center = db.session.get(FulfillmentCenter, center_id)
    if not center:
        raise QuickCommerceError("Fulfilment centre not found.", 404)
    product = db.session.get(Product, product_id)
    if not product:
        raise QuickCommerceError("Product not found.", 404)

    with _INVENTORY_LOCK:
        inv = _lock_center_inventory_row(center_id, product_id, create_missing=True)
        committed = int(inv.reserved_quantity or 0) + int(inv.allocated_quantity or 0)
        new_stock = int(inv.stock_quantity or 0) + int(delta)
        if new_stock < 0 or new_stock < committed:
            raise QuickCommerceError(
                f"Adjustment rejected: physical stock ({new_stock}) cannot drop below committed quantity ({committed}).",
                400,
            )
        inv.stock_quantity = new_stock
        if reorder_level is not None and reorder_level >= 0:
            inv.reorder_level = int(reorder_level)
        db.session.flush()
        db.session.add(
            StockMovement(
                product_id=product_id,
                fulfillment_center_id=center_id,
                change_amount=int(delta),
                balance_after=inv.available_quantity,
                movement_type=movement_type,
                reference_type="admin_adjustment",
                reference_id=center.code,
                notes=(notes or f"Centre stock adjustment ({center.code})")[:255],
                created_by_user_id=actor_user_id,
            )
        )
        db.session.commit()
        return inv


def transfer_center_inventory(
    *,
    from_center_id: int,
    to_center_id: int,
    product_id: int,
    quantity: int,
    notes: str = "",
    actor_user_id: int | None = None,
) -> tuple[CenterInventory, CenterInventory]:
    """Atomically transfer available stock from one centre to another with audit movements."""
    if from_center_id == to_center_id:
        raise QuickCommerceError("Source and destination centres must be different.", 400)
    if int(quantity) <= 0:
        raise QuickCommerceError("Transfer quantity must be positive.", 400)

    src_center = db.session.get(FulfillmentCenter, from_center_id)
    dst_center = db.session.get(FulfillmentCenter, to_center_id)
    if not src_center or not dst_center:
        raise QuickCommerceError("Source or destination fulfilment centre not found.", 404)
    if not dst_center.is_active:
        raise QuickCommerceError("Cannot transfer stock to an inactive fulfilment centre.", 400)

    product = db.session.get(Product, product_id)
    if not product:
        raise QuickCommerceError("Product not found.", 404)

    with _INVENTORY_LOCK:
        # Lock rows in deterministic centre order to prevent deadlocks
        if from_center_id < to_center_id:
            src_inv = _lock_center_inventory_row(from_center_id, product_id, create_missing=False)
            dst_inv = _lock_center_inventory_row(to_center_id, product_id, create_missing=True)
        else:
            dst_inv = _lock_center_inventory_row(to_center_id, product_id, create_missing=True)
            src_inv = _lock_center_inventory_row(from_center_id, product_id, create_missing=False)

        avail = src_inv.available_quantity if src_inv else 0
        if avail < int(quantity):
            raise QuickCommerceError(
                f"Insufficient available stock at '{src_center.name}' (Available: {avail}, Requested: {quantity}).",
                400,
            )

        src_inv.stock_quantity = int(src_inv.stock_quantity) - int(quantity)
        dst_inv.stock_quantity = int(dst_inv.stock_quantity) + int(quantity)
        db.session.flush()

        note_text = (notes or f"Transfer {src_center.code} -> {dst_center.code}")[:255]
        db.session.add(
            StockMovement(
                product_id=product_id,
                fulfillment_center_id=from_center_id,
                change_amount=-int(quantity),
                balance_after=src_inv.available_quantity,
                movement_type="transfer_out",
                reference_type="center_transfer",
                reference_id=f"{src_center.code}->{dst_center.code}",
                notes=note_text,
                created_by_user_id=actor_user_id,
            )
        )
        db.session.add(
            StockMovement(
                product_id=product_id,
                fulfillment_center_id=to_center_id,
                change_amount=int(quantity),
                balance_after=dst_inv.available_quantity,
                movement_type="transfer_in",
                reference_type="center_transfer",
                reference_id=f"{src_center.code}->{dst_center.code}",
                notes=note_text,
                created_by_user_id=actor_user_id,
            )
        )
        db.session.commit()
        return src_inv, dst_inv


def reserve_center_stock_for_lines(
    *,
    center_id: int,
    line_specs: list[tuple[Product, int]],
    reference_id: str = "",
    actor_user_id: int | None = None,
) -> None:
    """Reserve centre stock before initiating Razorpay quick-commerce payment (prevents overselling)."""
    sorted_lines = sorted(line_specs, key=lambda x: x[0].id)
    with _INVENTORY_LOCK:
        rows = []
        for entry in sorted_lines:
            product, qty = entry[0], int(entry[1])
            inv = _lock_center_inventory_row(center_id, product.id, create_missing=False)
            avail = inv.available_quantity if inv else 0
            if avail < qty:
                raise QuickCommerceError(
                    f"Insufficient quick-commerce stock for '{product.name}' at fulfilment centre (Available: {avail}).",
                    400,
                )
            rows.append((inv, product, qty))

        for inv, product, qty in rows:
            inv.reserved_quantity = int(inv.reserved_quantity or 0) + qty
            db.session.flush()
            db.session.add(
                StockMovement(
                    product_id=product.id,
                    fulfillment_center_id=center_id,
                    change_amount=-qty,
                    balance_after=inv.available_quantity,
                    movement_type="reservation",
                    reference_type="order",
                    reference_id=reference_id,
                    notes=f"Reserved qty {qty} for pending checkout {reference_id}",
                    created_by_user_id=actor_user_id,
                )
            )


def allocate_center_stock_for_order(
    order,
    *,
    from_reservation: bool = False,
    actor_user_id: int | None = None,
) -> None:
    """Lock and allocate centre stock when quick-commerce order is confirmed."""
    if not order.fulfillment_center_id:
        return
    center_id = order.fulfillment_center_id
    items = sorted([i for i in order.items if i.product_id], key=lambda x: x.product_id)

    with _INVENTORY_LOCK:
        locked = []
        for item in items:
            inv = _lock_center_inventory_row(center_id, item.product_id, create_missing=False)
            if from_reservation:
                if not inv or int(inv.reserved_quantity or 0) < item.quantity:
                    raise QuickCommerceError(
                        f"Reserved stock missing for '{item.product_name}' at fulfilment centre.",
                        400,
                    )
            else:
                avail = inv.available_quantity if inv else 0
                if avail < item.quantity:
                    raise QuickCommerceError(
                        f"Insufficient quick-commerce stock for '{item.product_name}' (Available: {avail}).",
                        400,
                    )
            locked.append((inv, item))

        for inv, item in locked:
            if from_reservation:
                inv.reserved_quantity = max(0, int(inv.reserved_quantity or 0) - item.quantity)
                inv.allocated_quantity = int(inv.allocated_quantity or 0) + item.quantity
            else:
                inv.allocated_quantity = int(inv.allocated_quantity or 0) + item.quantity
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=item.product_id,
                        fulfillment_center_id=center_id,
                        change_amount=-item.quantity,
                        balance_after=inv.available_quantity,
                        movement_type="order_allocation",
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=f"Allocated qty {item.quantity} for {order.order_number}",
                        created_by_user_id=actor_user_id or order.user_id,
                    )
                )


def release_center_stock_for_order(
    order,
    *,
    from_reservation: bool = False,
    actor_user_id: int | None = None,
) -> None:
    """Release reserved or allocated centre stock back to available pool upon cancel/failure."""
    if not order.fulfillment_center_id or order.inventory_finalized:
        return
    center_id = order.fulfillment_center_id
    items = sorted([i for i in order.items if i.product_id], key=lambda x: x.product_id)

    with _INVENTORY_LOCK:
        for item in items:
            inv = _lock_center_inventory_row(center_id, item.product_id, create_missing=False)
            if not inv:
                continue
            if from_reservation:
                rel = min(int(inv.reserved_quantity or 0), item.quantity)
                inv.reserved_quantity = int(inv.reserved_quantity or 0) - rel
            else:
                rel = min(int(inv.allocated_quantity or 0), item.quantity)
                inv.allocated_quantity = int(inv.allocated_quantity or 0) - rel
            if rel > 0:
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=item.product_id,
                        fulfillment_center_id=center_id,
                        change_amount=rel,
                        balance_after=inv.available_quantity,
                        movement_type="order_cancel_release",
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=f"Released qty {rel} for {order.order_number}",
                        created_by_user_id=actor_user_id or order.user_id,
                    )
                )


def finalize_center_stock_on_delivery(
    order, *, actor_user_id: int | None = None
) -> None:
    """Consume allocated physical stock once when quick-commerce order is Delivered."""
    if not order.fulfillment_center_id or order.inventory_finalized:
        return
    center_id = order.fulfillment_center_id
    items = sorted([i for i in order.items if i.product_id], key=lambda x: x.product_id)

    with _INVENTORY_LOCK:
        for item in items:
            inv = _lock_center_inventory_row(center_id, item.product_id, create_missing=False)
            if not inv:
                continue
            consumed = min(int(inv.allocated_quantity or 0), item.quantity)
            inv.allocated_quantity = max(0, int(inv.allocated_quantity or 0) - consumed)
            inv.stock_quantity = max(0, int(inv.stock_quantity or 0) - item.quantity)
            db.session.flush()
            db.session.add(
                StockMovement(
                    product_id=item.product_id,
                    fulfillment_center_id=center_id,
                    change_amount=0,
                    balance_after=inv.available_quantity,
                    movement_type="dispatch_delivered",
                    reference_type="order",
                    reference_id=order.order_number,
                    notes=f"Delivered {item.quantity} units for {order.order_number}",
                    created_by_user_id=actor_user_id or order.user_id,
                )
            )
        order.inventory_finalized = True


def record_order_status_history(
    order,
    from_status: str | None,
    to_status: str,
    note: str = "",
    changed_by_user_id: int | None = None,
) -> OrderStatusHistory:
    entry = OrderStatusHistory(
        order_id=order.id,
        from_status=from_status,
        to_status=to_status,
        note=(note or "")[:255],
        changed_by_user_id=changed_by_user_id,
    )
    db.session.add(entry)
    return entry


def get_active_partner_for_user(user) -> DeliveryPartner | None:
    if not user or user.role != "delivery_partner":
        return None
    return DeliveryPartner.query.filter_by(user_id=user.id, is_active=True).first()


def can_user_view_order(user, order) -> bool:
    if not user or not order:
        return False
    if user.role == "admin":
        return True
    if order.user_id == user.id:
        return True
    if user.role == "delivery_partner":
        partner = DeliveryPartner.query.filter_by(user_id=user.id, is_active=True).first()
        return bool(partner and order.delivery_partner_id == partner.id)
    return False
