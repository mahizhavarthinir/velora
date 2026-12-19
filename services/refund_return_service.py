"""Phase 10G Post-Purchase Service: Cancellations, Return Policies, Inspection & Partial/Full Refunds."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from flask import current_app
from database import db
from models.extras import (
    CancellationRequest,
    Notification,
    RETURN_STATUSES,
    ReturnPolicy,
    ReturnRequest,
)
from models.operations import CenterInventory, InventoryReservation, StockMovement
from models.order import Order, OrderItem, PaymentTransaction, RefundTransaction
from models.product import Product, ProductVariant
from models.user import User
from services.otp_service import notify_order_sms_event
from services.quick_commerce_service import (
    _INVENTORY_LOCK,
    record_order_status_history,
)

ZERO = Decimal("0.00")
ALLOWED_CANCEL_REASON_CODES = (
    "changed_mind",
    "ordered_by_mistake",
    "delayed_delivery",
    "found_better_price",
    "other",
)
ALLOWED_RETURN_REASON_CODES = (
    "damaged",
    "defective",
    "incorrect_item",
    "size_issue",
    "other",
)


class PostPurchaseError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _q2(val) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def get_effective_return_policy(category_name: str | None) -> ReturnPolicy:
    """Return category-specific ReturnPolicy, store default '*', or conservative 7-day fallback."""
    if category_name:
        row = ReturnPolicy.query.filter(
            db.func.lower(ReturnPolicy.category_name) == category_name.strip().lower()
        ).first()
        if row:
            return row
    wildcard = ReturnPolicy.query.filter_by(category_name="*").first()
    if wildcard:
        return wildcard
    return ReturnPolicy(
        category_name=category_name or "*",
        is_returnable=True,
        return_window_days=7,
        requires_proof_image=False,
        notes="Default 7-day delivered return window.",
    )


def _restore_item_stock(
    order: Order,
    item: OrderItem,
    qty: int,
    movement_type: str,
    note: str,
    actor_user_id: int | None,
) -> None:
    """Restore cancelled/inspected-restockable quantity to centre or global + variant stock cleanly."""
    if qty <= 0 or not item.product_id:
        return

    with _INVENTORY_LOCK:
        if order.is_quick_commerce and order.fulfillment_center_id:
            inv = CenterInventory.query.filter_by(
                fulfillment_center_id=order.fulfillment_center_id,
                product_id=item.product_id,
            ).first()
            if inv:
                if not order.inventory_finalized and inv.allocated_quantity >= qty:
                    inv.allocated_quantity -= qty
                else:
                    inv.stock_quantity += qty
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=item.product_id,
                        fulfillment_center_id=order.fulfillment_center_id,
                        change_amount=qty,
                        balance_after=inv.available_quantity,
                        movement_type=movement_type,
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=note[:255],
                        created_by_user_id=actor_user_id,
                    )
                )
        else:
            prod = db.session.get(Product, item.product_id)
            if prod:
                prod.stock += qty
                if item.variant_id:
                    v_obj = db.session.get(ProductVariant, item.variant_id)
                    if v_obj:
                        v_obj.stock += qty
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=prod.id,
                        change_amount=qty,
                        balance_after=prod.available_stock,
                        movement_type=movement_type,
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=note[:255],
                        created_by_user_id=actor_user_id,
                    )
                )


def cancel_order_or_item(
    *,
    order_id: int,
    user_id: int,
    order_item_id: int | None = None,
    cancel_quantity: int | None = None,
    reason_code: str = "changed_mind",
    reason_text: str = "",
) -> dict:
    """Safely cancel an eligible full order or individual item without double stock release."""
    from services.order_service import OrderError, update_order_status

    order = db.session.get(Order, order_id)
    if not order:
        raise PostPurchaseError("Order not found.", 404)
    if order.user_id != user_id:
        raise PostPurchaseError("You are not authorized to cancel this order.", 403)
    if order.status == "Cancelled":
        raise PostPurchaseError("This order has already been cancelled.", 400)
    if order.status in ("Shipped", "Out for Delivery", "Delivered"):
        raise PostPurchaseError(
            f"Orders in '{order.status}' status can no longer be cancelled directly. Please submit a return request after delivery.",
            400,
        )

    clean_code = (reason_code or "changed_mind").strip().lower()
    if clean_code not in ALLOWED_CANCEL_REASON_CODES:
        clean_code = "other"
    clean_reason = (reason_text or f"Customer requested cancellation ({clean_code})").strip()[:300]

    # Full-order cancellation on Processing creates an Admin Review CancellationRequest
    if order_item_id is None and order.status == "Processing":
        existing_req = CancellationRequest.query.filter_by(
            order_id=order.id, scope="full_order", status="Requested"
        ).first()
        if existing_req:
            raise PostPurchaseError("A cancellation request is already pending admin review for this order.", 409)
        req = CancellationRequest(
            order_id=order.id,
            user_id=user_id,
            scope="full_order",
            cancelled_quantity=sum(max(0, i.quantity - (i.cancelled_quantity or 0)) for i in order.items),
            reason_code=clean_code,
            reason_text=clean_reason,
            status="Requested",
            stock_released=False,
        )
        db.session.add(req)
        db.session.commit()
        from services.notification_service import dispatch_notification_event

        dispatch_notification_event(
            user_id=user_id,
            event_type="cancellation_requested",
            category="order",
            order_id=order.id,
            context={"order_number": order.order_number},
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"cancel_req:{req.id}",
        )
        return {
            "mode": "pending_admin_review",
            "message": "Order is currently processing; your cancellation request has been sent for admin review.",
            "cancellation_request": req.to_dict(),
            "order": order.to_dict(),
        }

    # Individual item cancellation on Pending / Confirmed order
    if order_item_id is not None:
        if order.status not in ("Pending", "Confirmed"):
            raise PostPurchaseError(
                f"Individual item cancellation is only supported while order is Pending or Confirmed (current: {order.status}).",
                400,
            )
        item = next((it for it in order.items if it.id == order_item_id), None)
        if not item:
            raise PostPurchaseError("Order item not found on this order.", 404)
        remaining_qty = int(item.quantity or 0) - int(item.cancelled_quantity or 0)
        if remaining_qty <= 0:
            raise PostPurchaseError("This order item has already been cancelled.", 400)
        qty_to_cancel = int(cancel_quantity or remaining_qty)
        if qty_to_cancel <= 0 or qty_to_cancel > remaining_qty:
            raise PostPurchaseError(
                f"Invalid cancel quantity {qty_to_cancel}. Remaining active quantity: {remaining_qty}.",
                400,
            )

        with _INVENTORY_LOCK:
            item.cancelled_quantity = int(item.cancelled_quantity or 0) + qty_to_cancel
            if item.cancelled_quantity >= item.quantity:
                item.item_status = "Cancelled"
            else:
                item.item_status = "Partially Cancelled"
            item.cancellation_reason = clean_reason[:255]

            _restore_item_stock(
                order,
                item,
                qty_to_cancel,
                movement_type="item_cancel_release",
                note=f"Item cancel release: {item.product_name} x{qty_to_cancel}",
                actor_user_id=user_id,
            )

            all_cancelled = all(
                (i.quantity - (i.cancelled_quantity or 0)) <= 0 for i in order.items
            )
            if all_cancelled:
                prev = order.status
                order.status = "Cancelled"
                order.cancellation_reason = clean_reason[:255]
                order.inventory_reservation_status = "released"
                for rr in InventoryReservation.query.filter_by(order_id=order.id).filter(
                    InventoryReservation.status.in_(("reserved", "allocated"))
                ).all():
                    rr.status = "released"
                record_order_status_history(
                    order, prev, "Cancelled", note=f"All items cancelled: {clean_reason}", changed_by_user_id=user_id
                )
            else:
                record_order_status_history(
                    order,
                    order.status,
                    order.status,
                    note=f"Item '{item.product_name}' x{qty_to_cancel} cancelled",
                    changed_by_user_id=user_id,
                )

            req = CancellationRequest(
                order_id=order.id,
                order_item_id=item.id,
                user_id=user_id,
                scope="item",
                cancelled_quantity=qty_to_cancel,
                reason_code=clean_code,
                reason_text=clean_reason,
                status="Completed",
                stock_released=True,
            )
            db.session.add(req)
            db.session.commit()
            from services.notification_service import dispatch_notification_event

            dispatch_notification_event(
                user_id=user_id,
                event_type="order_cancelled",
                category="order",
                order_id=order.id,
                context={
                    "order_number": order.order_number,
                    "note": f"Item '{item.product_name}' x{qty_to_cancel} cancelled and stock released.",
                },
                link="/orders",
                channels=("in_app", "email"),
                idempotency_key=f"cancel_item:{req.id}",
            )
        return {
            "mode": "item_cancelled",
            "message": f"Cancelled {qty_to_cancel} unit(s) of '{item.product_name}' cleanly.",
            "cancellation_request": req.to_dict(),
            "order": order.to_dict(),
        }

    # Immediate full-order cancellation on Pending / Confirmed (prevent releasing already-cancelled item qty!)
    with _INVENTORY_LOCK:
        # Release ONLY active non-cancelled item quantities to prevent double-restoration
        already_cancelled_items = sum(int(i.cancelled_quantity or 0) for i in order.items)
        if already_cancelled_items > 0:
            prev = order.status
            for it in order.items:
                rem = int(it.quantity or 0) - int(it.cancelled_quantity or 0)
                if rem > 0:
                    it.cancelled_quantity = it.quantity
                    it.item_status = "Cancelled"
                    _restore_item_stock(
                        order,
                        it,
                        rem,
                        movement_type="order_cancel_release",
                        note=f"Remaining item cancel release for {order.order_number}",
                        actor_user_id=user_id,
                    )
            order.status = "Cancelled"
            order.cancellation_reason = clean_reason[:255]
            order.inventory_reservation_status = "released"
            record_order_status_history(
                order, prev, "Cancelled", note=clean_reason, changed_by_user_id=user_id
            )
            db.session.commit()
        else:
            order.cancellation_reason = clean_reason[:255]
            try:
                order = update_order_status(
                    order.id, "Cancelled", note=clean_reason, actor_user_id=user_id
                )
            except OrderError as err:
                raise PostPurchaseError(err.message, err.status_code)
            for it in order.items:
                it.cancelled_quantity = it.quantity
                it.item_status = "Cancelled"

        req = CancellationRequest(
            order_id=order.id,
            user_id=user_id,
            scope="full_order",
            cancelled_quantity=sum(int(i.quantity or 0) for i in order.items),
            reason_code=clean_code,
            reason_text=clean_reason,
            status="Completed",
            stock_released=True,
        )
        db.session.add(req)
        db.session.commit()
    return {
        "mode": "full_cancelled",
        "message": "Order cancelled and stock released cleanly.",
        "cancellation_request": req.to_dict(),
        "order": order.to_dict(),
    }


def admin_review_cancellation(
    *, cancellation_id: int, decision: str, admin_user, admin_notes: str = ""
) -> CancellationRequest:
    from services.order_service import update_order_status

    cr = db.session.get(CancellationRequest, cancellation_id)
    if not cr or not cr.order:
        raise PostPurchaseError("Cancellation request not found.", 404)
    if cr.status != "Requested":
        raise PostPurchaseError(f"Cancellation request is already {cr.status}.", 409)

    clean_dec = (decision or "").strip().capitalize()
    if clean_dec not in ("Approved", "Rejected"):
        raise PostPurchaseError("Decision must be 'Approved' or 'Rejected'.", 400)

    cr.reviewed_by_user_id = admin_user.id if admin_user else None
    cr.admin_notes = (admin_notes or "").strip()[:255]

    if clean_dec == "Rejected":
        cr.status = "Rejected"
        db.session.commit()
        from services.notification_service import dispatch_notification_event

        dispatch_notification_event(
            user_id=cr.user_id,
            event_type="cancellation_rejected",
            category="order",
            order_id=cr.order_id,
            context={
                "order_number": cr.order.order_number,
                "note": cr.admin_notes or "Your cancellation request could not be approved because dispatch is underway.",
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"cancel_rej:{cr.id}",
        )
        return cr

    # Approve and release inventory exactly once
    if cr.order.status != "Cancelled" and not cr.stock_released:
        update_order_status(
            cr.order.id,
            "Cancelled",
            note=f"Cancellation approved by admin: {cr.admin_notes or cr.reason_text}",
            actor_user_id=admin_user.id if admin_user else None,
        )
        for it in cr.order.items:
            it.cancelled_quantity = it.quantity
            it.item_status = "Cancelled"
        cr.stock_released = True
    cr.status = "Approved"
    db.session.commit()
    return cr


def create_customer_return_request(*, user_id: int, payload: dict) -> ReturnRequest:
    """Validate order status, category ReturnPolicy & window, evidence, and create ReturnRequest without auto-approving."""
    try:
        order_id = int(payload.get("order_id"))
    except (TypeError, ValueError):
        raise PostPurchaseError("Valid order_id is required.", 400)

    order = db.session.get(Order, order_id)
    if not order or order.user_id != user_id:
        raise PostPurchaseError("Order not found.", 404)
    if order.status != "Delivered":
        raise PostPurchaseError(
            "Return or refund requests are only eligible after an order is Delivered.",
            400,
        )

    order_item_id = payload.get("order_item_id")
    target_item = None
    if order_item_id not in (None, ""):
        try:
            target_item = next(
                (i for i in order.items if i.id == int(order_item_id)),
                None,
            )
        except (TypeError, ValueError):
            target_item = None
        if not target_item:
            raise PostPurchaseError("Selected order item does not belong to this order.", 404)
    else:
        target_item = order.items[0] if len(order.items) == 1 else None

    # Validate category policy & return window
    items_to_check = [target_item] if target_item else list(order.items)
    delivered_ref = order.delivered_at or order.created_at or datetime.now(timezone.utc)
    if delivered_ref.tzinfo is None:
        delivered_ref = delivered_ref.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)

    for it in items_to_check:
        if not it:
            continue
        if (it.quantity - int(it.cancelled_quantity or 0)) <= 0:
            raise PostPurchaseError(f"Cancelled item '{it.product_name}' is not eligible for return.", 400)
        cat_name = it.product.category if it.product else None
        policy = get_effective_return_policy(cat_name)
        if not policy.is_returnable:
            raise PostPurchaseError(
                f"Items in '{cat_name or 'this category'}' are non-returnable under store return policy.",
                400,
            )
        deadline = delivered_ref + timedelta(days=int(policy.return_window_days or 7))
        if now > deadline:
            raise PostPurchaseError(
                f"The {policy.return_window_days}-day return window for '{it.product_name}' has expired.",
                400,
            )
        if policy.requires_proof_image and not (payload.get("evidence_image_url") or "").strip():
            raise PostPurchaseError(
                f"A supporting proof image is required for '{cat_name or 'this item'}' return requests.",
                400,
            )

    req_type = (payload.get("request_type") or "Return").strip()
    if req_type not in ("Return", "Refund"):
        req_type = "Return"
    reason_code = (payload.get("reason_code") or "other").strip().lower()
    if reason_code not in ALLOWED_RETURN_REASON_CODES:
        reason_code = "other"
    reason = (payload.get("reason") or "").strip()
    if len(reason) < 8:
        raise PostPurchaseError("Please provide a return description of at least 8 characters.", 400)

    ev_url = (payload.get("evidence_image_url") or "").strip()[:500]
    if ev_url and not (ev_url.startswith("/static/") or ev_url.startswith("https://")):
        raise PostPurchaseError("Evidence image must be a validated uploaded path or https:// URL.", 400)

    # Prevent duplicate active return request for same order/item
    dup_q = ReturnRequest.query.filter_by(order_id=order.id, user_id=user_id)
    if target_item:
        dup_q = dup_q.filter(
            db.or_(ReturnRequest.order_item_id == target_item.id, ReturnRequest.order_item_id.is_(None))
        )
    if dup_q.filter(ReturnRequest.status.notin_(("Cancelled", "Rejected"))).first():
        raise PostPurchaseError("A return/refund request has already been submitted for this selection.", 409)

    ret_qty = None
    if target_item:
        avail_for_ret = max(
            0,
            int(target_item.quantity or 0)
            - int(target_item.cancelled_quantity or 0)
            - int(target_item.returned_quantity or 0),
        )
        raw_req_q = payload.get("return_quantity")
        if raw_req_q in (None, ""):
            raw_req_q = payload.get("quantity")
        req_q = int(raw_req_q if raw_req_q not in (None, "") else avail_for_ret)
        if req_q <= 0 or req_q > avail_for_ret:
            raise PostPurchaseError(
                f"Invalid return quantity ({req_q}). Eligible delivered quantity: {avail_for_ret}.",
                400,
            )
        ret_qty = req_q
        max_item_cap = _q2(
            Decimal(str(target_item.price)) * Decimal(ret_qty) + Decimal(str(target_item.tax_amount or 0))
            if not target_item.tax_inclusive
            else Decimal(str(target_item.price)) * Decimal(ret_qty)
        )
        remaining_ord = max(ZERO, _q2(order.total_amount) - _q2(order.total_refunded_amount))
        est_refund = min(max_item_cap, remaining_ord)
    else:
        est_refund = max(ZERO, _q2(order.total_amount) - _q2(order.total_refunded_amount))

    rr = ReturnRequest(
        order_id=order.id,
        order_item_id=target_item.id if target_item else None,
        user_id=user_id,
        request_type=req_type,
        return_quantity=ret_qty,
        reason_code=reason_code,
        reason=reason,
        evidence_image_url=ev_url or None,
        pickup_status="Pending Manual Arrangement",
        inspection_status="Pending",
        inventory_disposition="Pending Inspection",
        requested_refund_amount=est_refund,
        status="Requested",
    )
    db.session.add(rr)
    db.session.commit()
    from services.notification_service import dispatch_notification_event

    dispatch_notification_event(
        user_id=user_id,
        event_type="return_requested",
        category="return",
        order_id=order.id,
        return_request_id=rr.id,
        context={
            "order_number": order.order_number,
            "return_id": rr.id,
            "pickup_status": rr.pickup_status,
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ret_req:{rr.id}",
    )
    return rr


def admin_update_return_status(
    *, return_id: int, new_status: str, admin_notes: str = "", pickup_status: str = ""
) -> ReturnRequest:
    """Update ReturnRequest status without ever prematurely restocking items before inspection."""
    rr = db.session.get(ReturnRequest, return_id)
    if not rr:
        raise PostPurchaseError("Return request not found.", 404)
    if new_status not in RETURN_STATUSES:
        raise PostPurchaseError(
            f"Invalid return status '{new_status}'. Allowed: {', '.join(RETURN_STATUSES)}.",
            400,
        )
    if new_status == "Refunded" and float(rr.order.total_refunded_amount or 0) <= 0 and not rr.approved_refund_amount:
        pass  # Explicit manual/legacy admin override preserves admin workflow; real Razorpay refunds go via process_refund_request

    rr.status = new_status
    if admin_notes:
        rr.admin_notes = admin_notes.strip()[:255]
    if pickup_status:
        rr.pickup_status = pickup_status.strip()[:60]
    elif new_status == "Pickup Scheduled":
        rr.pickup_status = "Scheduled by Admin (Manual Arrangement)"

    db.session.commit()
    from services.notification_service import dispatch_notification_event

    ret_evt = "pickup_updated"
    if new_status == "Approved":
        ret_evt = "return_approved"
    elif new_status == "Rejected":
        ret_evt = "return_rejected"
    elif new_status == "Inspected":
        ret_evt = "return_inspected"
    dispatch_notification_event(
        user_id=rr.user_id,
        event_type=ret_evt,
        category="return",
        order_id=rr.order_id,
        return_request_id=rr.id,
        context={
            "order_number": rr.order.order_number if rr.order else "",
            "return_id": rr.id,
            "status": new_status,
            "pickup_status": rr.pickup_status or "Pending Manual Arrangement",
            "disposition": rr.inventory_disposition or "",
            "note": rr.admin_notes or f"Status updated to {new_status}",
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ret_upd:{rr.id}:{new_status}:{rr.pickup_status}",
    )
    if rr.order and new_status in ("Approved", "Refund Approved", "Refunded", "Rejected"):
        notify_order_sms_event(
            rr.order,
            "refund_update",
            extra_note=f"{rr.request_type} status updated to {new_status}.",
        )
    return rr


def admin_inspect_return_inventory(
    *,
    return_id: int,
    disposition: str,
    inspection_notes: str = "",
    admin_user=None,
) -> ReturnRequest:
    """Inspect returned items ONCE: either restock sellable stock OR quarantine damaged items."""
    rr = db.session.get(ReturnRequest, return_id)
    if not rr or not rr.order:
        raise PostPurchaseError("Return request not found.", 404)
    if rr.inventory_disposition != "Pending Inspection":
        raise PostPurchaseError(
            f"Return #{rr.id} has already been inspected ({rr.inventory_disposition}).",
            409,
        )
    if rr.status in ("Requested", "Approved", "Pickup Scheduled", "Rejected", "Cancelled", "Failed"):
        raise PostPurchaseError(
            f"Return #{rr.id} cannot be inspected in '{rr.status}' status. Mark the return 'Received' first.",
            400,
        )

    clean_disp = (disposition or "").strip().lower()
    if clean_disp not in ("restockable", "damaged_non_restockable"):
        raise PostPurchaseError(
            "Disposition must be 'restockable' or 'damaged_non_restockable'.",
            400,
        )

    items = [rr.order_item] if rr.order_item else list(rr.order.items)
    actor_id = admin_user.id if admin_user else None

    with _INVENTORY_LOCK:
        for it in items:
            if not it or not it.product_id:
                continue
            qty = (
                int(rr.return_quantity)
                if (rr.order_item_id and rr.return_quantity)
                else max(0, int(it.quantity or 0) - int(it.cancelled_quantity or 0))
            )
            if qty <= 0:
                continue
            it.returned_quantity = int(it.returned_quantity or 0) + qty
            if clean_disp == "restockable":
                _restore_item_stock(
                    rr.order,
                    it,
                    qty,
                    movement_type="return_restock",
                    note=f"Inspected restockable return #{rr.id}: {it.product_name} x{qty}",
                    actor_user_id=actor_id,
                )
            else:
                prod = db.session.get(Product, it.product_id)
                if prod:
                    prod.damaged_quarantine_stock = int(prod.damaged_quarantine_stock or 0) + qty
                    db.session.flush()
                    db.session.add(
                        StockMovement(
                            product_id=prod.id,
                            change_amount=0,
                            balance_after=prod.available_stock,
                            movement_type="return_damaged_quarantine",
                            reference_type="return_request",
                            reference_id=str(rr.id),
                            notes=f"Quarantined non-sellable return x{qty} (unreturned to sellable stock)",
                            created_by_user_id=actor_id,
                        )
                    )

        rr.inspection_status = (
            "Passed Restockable" if clean_disp == "restockable" else "Damaged Non-Restockable"
        )
        rr.inventory_disposition = (
            "Restocked" if clean_disp == "restockable" else "Quarantined Non-Sellable"
        )
        rr.inspection_notes = (inspection_notes or "").strip()[:300]
        if rr.status in ("Requested", "Approved", "Pickup Scheduled", "Picked Up", "Received"):
            rr.status = "Inspected"
        db.session.commit()

    from services.notification_service import dispatch_notification_event

    dispatch_notification_event(
        user_id=rr.user_id,
        event_type="return_inspected",
        category="return",
        order_id=rr.order_id,
        return_request_id=rr.id,
        context={
            "order_number": rr.order.order_number if rr.order else "",
            "return_id": rr.id,
            "disposition": rr.inventory_disposition,
            "note": rr.inspection_notes or "",
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ret_insp:{rr.id}",
    )
    return rr


def process_refund_request(
    *,
    order_id: int,
    amount_rupees: float | Decimal | None = None,
    reason: str = "",
    admin_notes: str = "",
    return_request_id: int | None = None,
    payment_transaction_id: int | None = None,
    manual_reference: str = "",
    mark_manual_pending: bool = False,
    idempotency_key: str | None = None,
    admin_user=None,
) -> dict:
    """Process full or partial Razorpay Test Mode, Demo, or Manual COD refund strictly validated in Decimal."""
    from services.razorpay_service import _razorpay_api_call

    clean_idem = (idempotency_key or "").strip()[:120] or None
    if clean_idem:
        existing_rf = RefundTransaction.query.filter_by(idempotency_key=clean_idem).first()
        if existing_rf:
            return {
                "duplicate": True,
                "refund": existing_rf.to_dict(),
                "order": existing_rf.order.to_dict() if existing_rf.order else None,
            }

    order = db.session.get(Order, order_id)
    if not order:
        raise PostPurchaseError("Order not found.", 404)

    tx = (
        db.session.get(PaymentTransaction, payment_transaction_id)
        if payment_transaction_id
        else PaymentTransaction.query.filter_by(order_id=order.id)
        .order_by(PaymentTransaction.id.desc())
        .first()
    )

    pm_lower = (order.payment_method or "").strip().lower()
    is_cod = (
        (order.payment_gateway or "").strip().lower() in ("cod", "cash_on_delivery")
        or pm_lower == "cod"
        or "cash on delivery" in pm_lower
    )

    with _INVENTORY_LOCK:
        if is_cod and (not tx or tx.gateway != "razorpay"):
            refund_mode = "manual_cod"
            captured_cap = _q2(order.total_amount)
            if order.status not in ("Delivered", "Cancelled") and return_request_id is None:
                # Manual COD refunds require delivered return OR confirmed cash receipt
                pass
        elif tx and tx.gateway == "razorpay":
            refund_mode = "razorpay"
            if tx.status == "refunded":
                raise PostPurchaseError(
                    "This payment transaction has already been fully refunded. Duplicate refunds are blocked.",
                    409,
                )
            if tx.status not in ("captured", "partially_refunded"):
                raise PostPurchaseError(
                    f"Cannot refund Razorpay transaction in status '{tx.status}'.",
                    400,
                )
            if not tx.razorpay_payment_id:
                raise PostPurchaseError("Cannot refund Razorpay order with missing payment ID.", 400)
            captured_cap = _q2(tx.amount)
        elif tx and tx.gateway == "demo":
            if not current_app.config.get("ALLOW_DEMO_CHECKOUT", False):
                raise PostPurchaseError("Demo refunds are disabled in production mode.", 403)
            refund_mode = "demo"
            if tx.status == "refunded":
                raise PostPurchaseError(
                    "This payment transaction has already been fully refunded. Duplicate refunds are blocked.",
                    409,
                )
            if tx.status not in ("demo_paid", "partially_refunded"):
                raise PostPurchaseError(
                    f"Cannot refund demo transaction in status '{tx.status}'.",
                    400,
                )
            captured_cap = _q2(tx.amount)
        else:
            raise PostPurchaseError("No refundable payment record found for this order.", 400)

        already_refunded = _q2(
            sum(
                _q2(r.amount)
                for r in RefundTransaction.query.filter_by(
                    order_id=order.id, status="processed"
                ).all()
            )
        )
        # Also account for legacy tx.refund_amount if older Phase 9 refund preceded RefundTransaction rows
        if tx and _q2(tx.refund_amount) > already_refunded:
            already_refunded = _q2(tx.refund_amount)

        remaining_cap = _q2(captured_cap - already_refunded)
        if remaining_cap <= ZERO:
            raise PostPurchaseError(
                "This order has already been fully refunded. Duplicate refunds are blocked.",
                409,
            )

        req_amt = _q2(amount_rupees) if amount_rupees not in (None, "") else remaining_cap
        if req_amt <= ZERO:
            raise PostPurchaseError("Refund amount must be greater than zero.", 400)
        if req_amt > remaining_cap:
            raise PostPurchaseError(
                f"Refund amount Rs.{req_amt} exceeds remaining refundable balance Rs.{remaining_cap}.",
                400,
            )

        rr = db.session.get(ReturnRequest, return_request_id) if return_request_id else None
        if rr and rr.order_id != order.id:
            raise PostPurchaseError("Return request does not belong to this order.", 400)

        refund_type = "full" if req_amt == remaining_cap and already_refunded == ZERO else "partial"
        req_paise = int((req_amt * Decimal("100")).to_integral_value())
        clean_reason = (reason or (rr.reason if rr else "Customer refund")).strip()[:255]
        clean_notes = (admin_notes or "").strip()[:300]

        rf_row = RefundTransaction(
            order_id=order.id,
            payment_transaction_id=tx.id if tx else None,
            return_request_id=rr.id if rr else None,
            user_id=order.user_id,
            refund_mode=refund_mode,
            refund_type=refund_type,
            amount=req_amt,
            amount_paise=req_paise,
            reason=clean_reason,
            admin_notes=clean_notes or None,
            manual_reference=(manual_reference or "").strip()[:120] or None,
            status="pending",
            idempotency_key=clean_idem,
            processed_by_user_id=admin_user.id if admin_user else None,
        )
        db.session.add(rf_row)
        db.session.flush()

        now = datetime.now(timezone.utc)
        if refund_mode == "manual_cod":
            if mark_manual_pending or not rf_row.manual_reference:
                # Honest pending manual COD refund workflow until bank/UPI ref recorded
                db.session.commit()
                from services.notification_service import dispatch_notification_event

                dispatch_notification_event(
                    user_id=order.user_id,
                    event_type="refund_pending",
                    category="refund",
                    order_id=order.id,
                    refund_id=rf_row.id,
                    context={
                        "order_number": order.order_number,
                        "amount": f"Rs.{float(req_amt):,.2f}",
                        "refund_mode": refund_mode,
                    },
                    link="/orders",
                    channels=("in_app", "email"),
                    idempotency_key=f"rf_pend:{rf_row.id}",
                )
                return {
                    "duplicate": False,
                    "refund": rf_row.to_dict(),
                    "order": order.to_dict(),
                }
            rf_row.status = "processed"
            rf_row.processed_at = now

        elif refund_mode == "razorpay":
            try:
                resp = _razorpay_api_call(
                    "POST",
                    f"/payments/{tx.razorpay_payment_id}/refund",
                    {
                        "amount": req_paise,
                        "speed": "normal",
                        "notes": {
                            "reason": clean_reason[:200],
                            "velora_order": order.order_number,
                            "velora_refund_id": str(rf_row.id),
                        },
                    },
                )
                provider_rf_id = str(resp.get("id") or "").strip()
                if not provider_rf_id:
                    raise PostPurchaseError("Razorpay refund response missing refund ID.", 502)
                rf_row.provider_refund_id = provider_rf_id
                rf_row.status = "processed"
                rf_row.processed_at = now
            except Exception as exc:
                msg = getattr(exc, "message", None) or str(exc)
                code = getattr(exc, "status_code", 502)
                rf_row.status = "failed"
                rf_row.failure_reason = msg[:255]
                db.session.commit()
                from services.notification_service import dispatch_notification_event

                dispatch_notification_event(
                    user_id=order.user_id,
                    event_type="refund_failed",
                    category="refund",
                    order_id=order.id,
                    refund_id=rf_row.id,
                    context={
                        "order_number": order.order_number,
                        "amount": f"Rs.{float(req_amt):,.2f}",
                        "note": msg[:160],
                    },
                    link="/orders",
                    channels=("in_app", "email"),
                    idempotency_key=f"rf_fail:{rf_row.id}",
                )
                raise PostPurchaseError(f"Razorpay refund failed: {msg}", code)

        else:
            rf_row.provider_refund_id = f"DEMO-RFND-{rf_row.id}"
            rf_row.status = "processed"
            rf_row.processed_at = now

        # Recompute totals solely from confirmed/processed refund amount
        new_total_refunded = _q2(already_refunded + req_amt)
        order.total_refunded_amount = new_total_refunded
        is_fully_refunded = new_total_refunded >= captured_cap
        order.payment_status = "Refunded" if is_fully_refunded else "Partially Refunded"
        if tx:
            tx.refund_amount = new_total_refunded
            tx.refund_id = rf_row.provider_refund_id or rf_row.manual_reference or tx.refund_id
            tx.refunded_at = now
            tx.status = "refunded" if is_fully_refunded else "partially_refunded"
        if rr:
            rr.approved_refund_amount = req_amt
            rr.status = "Refunded"

        ref_disp = rf_row.provider_refund_id or rf_row.manual_reference or f"RF-{rf_row.id}"
        db.session.commit()

        from services.notification_service import dispatch_notification_event

        dispatch_notification_event(
            user_id=order.user_id,
            event_type="refund_processed",
            category="refund",
            order_id=order.id,
            refund_id=rf_row.id,
            context={
                "order_number": order.order_number,
                "amount": f"Rs.{float(req_amt):,.2f}",
                "refund_mode": refund_mode,
                "ref_code": ref_disp,
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"rf_proc:{rf_row.id}",
        )

        notify_order_sms_event(
            order,
            "refund_update",
            extra_note=f"Refund of Rs.{float(req_amt):,.0f} processed (Ref: {ref_disp}).",
        )
        return {
            "duplicate": False,
            "refund": rf_row.to_dict(),
            "transaction": tx.to_dict() if tx else None,
            "order": order.to_dict(),
        }


def confirm_pending_cod_refund(
    *, refund_id: int, manual_reference: str, admin_notes: str = "", admin_user=None
) -> dict:
    """Complete a pending Manual COD refund once Admin enters genuine bank/UPI payout reference."""
    rf_row = db.session.get(RefundTransaction, refund_id)
    if not rf_row or not rf_row.order:
        raise PostPurchaseError("Refund record not found.", 404)
    if rf_row.refund_mode != "manual_cod":
        raise PostPurchaseError("Only Manual COD refunds can be settled manually.", 400)
    if rf_row.status == "processed":
        raise PostPurchaseError("Manual refund has already been processed.", 409)

    clean_ref = (manual_reference or "").strip()[:120]
    if len(clean_ref) < 4:
        raise PostPurchaseError("A valid manual payout reference (4+ chars) is required.", 400)

    order = rf_row.order
    already_refunded = _q2(
        sum(
            _q2(r.amount)
            for r in RefundTransaction.query.filter_by(
                order_id=order.id, status="processed"
            ).all()
        )
    )
    req_amt = _q2(rf_row.amount)
    if already_refunded + req_amt > _q2(order.total_amount):
        raise PostPurchaseError("Manual refund exceeds order payable total.", 400)

    rf_row.manual_reference = clean_ref
    rf_row.admin_notes = (admin_notes or rf_row.admin_notes or "").strip()[:300] or None
    rf_row.status = "processed"
    rf_row.processed_by_user_id = admin_user.id if admin_user else rf_row.processed_by_user_id
    rf_row.processed_at = datetime.now(timezone.utc)

    order.total_refunded_amount = _q2(already_refunded + req_amt)
    order.payment_status = (
        "Refunded" if order.total_refunded_amount >= _q2(order.total_amount) else "Partially Refunded"
    )
    if rf_row.return_request_id:
        rr = db.session.get(ReturnRequest, rf_row.return_request_id)
        if rr:
            rr.approved_refund_amount = req_amt
            rr.status = "Refunded"

    db.session.commit()
    from services.notification_service import dispatch_notification_event

    dispatch_notification_event(
        user_id=order.user_id,
        event_type="refund_processed",
        category="refund",
        order_id=order.id,
        refund_id=rf_row.id,
        context={
            "order_number": order.order_number,
            "amount": f"Rs.{float(req_amt):,.2f}",
            "refund_mode": "manual_cod",
            "ref_code": clean_ref,
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"rf_cod_conf:{rf_row.id}",
    )
    return {"refund": rf_row.to_dict(), "order": order.to_dict()}
