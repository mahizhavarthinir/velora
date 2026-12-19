from datetime import datetime, timedelta, timezone
from flask import Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request, url_for
from database import db
from models.extras import Address, Notification, ReturnRequest
from models.order import Order
from services.auth_service import admin_required, get_current_user, login_required
from services.invoice_service import generate_order_invoice_pdf
from services.order_service import (
    OrderError,
    cancel_customer_order,
    create_order_from_cart,
    update_order_status,
)
from services.razorpay_service import (
    create_razorpay_order_for_cart,
    get_razorpay_config,
    process_razorpay_webhook_event,
    record_razorpay_failure_or_cancel,
    verify_and_capture_razorpay_payment,
    verify_webhook_signature,
)
from services.security_service import record_audit_log

orders_bp = Blueprint("orders", __name__)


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

    if order.user_id != user.id and user.role != "admin":
        return jsonify({"error": "You are not authorized to view this order."}), 403

    return jsonify({"order": order.to_dict()}), 200


@orders_bp.route("/api/orders/<int:order_id>/status", methods=["PUT"])
@admin_required
def api_update_order_status(order_id: int):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    if not new_status:
        return jsonify({"error": "Order status is required."}), 400

    try:
        order = update_order_status(order_id, new_status)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="order_status_updated",
        target_type="order",
        target_id=order.id,
        details=f"order_number={order.order_number} status={order.status}",
        actor_user=get_current_user(),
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
    data = request.get_json(silent=True) or {}
    reason = data.get("reason", "")
    try:
        order = cancel_customer_order(order_id, user.id, reason)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify(
        {
            "message": "Order cancelled and stock restored.",
            "order": order.to_dict(),
        }
    ), 200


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


@orders_bp.route("/api/returns", methods=["GET", "POST"])
@login_required
def api_customer_returns():
    user = get_current_user()
    if request.method == "GET":
        rows = (
            ReturnRequest.query.filter_by(user_id=user.id)
            .order_by(ReturnRequest.created_at.desc())
            .all()
        )
        return jsonify({"returns": [r.to_dict() for r in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        order_id = int(data.get("order_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid order_id is required."}), 400

    req_type = (data.get("request_type") or "Return").strip()
    if req_type not in ("Return", "Refund"):
        req_type = "Return"
    reason = (data.get("reason") or "").strip()
    if len(reason) < 8:
        return jsonify({"error": "Please provide a brief reason (at least 8 characters)."}), 400

    order = db.session.get(Order, order_id)
    if not order or order.user_id != user.id:
        return jsonify({"error": "Order not found."}), 404
    if order.status != "Delivered":
        return jsonify({"error": "Return or refund requests are available once an order is Delivered."}), 400

    existing = ReturnRequest.query.filter_by(order_id=order.id, user_id=user.id).first()
    if existing:
        return jsonify({"error": "A return/refund request has already been submitted for this order."}), 409

    rr = ReturnRequest(
        order_id=order.id,
        user_id=user.id,
        request_type=req_type,
        reason=reason,
        status="Requested",
    )
    db.session.add(rr)
    db.session.add(
        Notification(
            user_id=user.id,
            title=f"{req_type} Request Submitted",
            message=f"We received your {req_type.lower()} request for {order.order_number}.",
            link="/orders",
        )
    )
    db.session.commit()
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
