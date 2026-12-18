from flask import Blueprint, jsonify, render_template, request
from database import db
from models.order import Order
from services.auth_service import admin_required, get_current_user, login_required
from services.order_service import OrderError, create_order_from_cart, update_order_status

orders_bp = Blueprint("orders", __name__)


@orders_bp.route("/checkout")
@login_required
def checkout_page():
    return render_template("checkout.html")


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
