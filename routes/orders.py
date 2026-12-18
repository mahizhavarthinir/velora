from datetime import datetime, timedelta, timezone
from flask import Blueprint, Response, abort, jsonify, render_template, request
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
