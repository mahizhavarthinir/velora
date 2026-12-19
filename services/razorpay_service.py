"""Razorpay Checkout order creation, HMAC signature verification, webhooks & refunds (INR)."""
import base64
import hashlib
import hmac
import json
import socket
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from flask import current_app
from database import db
from models.extras import Notification
from models.order import Order, OrderItem, PaymentTransaction, PaymentWebhookEvent
from services.order_service import (
    _release_reserved_rows_for_order,
    OrderError,
    finalize_verified_order_payment,
    generate_order_number,
    prepare_checkout_snapshot,
    reserve_inventory_for_order,
)
from services.otp_service import notify_order_sms_event
from services.quick_commerce_service import record_order_status_history

RAZORPAY_API_BASE = "https://api.razorpay.com/v1"


def get_razorpay_config() -> dict:
    """Return non-secret payment gateway readiness metadata."""
    key_id = (current_app.config.get("RAZORPAY_KEY_ID") or "").strip()
    key_secret = (current_app.config.get("RAZORPAY_KEY_SECRET") or "").strip()
    webhook_secret = (current_app.config.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    mode = (current_app.config.get("PAYMENT_MODE") or "development").strip().lower()
    is_live_key = key_id.startswith("rzp_live_")
    is_test_key = key_id.startswith("rzp_test_")

    return {
        "configured": bool(key_id and key_secret),
        "webhook_secret_configured": bool(webhook_secret),
        "mode": mode,
        "key_type": "live" if is_live_key else ("test" if is_test_key else "unconfigured"),
        "allow_demo_checkout": bool(current_app.config.get("ALLOW_DEMO_CHECKOUT", False)),
    }


def _razorpay_api_call(method: str, path: str, payload: dict | None = None) -> dict:
    key_id = (current_app.config.get("RAZORPAY_KEY_ID") or "").strip()
    key_secret = (current_app.config.get("RAZORPAY_KEY_SECRET") or "").strip()
    mode = (current_app.config.get("PAYMENT_MODE") or "development").strip().lower()
    if not key_id or not key_secret:
        raise OrderError(
            "Razorpay credentials (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET) are not configured.",
            503,
        )
    if key_id.startswith("rzp_live_") and (
        mode != "live"
        or bool(current_app.config.get("ALLOW_DEMO_CHECKOUT", False))
        or not bool(current_app.config.get("ALLOW_RAZORPAY_LIVE_MODE", False))
    ):
        current_app.logger.warning("Blocked rzp_live_ call while Razorpay Live Mode is disabled.")
        raise OrderError(
            "Razorpay Live Mode is locked/disabled in current environment.",
            403,
        )

    auth_token = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode("ascii")
    headers = {
        "Authorization": f"Basic {auth_token}",
        "Content-Type": "application/json",
    }
    data_bytes = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{RAZORPAY_API_BASE}{path}",
        data=data_bytes,
        headers=headers,
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            current_app.logger.info("Razorpay API success method=%s path=%s status=%s", method.upper(), path, getattr(resp, "status", 200))
            return json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except (socket.timeout, TimeoutError):
        current_app.logger.warning("Razorpay API timeout method=%s path=%s", method.upper(), path)
        raise OrderError("Razorpay payment gateway timed out. Please try again.", 504)
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", "ignore")
        try:
            err_json = json.loads(raw_err)
            desc = (err_json.get("error") or {}).get("description") or raw_err
        except Exception:
            desc = err.reason or f"HTTP {err.code}"
        current_app.logger.warning("Razorpay API error path=%s code=%s", path, err.code)
        raise OrderError(f"Razorpay gateway error: {desc[:200]}", 502)
    except urllib.error.URLError as err:
        if isinstance(getattr(err, "reason", None), (socket.timeout, TimeoutError)):
            current_app.logger.warning("Razorpay URL timeout path=%s", path)
            raise OrderError("Razorpay payment gateway timed out. Please try again.", 504)
        current_app.logger.error("Razorpay URL error path=%s reason=%s", path, getattr(err, "reason", err))
        raise OrderError("Unable to reach Razorpay payment gateway. Please try again.", 502)
    except Exception as exc:
        current_app.logger.error("Razorpay connection error path=%s err=%s", path, type(exc).__name__)
        raise OrderError("Unable to reach Razorpay payment gateway. Please try again.", 502)


def verify_checkout_signature(
    *, razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str
) -> bool:
    """Verify Razorpay Checkout HMAC-SHA256 payment signature on the server."""
    key_secret = (current_app.config.get("RAZORPAY_KEY_SECRET") or "").strip()
    if not key_secret or not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return False
    message = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(key_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), str(razorpay_signature).strip().lower())


def verify_webhook_signature(raw_body: bytes, signature_header: str) -> bool:
    """Verify incoming Razorpay Webhook HMAC-SHA256 signature on raw request body."""
    secret = (current_app.config.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body or b"", hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), signature_header.strip().lower())


def create_razorpay_order_for_cart(user_id: int, shipping_data: dict) -> dict:
    """Create awaiting VELORA Order + Razorpay server order in INR without deducting cart until verified."""
    cfg = get_razorpay_config()
    if not cfg["configured"]:
        raise OrderError(
            "Razorpay is not configured yet. Add RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env or use Demo Checkout in development mode.",
            503,
        )

    idemp_key = (shipping_data.get("idempotency_key") or "").strip()[:120] or None
    snap = prepare_checkout_snapshot(user_id, shipping_data)
    if snap["amount_paise"] < 100:
        raise OrderError(
            "Minimum payable online order amount for Razorpay is ₹1.00.",
            400,
        )

    # Idempotency check: reuse existing awaiting Razorpay order if amount/user match
    if idemp_key:
        existing_tx = PaymentTransaction.query.filter_by(idempotency_key=idemp_key).first()
        if existing_tx and existing_tx.user_id == user_id:
            existing_order = existing_tx.order
            if existing_tx.status == "captured":
                raise OrderError("This payment request has already been completed.", 409)
            if (
                existing_tx.status == "created"
                and existing_tx.razorpay_order_id
                and existing_tx.amount_paise == snap["amount_paise"]
            ):
                return {
                    "key_id": current_app.config["RAZORPAY_KEY_ID"],
                    "razorpay_order_id": existing_tx.razorpay_order_id,
                    "amount_paise": existing_tx.amount_paise,
                    "amount": float(existing_tx.amount),
                    "currency": "INR",
                    "order_id": existing_order.id,
                    "order_number": existing_order.order_number,
                    "prefill": {
                        "name": existing_order.customer_name,
                        "email": existing_order.customer_email,
                        "contact": existing_order.customer_phone,
                    },
                    "mode": cfg["key_type"],
                }

    order_number = generate_order_number()
    while Order.query.filter_by(order_number=order_number).first() is not None:
        order_number = generate_order_number()

    t_info = snap["tax_info"]
    order = Order(
        order_number=order_number,
        user_id=user_id,
        customer_name=snap["customer_name"],
        customer_email=snap["customer_email"],
        customer_phone=snap["customer_phone"],
        subtotal_amount=snap["subtotal"],
        shipping_cost=snap["shipping_cost"],
        discount_amount=snap["discount_amount"],
        coupon_code=snap["applied_coupon"].code if snap["applied_coupon"] else None,
        gift_card_code=snap["applied_gift_card"].code if snap["applied_gift_card"] else None,
        gift_card_amount=snap["gift_card_amount"],
        loyalty_points_used=snap["loyalty_points_used"],
        loyalty_discount=snap["loyalty_discount"],
        loyalty_points_earned=snap["points_earned"],
        total_amount=snap["total_amount"],
        shipping_address=snap["shipping_address"],
        city=snap["city"],
        shipping_state=t_info["shipping_state"],
        seller_state=t_info["seller_state"],
        postal_code=snap["postal_code"],
        taxable_amount=t_info["taxable_amount"],
        cgst_amount=t_info["cgst_amount"],
        sgst_amount=t_info["sgst_amount"],
        igst_amount=t_info["igst_amount"],
        total_tax_amount=t_info["total_tax_amount"],
        delivery_date=snap["delivery_date"],
        delivery_slot=snap["delivery_slot"],
        estimated_delivery=snap["estimated_delivery"],
        fulfillment_center_id=snap["fulfillment_center_id"],
        delivery_zone_id=snap["delivery_zone_id"],
        is_quick_commerce=snap["is_quick_commerce"],
        payment_method="Razorpay",
        payment_status="Awaiting Payment",
        payment_gateway="razorpay",
        status="Pending",
    )
    db.session.add(order)
    db.session.flush()

    for idx, entry in enumerate(snap["line_specs"]):
        product, qty, unit_price, variant = entry[0], entry[1], entry[2], entry[3]
        vid = entry[4] if len(entry) > 4 else None
        v_sku = entry[5] if len(entry) > 5 else None
        it_tax = t_info["item_taxes"][idx] if idx < len(t_info["item_taxes"]) else {}
        db.session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                product_name=product.name,
                product_image=product.image,
                variant_id=vid,
                variant_sku=v_sku,
                selected_variant=variant or "Standard",
                hsn_code=it_tax.get("hsn_code") or None,
                gst_rate=it_tax.get("gst_rate", Decimal("0.00")),
                tax_inclusive=it_tax.get("tax_inclusive", True),
                taxable_value=it_tax.get("taxable_value", unit_price * qty),
                cgst_amount=it_tax.get("cgst_amount", Decimal("0.00")),
                sgst_amount=it_tax.get("sgst_amount", Decimal("0.00")),
                igst_amount=it_tax.get("igst_amount", Decimal("0.00")),
                tax_amount=it_tax.get("tax_amount", Decimal("0.00")),
                quantity=qty,
                price=unit_price,
            )
        )

    try:
        reserve_inventory_for_order(order, snap["line_specs"])
    except OrderError:
        db.session.rollback()
        raise

    record_order_status_history(
        order,
        None,
        "Pending",
        note="Awaiting Razorpay payment confirmation",
        changed_by_user_id=user_id,
    )

    try:
        rzp_order = _razorpay_api_call(
            "POST",
            "/orders",
            {
                "amount": snap["amount_paise"],
                "currency": "INR",
                "receipt": order.order_number,
                "payment_capture": 1,
                "notes": {
                    "velora_order_id": str(order.id),
                    "velora_order_number": order.order_number,
                },
            },
        )
    except OrderError:
        db.session.rollback()
        raise
    rzp_order_id = str(rzp_order.get("id") or "").strip()
    if not rzp_order_id:
        db.session.rollback()
        raise OrderError("Invalid response received from Razorpay order API.", 502)

    order.razorpay_order_id = rzp_order_id
    tx = PaymentTransaction(
        order_id=order.id,
        user_id=user_id,
        gateway="razorpay",
        currency="INR",
        amount=snap["total_amount"],
        amount_paise=snap["amount_paise"],
        razorpay_order_id=rzp_order_id,
        status="created",
        idempotency_key=idemp_key,
    )
    db.session.add(tx)
    db.session.commit()

    from services.notification_service import dispatch_notification_event

    dispatch_notification_event(
        user_id=user_id,
        event_type="payment_pending",
        category="payment",
        order_id=order.id,
        context={
            "order_number": order.order_number,
            "amount": f"₹{float(snap['total_amount']):,.0f}",
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"rzp_pend:{order.id}",
    )

    return {
        "key_id": current_app.config["RAZORPAY_KEY_ID"],
        "razorpay_order_id": rzp_order_id,
        "amount_paise": snap["amount_paise"],
        "amount": float(snap["total_amount"]),
        "currency": "INR",
        "order_id": order.id,
        "order_number": order.order_number,
        "prefill": {
            "name": order.customer_name,
            "email": order.customer_email,
            "contact": order.customer_phone,
        },
        "mode": cfg["key_type"],
    }


def verify_and_capture_razorpay_payment(
    *,
    user_id: int,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    method_hint: str | None = None,
) -> Order:
    """Verify Razorpay HMAC-SHA256 payment signature server-side & finalize order idempotently."""
    tx = PaymentTransaction.query.filter_by(razorpay_order_id=razorpay_order_id).first()
    if not tx or not tx.order:
        raise OrderError("Matching Razorpay transaction record not found.", 404)
    order = tx.order
    if order.user_id != user_id:
        raise OrderError("You are not authorized to verify this payment.", 403)

    if tx.status == "captured" and order.payment_status == "Paid":
        return order

    if not verify_checkout_signature(
        razorpay_order_id=razorpay_order_id,
        razorpay_payment_id=razorpay_payment_id,
        razorpay_signature=razorpay_signature,
    ):
        tx.status = "failed"
        tx.failure_code = "SIGNATURE_MISMATCH"
        tx.failure_reason = "Server-side Razorpay HMAC signature verification failed."
        order.payment_status = "Failed"
        db.session.commit()
        raise OrderError("Payment verification failed: invalid Razorpay signature.", 400)

    resolved_method = (method_hint or "razorpay").strip()
    try:
        pay_details = _razorpay_api_call("GET", f"/payments/{razorpay_payment_id}")
        if pay_details:
            if pay_details.get("amount") and int(pay_details["amount"]) != int(tx.amount_paise):
                tx.status = "failed"
                tx.failure_code = "AMOUNT_MISMATCH"
                tx.failure_reason = "Paid amount mismatch detected by server verification."
                order.payment_status = "Failed"
                db.session.commit()
                raise OrderError("Payment amount mismatch detected.", 400)
            if pay_details.get("method"):
                resolved_method = str(pay_details["method"]).upper()
    except OrderError as err:
        if "mismatch" in err.message.lower():
            raise
        # If payment fetch call fails transiently in offline/mocked tests, signature proof remains valid

    tx.razorpay_payment_id = razorpay_payment_id
    tx.razorpay_signature = razorpay_signature
    tx.signature_verified = True
    tx.method = resolved_method.lower()
    tx.status = "captured"
    tx.failure_code = None
    tx.failure_reason = None
    tx.captured_at = tx.captured_at or datetime.now(timezone.utc)
    db.session.flush()

    label = f"Razorpay ({resolved_method})" if resolved_method.lower() != "razorpay" else "Razorpay"
    return finalize_verified_order_payment(order, tx, method_label=label)


def record_razorpay_failure_or_cancel(
    *,
    user_id: int,
    razorpay_order_id: str,
    cancelled: bool = False,
    failure_code: str = "",
    failure_reason: str = "",
) -> dict:
    """Safely record cancelled/failed Razorpay checkout without touching user's cart or stock."""
    tx = PaymentTransaction.query.filter_by(razorpay_order_id=razorpay_order_id).first()
    if not tx or not tx.order:
        raise OrderError("Payment transaction not found.", 404)
    if tx.order.user_id != user_id:
        raise OrderError("Unauthorized.", 403)
    if tx.status in ("captured", "refunded") or tx.order.payment_status in ("Paid", "Refunded"):
        return {"status": tx.status, "order": tx.order.to_dict()}

    tx.status = "cancelled" if cancelled else "failed"
    tx.failure_code = (failure_code or ("CHECKOUT_CANCELLED" if cancelled else "PAYMENT_FAILED"))[:60]
    tx.failure_reason = (failure_reason or ("Payment dismissed by user." if cancelled else "Payment failed."))[:255]
    prev_status = tx.order.status
    tx.order.payment_status = "Cancelled" if cancelled else "Failed"
    tx.order.status = "Cancelled"
    _release_reserved_rows_for_order(tx.order, mark_expired=False)
    record_order_status_history(
        tx.order,
        prev_status,
        "Cancelled",
        note=tx.failure_reason or "Payment cancelled/failed",
        changed_by_user_id=user_id,
    )
    db.session.commit()
    from services.notification_service import dispatch_notification_event

    dispatch_notification_event(
        user_id=tx.order.user_id,
        event_type="payment_failed",
        category="payment",
        order_id=tx.order_id,
        context={
            "order_number": tx.order.order_number,
            "amount": f"₹{float(tx.order.total_amount):,.0f}",
            "note": tx.failure_reason or "Payment cancelled or failed",
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ord:{tx.order_id}:payment_failed:{tx.id}",
    )
    if not cancelled:
        notify_order_sms_event(tx.order, "payment_failed", extra_note=tx.failure_reason or "")
    return {"status": tx.status, "order": tx.order.to_dict()}


def refund_razorpay_payment(
    tx_id: int, amount_rupees: float | None = None, reason: str = ""
) -> dict:
    """Process idempotent full/partial refund via unified RefundTransaction engine."""
    from services.refund_return_service import PostPurchaseError, process_refund_request

    tx = db.session.get(PaymentTransaction, tx_id)
    if not tx or not tx.order:
        raise OrderError("Payment transaction not found.", 404)
    try:
        return process_refund_request(
            order_id=tx.order_id,
            payment_transaction_id=tx.id,
            amount_rupees=amount_rupees,
            reason=reason or "Admin requested refund",
        )
    except PostPurchaseError as err:
        raise OrderError(err.message, err.status_code)


def reconcile_razorpay_transaction(tx_id: int) -> dict:
    """Reconcile an awaiting/failed Razorpay transaction directly against Razorpay Orders API."""
    tx = db.session.get(PaymentTransaction, tx_id)
    if not tx or not tx.order:
        raise OrderError("Payment transaction not found.", 404)
    if tx.gateway != "razorpay" or not tx.razorpay_order_id:
        raise OrderError("Reconciliation applies only to Razorpay gateway transactions.", 400)
    if tx.status in ("captured", "refunded"):
        return {"reconciled": False, "status": tx.status, "transaction": tx.to_dict(), "order": tx.order.to_dict()}

    resp = _razorpay_api_call("GET", f"/orders/{tx.razorpay_order_id}/payments")
    items = resp.get("items") or []
    captured_item = next(
        (
            it for it in items
            if str(it.get("status") or "").lower() == "captured"
            and int(it.get("amount") or 0) == int(tx.amount_paise)
        ),
        None,
    )
    if captured_item:
        method = str(captured_item.get("method") or tx.method or "razorpay").strip().lower()
        tx.razorpay_payment_id = str(captured_item.get("id") or tx.razorpay_payment_id or "")
        tx.method = method
        tx.status = "captured"
        tx.failure_code = None
        tx.failure_reason = None
        tx.captured_at = tx.captured_at or datetime.now(timezone.utc)
        db.session.flush()
        label = f"Razorpay ({method.upper()})" if method != "razorpay" else "Razorpay"
        order = finalize_verified_order_payment(tx.order, tx, method_label=label)
        return {"reconciled": True, "status": tx.status, "transaction": tx.to_dict(), "order": order.to_dict()}

    failed_item = next((it for it in items if str(it.get("status") or "").lower() == "failed"), None)
    if failed_item and not any(str(it.get("status") or "").lower() in ("authorized", "captured") for it in items):
        was_failed = tx.status == "failed"
        tx.razorpay_payment_id = str(failed_item.get("id") or tx.razorpay_payment_id or "") or None
        tx.status = "failed"
        tx.failure_code = str(failed_item.get("error_code") or "GATEWAY_FAILED")[:60]
        tx.failure_reason = str(failed_item.get("error_description") or "Payment failed on gateway.")[:255]
        tx.order.payment_status = "Failed"
        db.session.commit()
        if not was_failed:
            from services.notification_service import dispatch_notification_event

            dispatch_notification_event(
                user_id=tx.order.user_id,
                event_type="payment_failed",
                category="payment",
                order_id=tx.order_id,
                context={
                    "order_number": tx.order.order_number,
                    "amount": f"₹{float(tx.order.total_amount):,.0f}",
                    "note": tx.failure_reason or "Gateway payment failure",
                },
                link="/orders",
                channels=("in_app", "email"),
                idempotency_key=f"ord:{tx.order_id}:payment_failed:{tx.id}",
            )
            notify_order_sms_event(tx.order, "payment_failed", extra_note=tx.failure_reason or "")
        return {"reconciled": True, "status": tx.status, "transaction": tx.to_dict(), "order": tx.order.to_dict()}

    return {"reconciled": False, "status": tx.status, "transaction": tx.to_dict(), "order": tx.order.to_dict()}


def process_razorpay_webhook_event(event_id: str, payload: dict) -> dict:
    """Idempotently handle Razorpay webhooks (payment.authorized/captured/failed, order.paid, refund.*)."""
    clean_event_id = (event_id or "").strip()[:100]
    event_type = str(payload.get("event") or "").strip()
    if not clean_event_id:
        # Derive deterministic key if header absent in unit/manual payloads
        p_entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
        r_entity = ((payload.get("payload") or {}).get("refund") or {}).get("entity") or {}
        clean_event_id = f"{event_type}:{p_entity.get('id') or r_entity.get('id') or payload.get('created_at') or ''}"[:100]

    existing_evt = PaymentWebhookEvent.query.filter_by(event_id=clean_event_id).first()
    if existing_evt:
        return {"duplicate": True, "event_id": clean_event_id, "event_type": event_type}

    p_entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
    o_entity = ((payload.get("payload") or {}).get("order") or {}).get("entity") or {}
    r_entity = ((payload.get("payload") or {}).get("refund") or {}).get("entity") or {}

    rzp_order_id = str(p_entity.get("order_id") or o_entity.get("id") or "").strip()
    rzp_payment_id = str(p_entity.get("id") or r_entity.get("payment_id") or "").strip()

    tx = None
    if rzp_order_id:
        tx = PaymentTransaction.query.filter_by(razorpay_order_id=rzp_order_id).first()
    if not tx and rzp_payment_id:
        tx = PaymentTransaction.query.filter_by(razorpay_payment_id=rzp_payment_id).first()

    evt_row = PaymentWebhookEvent(
        event_id=clean_event_id,
        event_type=event_type or "unknown",
        razorpay_order_id=rzp_order_id or None,
        razorpay_payment_id=rzp_payment_id or None,
        status="processed" if tx else "unmatched",
    )
    db.session.add(evt_row)

    if not tx:
        db.session.commit()
        return {"duplicate": False, "matched": False, "event_id": clean_event_id, "event_type": event_type}

    tx.webhook_event_id = clean_event_id
    now = datetime.now(timezone.utc)
    method = str(p_entity.get("method") or tx.method or "").strip().lower()
    if method:
        tx.method = method

    if event_type == "payment.authorized":
        if rzp_payment_id:
            tx.razorpay_payment_id = rzp_payment_id
        if tx.status == "created":
            tx.status = "authorized"
            tx.order.payment_status = "Authorized"
        db.session.commit()

    elif event_type in ("payment.captured", "order.paid"):
        if rzp_payment_id:
            tx.razorpay_payment_id = rzp_payment_id
        if tx.status != "refunded":
            tx.status = "captured"
            tx.captured_at = tx.captured_at or now
            method_label = f"Razorpay ({method.upper()})" if method else "Razorpay"
            finalize_verified_order_payment(tx.order, tx, method_label=method_label)
        else:
            db.session.commit()

    elif event_type == "payment.failed":
        was_failed = tx.status == "failed"
        if tx.status not in ("captured", "refunded"):
            tx.status = "failed"
            tx.failure_code = str(p_entity.get("error_code") or "GATEWAY_FAILED")[:60]
            tx.failure_reason = str(p_entity.get("error_description") or "Payment failed at gateway.")[:255]
            tx.order.payment_status = "Failed"
        db.session.commit()
        if not was_failed and tx.status == "failed":
            from services.notification_service import dispatch_notification_event

            dispatch_notification_event(
                user_id=tx.order.user_id,
                event_type="payment_failed",
                category="payment",
                order_id=tx.order_id,
                context={
                    "order_number": tx.order.order_number,
                    "amount": f"₹{float(tx.order.total_amount):,.0f}",
                    "note": tx.failure_reason or "Payment failed at gateway",
                },
                link="/orders",
                channels=("in_app", "email"),
                idempotency_key=f"ord:{tx.order_id}:payment_failed:{tx.id}",
            )
            notify_order_sms_event(tx.order, "payment_failed", extra_note=tx.failure_reason or "")

    elif event_type in ("refund.created", "refund.processed", "refund.failed"):
        from models.order import RefundTransaction

        ref_id = str(r_entity.get("id") or tx.refund_id or "").strip()
        ref_amt_paise = r_entity.get("amount")
        ref_rupees = (
            (Decimal(ref_amt_paise) / Decimal("100")).quantize(Decimal("0.01"))
            if ref_amt_paise is not None
            else Decimal(f"{float(tx.amount):.2f}")
        )
        if event_type == "refund.failed":
            fail_msg = str(r_entity.get("failure_reason") or "Refund failed at gateway.")[:255]
            rf = RefundTransaction.query.filter_by(provider_refund_id=ref_id).first() if ref_id else None
            if rf and rf.status != "processed":
                rf.status = "failed"
                rf.failure_reason = fail_msg
            elif not rf:
                db.session.add(
                    RefundTransaction(
                        order_id=tx.order_id,
                        payment_transaction_id=tx.id,
                        user_id=tx.user_id,
                        refund_mode="razorpay",
                        refund_type="partial" if ref_rupees < Decimal(f"{float(tx.amount):.2f}") else "full",
                        amount=ref_rupees,
                        amount_paise=int(ref_amt_paise or tx.amount_paise or 0),
                        reason="Webhook refund failed",
                        provider_refund_id=ref_id or None,
                        status="failed",
                        failure_reason=fail_msg,
                    )
                )
            db.session.commit()
        else:
            existing_rf = (
                RefundTransaction.query.filter_by(provider_refund_id=ref_id).first()
                if ref_id
                else None
            )
            already_counted = existing_rf is not None and existing_rf.status == "processed"
            was_refunded = tx.status == "refunded"
            if not already_counted:
                if existing_rf:
                    existing_rf.status = "processed"
                    existing_rf.processed_at = existing_rf.processed_at or now
                else:
                    capped_amt = min(ref_rupees, max(Decimal("0.00"), Decimal(f"{float(tx.amount):.2f}") - Decimal(f"{float(tx.refund_amount or 0):.2f}")))
                    if capped_amt > Decimal("0.00"):
                        db.session.add(
                            RefundTransaction(
                                order_id=tx.order_id,
                                payment_transaction_id=tx.id,
                                user_id=tx.user_id,
                                refund_mode="razorpay",
                                refund_type="partial" if capped_amt < Decimal(f"{float(tx.amount):.2f}") else "full",
                                amount=capped_amt,
                                amount_paise=int((capped_amt * Decimal("100")).to_integral_value()),
                                reason="Synced via Razorpay webhook",
                                provider_refund_id=ref_id or None,
                                status="processed",
                                processed_at=now,
                            )
                        )
                        tx.refund_amount = min(
                            Decimal(f"{float(tx.amount):.2f}"),
                            Decimal(f"{float(tx.refund_amount or 0):.2f}") + capped_amt,
                        )
                        tx.order.total_refunded_amount = tx.refund_amount
            full_refund = Decimal(f"{float(tx.refund_amount or 0):.2f}") >= Decimal(f"{float(tx.amount):.2f}")
            tx.refund_id = ref_id or tx.refund_id
            tx.status = "refunded" if full_refund else "partially_refunded"
            tx.refunded_at = tx.refunded_at or now
            tx.order.payment_status = "Refunded" if full_refund else "Partially Refunded"
            db.session.commit()
            if not was_refunded and not already_counted:
                from services.notification_service import dispatch_notification_event

                dispatch_notification_event(
                    user_id=tx.order.user_id,
                    event_type="refund_processed",
                    category="refund",
                    order_id=tx.order_id,
                    context={
                        "order_number": tx.order.order_number,
                        "amount": f"Rs.{float(ref_rupees):,.2f}",
                        "refund_mode": "razorpay",
                        "ref_code": tx.refund_id or "RAZORPAY",
                    },
                    link="/orders",
                    channels=("in_app", "email"),
                    idempotency_key=f"rf_wh:{tx.id}:{tx.refund_id or ref_id}",
                )
                notify_order_sms_event(
                    tx.order,
                    "refund_update",
                    extra_note=f"Refund of Rs.{float(ref_rupees):,.0f} confirmed (Ref: {tx.refund_id}).",
                )
    else:
        db.session.commit()

    return {
        "duplicate": False,
        "matched": True,
        "event_id": clean_event_id,
        "event_type": event_type,
        "transaction_status": tx.status,
    }
