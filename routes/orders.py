import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from flask import Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request, stream_with_context, url_for
from database import db
from models.extras import Address, CancellationRequest, Notification, ReturnRequest
from models.operations import OrderStatusHistory
from models.order import Order, RefundTransaction
from services.auth_service import admin_required, get_current_user, login_required
from services.invoice_service import generate_order_invoice_pdf
from services.order_service import (
    OrderError,
    cancel_customer_order,
    create_order_from_cart,
    prepare_checkout_snapshot,
    update_order_status,
)
from services.quick_commerce_service import can_user_view_order
from services.razorpay_service import (
    create_razorpay_order_for_cart,
    get_razorpay_config,
    process_razorpay_webhook_event,
    record_razorpay_failure_or_cancel,
    verify_and_capture_razorpay_payment,
    verify_webhook_signature,
)
from services.refund_return_service import (
    PostPurchaseError,
    cancel_order_or_item,
    create_customer_return_request,
    get_effective_return_policy,
)
from services.security_service import check_rate_limit, record_audit_log, validate_image_upload

orders_bp = Blueprint("orders", __name__)


@orders_bp.route("/api/checkout/quote", methods=["POST"])
@login_required
def api_checkout_quote():
    """Return authoritative server-computed checkout quote including GST, delivery fee & discounts."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    fallback_payload = {
        "customer_name": (data.get("customer_name") or user.name or "Customer").strip(),
        "customer_email": (data.get("customer_email") or user.email).strip(),
        "customer_phone": (data.get("customer_phone") or user.phone or "9999999999").strip(),
        "shipping_address": (data.get("shipping_address") or "Address preview").strip(),
        "city": (data.get("city") or "Bengaluru").strip(),
        "postal_code": (data.get("postal_code") or user.delivery_pincode or "560001").strip(),
        "shipping_state": data.get("shipping_state") or data.get("state") or "",
        "coupon_code": data.get("coupon_code") or "",
        "gift_card_code": data.get("gift_card_code") or "",
        "use_loyalty_points": bool(data.get("use_loyalty_points", False)),
        "delivery_mode": data.get("delivery_mode") or "standard",
    }
    try:
        snap = prepare_checkout_snapshot(user.id, fallback_payload)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    t_info = snap["tax_info"]
    return (
        jsonify(
            {
                "subtotal": float(snap["subtotal"]),
                "discount_amount": float(snap["discount_amount"]),
                "shipping_cost": float(snap["shipping_cost"]),
                "loyalty_discount": float(snap["loyalty_discount"]),
                "gift_card_amount": float(snap["gift_card_amount"]),
                "seller_state": t_info["seller_state"],
                "shipping_state": t_info["shipping_state"],
                "is_intra_state": t_info["is_intra_state"],
                "taxable_amount": float(t_info["taxable_amount"]),
                "cgst_amount": float(t_info["cgst_amount"]),
                "sgst_amount": float(t_info["sgst_amount"]),
                "igst_amount": float(t_info["igst_amount"]),
                "total_tax_amount": float(t_info["total_tax_amount"]),
                "exclusive_tax_added": float(t_info["exclusive_tax_added"]),
                "unverified_tax_items": t_info["unverified_tax_items"],
                "total_amount": float(snap["total_amount"]),
                "is_quick_commerce": snap["is_quick_commerce"],
                "estimated_delivery": snap["estimated_delivery"],
            }
        ),
        200,
    )


@orders_bp.route("/checkout")
@login_required
def checkout_page():
    user = get_current_user()
    addresses = Address.query.filter_by(user_id=user.id).order_by(
        Address.is_default.desc(), Address.created_at.desc()
    ).all()
    today = datetime.now(timezone.utc)
    delivery_dates = [
        (today + timedelta(days=d)).strftime("%a, %b %d") for d in range(2, 7)
    ]
    return render_template(
        "checkout.html",
        saved_addresses=addresses,
        delivery_dates=delivery_dates,
        payment_config=get_razorpay_config(),
    )


@orders_bp.route("/order-success/<int:order_id>")
@login_required
def order_success_page(order_id: int):
    user = get_current_user()
    order = db.session.get(Order, order_id)
    if not order:
        abort(404)
    if order.user_id != user.id and user.role != "admin":
        abort(403)
    if order.payment_status not in ("Paid", "Demo Paid", "Refunded"):
        return redirect(url_for("orders.orders_page"))
    return render_template("order_success.html", order=order)


@orders_bp.route("/orders")
@login_required
def orders_page():
    return render_template("orders.html")


@orders_bp.route("/api/orders", methods=["POST"])
@login_required
def api_create_order():
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    try:
        order = create_order_from_cart(user.id, data)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify(
        {
            "message": "Order placed successfully.",
            "order": order.to_dict(),
        }
    ), 201


@orders_bp.route("/api/orders", methods=["GET"])
@login_required
def api_list_orders():
    user = get_current_user()
    scope = request.args.get("scope", "mine")

    if user.role == "admin" and scope == "all":
        orders = Order.query.order_by(Order.created_at.desc()).all()
    else:
        orders = (
            Order.query.filter_by(user_id=user.id)
            .order_by(Order.created_at.desc())
            .all()
        )

    return jsonify({"orders": [order.to_dict() for order in orders]}), 200


@orders_bp.route("/api/orders/<int:order_id>", methods=["GET"])
@login_required
def api_get_order(order_id: int):
    user = get_current_user()
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404

    if not can_user_view_order(user, order):
        return jsonify({"error": "You are not authorized to view this order."}), 403

    return jsonify({"order": order.to_dict()}), 200


@orders_bp.route("/api/orders/<int:order_id>/tracking", methods=["GET"])
@login_required
def api_get_order_tracking(order_id: int):
    """Authenticated HTTP fallback returning persistent OrderStatusHistory and delivery metadata."""
    user = get_current_user()
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if not can_user_view_order(user, order):
        return jsonify({"error": "You are not authorized to track this order."}), 403

    history_rows = (
        OrderStatusHistory.query.filter_by(order_id=order.id)
        .order_by(OrderStatusHistory.id.asc())
        .all()
    )
    last_id = history_rows[-1].id if history_rows else 0
    return (
        jsonify(
            {
                "order_id": order.id,
                "order_number": order.order_number,
                "status": order.status,
                "delivery_status": order.delivery_status or order.status,
                "estimated_delivery": order.estimated_delivery or "",
                "is_quick_commerce": bool(order.is_quick_commerce),
                "fulfillment_center": (
                    order.fulfillment_center.to_dict()
                    if order.fulfillment_center
                    else None
                ),
                "delivery_partner": (
                    order.delivery_partner.to_dict(include_contact=(user.role == "admin"))
                    if order.delivery_partner
                    else None
                ),
                "status_history": [h.to_dict() for h in history_rows],
                "delivery_attempts": [a.to_dict() for a in order.delivery_attempts],
                "last_event_id": last_id,
                "server_time": datetime.now(timezone.utc).isoformat(),
            }
        ),
        200,
    )


@orders_bp.route("/api/orders/<int:order_id>/stream", methods=["GET"])
@login_required
def api_stream_order_tracking(order_id: int):
    """Server-Sent Events (SSE) live order tracking with Last-Event-ID replay & heartbeats."""
    user = get_current_user()
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if not can_user_view_order(user, order):
        return jsonify({"error": "You are not authorized to track this order."}), 403

    raw_last = (
        request.headers.get("Last-Event-ID")
        or request.args.get("last_event_id")
        or "0"
    )
    try:
        last_event_id = max(0, int(raw_last))
    except (TypeError, ValueError):
        last_event_id = 0

    once_only = str(request.args.get("once") or "0").lower() in ("1", "true", "yes")
    try:
        max_seconds = min(30.0, max(0.5, float(request.args.get("max_seconds") or 20.0)))
    except (TypeError, ValueError):
        max_seconds = 20.0
    try:
        heartbeat_every = min(15.0, max(1.0, float(request.args.get("heartbeat_sec") or 10.0)))
    except (TypeError, ValueError):
        heartbeat_every = 10.0

    def _sse_pack(event_name: str, payload: dict, event_id: int | None = None) -> str:
        lines = []
        if event_id is not None:
            lines.append(f"id: {event_id}")
        lines.append(f"event: {event_name}")
        lines.append(f"data: {json.dumps(payload)}")
        return "\n".join(lines) + "\n\n"

    @stream_with_context
    def event_stream():
        cursor = last_event_id
        start_ts = time.monotonic()
        last_hb = start_ts
        try:
            yield "retry: 3000\n\n"

            history = (
                OrderStatusHistory.query.filter(
                    OrderStatusHistory.order_id == order_id,
                    OrderStatusHistory.id > cursor,
                )
                .order_by(OrderStatusHistory.id.asc())
                .all()
            )
            current_order = db.session.get(Order, order_id)
            if cursor == 0 and current_order:
                yield _sse_pack(
                    "tracking_snapshot",
                    {
                        "order_id": current_order.id,
                        "order_number": current_order.order_number,
                        "status": current_order.status,
                        "delivery_status": current_order.delivery_status or current_order.status,
                        "estimated_delivery": current_order.estimated_delivery or "",
                        "history_count": len(history),
                    },
                    event_id=history[-1].id if history else 0,
                )

            for h in history:
                cursor = h.id
                yield _sse_pack(
                    "status_update",
                    {
                        **h.to_dict(),
                        "order_status": current_order.status if current_order else h.to_status,
                        "delivery_status": current_order.delivery_status if current_order else "",
                    },
                    event_id=h.id,
                )

            if once_only:
                yield f": heartbeat {datetime.now(timezone.utc).isoformat()}\n\n"
                return

            while (time.monotonic() - start_ts) < max_seconds:
                time.sleep(0.5)
                db.session.expire_all()
                newer = (
                    OrderStatusHistory.query.filter(
                        OrderStatusHistory.order_id == order_id,
                        OrderStatusHistory.id > cursor,
                    )
                    .order_by(OrderStatusHistory.id.asc())
                    .all()
                )
                if newer:
                    refreshed = db.session.get(Order, order_id)
                    for h in newer:
                        cursor = h.id
                        yield _sse_pack(
                            "status_update",
                            {
                                **h.to_dict(),
                                "order_status": refreshed.status if refreshed else h.to_status,
                                "delivery_status": refreshed.delivery_status if refreshed else "",
                            },
                            event_id=h.id,
                        )
                elif (time.monotonic() - last_hb) >= heartbeat_every:
                    last_hb = time.monotonic()
                    yield f": heartbeat {datetime.now(timezone.utc).isoformat()}\n\n"
        except GeneratorExit:
            return
        finally:
            db.session.remove()

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@orders_bp.route("/api/orders/<int:order_id>/status", methods=["PUT"])
@admin_required
def api_update_order_status(order_id: int):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    note = (data.get("note") or "").strip()
    if not new_status:
        return jsonify({"error": "Order status is required."}), 400

    admin = get_current_user()
    try:
        order = update_order_status(
            order_id,
            new_status,
            note=note,
            actor_user_id=admin.id if admin else None,
        )
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="order_status_updated",
        target_type="order",
        target_id=order.id,
        details=f"order_number={order.order_number} status={order.status}",
        actor_user=admin,
    )

    return jsonify(
        {
            "message": f"Order status updated to {order.status}.",
            "order": order.to_dict(),
        }
    ), 200


@orders_bp.route("/api/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def api_cancel_order(order_id: int):
    user = get_current_user()
    if user.role == "delivery_partner":
        return jsonify({"error": "Delivery partners cannot cancel customer orders."}), 403

    allowed, retry_after = check_rate_limit("order_cancel", str(user.id), limit=20, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many cancellation requests. Wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    raw_item_id = data.get("order_item_id")
    item_id = int(raw_item_id) if raw_item_id not in (None, "") else None
    raw_qty = data.get("quantity") or data.get("cancel_quantity")
    cancel_qty = int(raw_qty) if raw_qty not in (None, "") else None

    try:
        result = cancel_order_or_item(
            order_id=order_id,
            user_id=user.id,
            order_item_id=item_id,
            cancel_quantity=cancel_qty,
            reason_code=data.get("reason_code") or "changed_mind",
            reason_text=data.get("reason") or "",
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify(result), 200


@orders_bp.route("/api/cancellations", methods=["GET"])
@login_required
def api_customer_cancellations():
    user = get_current_user()
    if user.role == "delivery_partner":
        return jsonify({"error": "Not authorized."}), 403
    rows = (
        CancellationRequest.query.filter_by(user_id=user.id)
        .order_by(CancellationRequest.created_at.desc())
        .all()
    )
    return jsonify({"cancellations": [c.to_dict() for c in rows]}), 200


@orders_bp.route("/api/refunds/mine", methods=["GET"])
@login_required
def api_customer_refunds():
    user = get_current_user()
    if user.role == "delivery_partner":
        return jsonify({"error": "Delivery partners cannot access refund records."}), 403
    rows = (
        RefundTransaction.query.filter_by(user_id=user.id)
        .order_by(RefundTransaction.created_at.desc())
        .all()
    )
    return jsonify({"refunds": [r.to_dict() for r in rows]}), 200


@orders_bp.route("/api/orders/<int:order_id>/invoice", methods=["GET"])
@login_required
def api_download_invoice(order_id: int):
    user = get_current_user()
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    if order.user_id != user.id and user.role != "admin":
        return jsonify({"error": "Not authorized to download this invoice."}), 403

    pdf_bytes = generate_order_invoice_pdf(order)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="VELORA-Invoice-{order.order_number}.pdf"'
        },
    )


@orders_bp.route("/api/returns/upload-evidence", methods=["POST"])
@login_required
def api_upload_return_evidence():
    user = get_current_user()
    if user.role == "delivery_partner":
        return jsonify({"error": "Not authorized."}), 403
    file_obj = request.files.get("image")
    if not file_obj:
        return jsonify({"error": "Supporting image file is required."}), 400
    ok, err, raw_bytes = validate_image_upload(file_obj)
    if not ok:
        return jsonify({"error": err}), 400
    ext = (file_obj.filename.rsplit(".", 1)[-1].lower() if "." in (file_obj.filename or "") else "jpg")
    if ext not in ("png", "jpg", "jpeg", "webp", "gif"):
        ext = "jpg"
    fname = f"return_ev_{user.id}_{uuid.uuid4().hex[:10]}.{ext}"
    out_path = os.path.join(current_app.config["UPLOAD_FOLDER"], fname)
    with open(out_path, "wb") as fp:
        fp.write(raw_bytes)
    return jsonify({"image_url": f"/static/uploads/{fname}"}), 201


@orders_bp.route("/api/returns", methods=["GET", "POST"])
@login_required
def api_customer_returns():
    user = get_current_user()
    if user.role == "delivery_partner":
        return jsonify({"error": "Delivery partners cannot create or view customer return requests."}), 403

    if request.method == "GET":
        rows = (
            ReturnRequest.query.filter_by(user_id=user.id)
            .order_by(ReturnRequest.created_at.desc())
            .all()
        )
        default_policy = get_effective_return_policy(None)
        return jsonify(
            {"returns": [r.to_dict() for r in rows], "default_policy": default_policy.to_dict()}
        ), 200

    allowed, retry_after = check_rate_limit("returns_create", str(user.id), limit=20, window_seconds=300)
    if not allowed:
        return jsonify({"error": f"Too many return requests. Wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    try:
        rr = create_customer_return_request(user_id=user.id, payload=data)
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "Return request submitted.", "return_request": rr.to_dict()}), 201


@orders_bp.route("/api/payments/config", methods=["GET"])
def api_payment_config():
    """Return non-secret payment gateway readiness metadata for checkout UI."""
    return jsonify(get_razorpay_config()), 200


@orders_bp.route("/api/payments/razorpay/create-order", methods=["POST"])
@login_required
def api_razorpay_create_order():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        checkout_payload = create_razorpay_order_for_cart(user.id, data)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code
    return jsonify(checkout_payload), 201


@orders_bp.route("/api/payments/razorpay/verify", methods=["POST"])
@login_required
def api_razorpay_verify_payment():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    rp_order_id = (data.get("razorpay_order_id") or "").strip()
    rp_payment_id = (data.get("razorpay_payment_id") or "").strip()
    rp_signature = (data.get("razorpay_signature") or "").strip()
    method_hint = (data.get("payment_method") or "").strip() or None

    try:
        order = verify_and_capture_razorpay_payment(
            user_id=user.id,
            razorpay_order_id=rp_order_id,
            razorpay_payment_id=rp_payment_id,
            razorpay_signature=rp_signature,
            method_hint=method_hint,
        )
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    return (
        jsonify(
            {
                "message": "Payment verified and order confirmed.",
                "order": order.to_dict(),
            }
        ),
        200,
    )


@orders_bp.route("/api/payments/razorpay/failure", methods=["POST"])
@login_required
def api_razorpay_record_failure():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    rp_order_id = (data.get("razorpay_order_id") or "").strip()
    if not rp_order_id:
        return jsonify({"error": "razorpay_order_id is required."}), 400
    try:
        result = record_razorpay_failure_or_cancel(
            user_id=user.id,
            razorpay_order_id=rp_order_id,
            cancelled=bool(data.get("cancelled")),
            failure_code=(data.get("code") or "").strip(),
            failure_reason=(data.get("reason") or "").strip(),
        )
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code
    return jsonify(result), 200


@orders_bp.route("/api/webhooks/razorpay", methods=["POST"])
def api_razorpay_webhook():
    """Authenticated webhook receiver for Razorpay payment/refund events."""
    webhook_secret = (current_app.config.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    if not webhook_secret:
        return (
            jsonify(
                {
                    "error": "RAZORPAY_WEBHOOK_SECRET is not configured on the server.",
                    "status": "rejected",
                }
            ),
            503,
        )

    raw_body = request.get_data()
    sig_header = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(raw_body, sig_header):
        return jsonify({"error": "Invalid Razorpay webhook signature."}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid webhook JSON payload."}), 400

    event_id = (
        request.headers.get("X-Razorpay-Event-Id")
        or payload.get("event_id")
        or ""
    ).strip()

    try:
        result = process_razorpay_webhook_event(event_id, payload)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"status": "ok", **result}), 200
