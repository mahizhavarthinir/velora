from flask import Blueprint, jsonify, render_template, request
from services.auth_service import get_current_user
from services.cart_service import (
    CartError,
    add_to_cart,
    clear_cart,
    get_cart_summary,
    remove_from_cart,
    update_cart_item,
)

cart_bp = Blueprint("cart", __name__)


@cart_bp.route("/cart")
def cart_page():
    return render_template("cart.html")


@cart_bp.route("/api/cart", methods=["GET"])
def api_get_cart():
    user = get_current_user()
    summary = get_cart_summary(user.id if user else None)
    return jsonify(summary), 200


@cart_bp.route("/api/cart", methods=["POST"])
def api_add_to_cart():
    data = request.get_json(silent=True) or {}
    try:
        product_id = int(data.get("product_id"))
        quantity = int(data.get("quantity", 1))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid product_id and quantity are required."}), 400

    variant = (data.get("variant") or "").strip() or None
    raw_vid = data.get("variant_id")
    variant_id = None
    if raw_vid not in (None, ""):
        try:
            variant_id = int(raw_vid)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid variant_id."}), 400

    user = get_current_user()
    try:
        summary = add_to_cart(
            user.id if user else None,
            product_id,
            quantity,
            variant=variant,
            variant_id=variant_id,
        )
    except CartError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "Added to shopping cart.", **summary}), 200


@cart_bp.route("/api/cart/bundle", methods=["POST"])
def api_add_bundle_to_cart():
    data = request.get_json(silent=True) or {}
    raw_items = data.get("items")
    product_ids = data.get("product_ids") or []
    entries = []
    if isinstance(raw_items, list) and raw_items:
        for entry in raw_items:
            if not isinstance(entry, dict) or entry.get("product_id") is None:
                return jsonify({"error": "Invalid bundle entry."}), 400
            entries.append(
                (
                    int(entry["product_id"]),
                    int(entry.get("quantity", 1) or 1),
                    int(entry["variant_id"]) if entry.get("variant_id") not in (None, "") else None,
                )
            )
    elif isinstance(product_ids, list) and product_ids:
        for pid in product_ids:
            entries.append((int(pid), 1, None))
    else:
        return jsonify({"error": "Provide product_ids or items for the bundle."}), 400

    user = get_current_user()
    summary = None
    try:
        for pid, qty, vid in entries:
            summary = add_to_cart(user.id if user else None, pid, qty, variant_id=vid)
    except (CartError, TypeError, ValueError) as err:
        msg = err.message if isinstance(err, CartError) else "Invalid product bundle."
        code = err.status_code if isinstance(err, CartError) else 400
        return jsonify({"error": msg}), code

    return jsonify({"message": "Bundle added to cart.", **summary}), 200


@cart_bp.route("/api/cart/<int:product_id>", methods=["PUT"])
def api_update_cart_item(product_id: int):
    data = request.get_json(silent=True) or {}
    try:
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"error": "Quantity must be a valid integer."}), 400

    user = get_current_user()
    try:
        summary = update_cart_item(user.id if user else None, product_id, quantity)
    except CartError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "Cart updated.", **summary}), 200


@cart_bp.route("/api/cart/<int:product_id>", methods=["DELETE"])
def api_remove_cart_item(product_id: int):
    user = get_current_user()
    summary = remove_from_cart(user.id if user else None, product_id)
    return jsonify({"message": "Item removed from cart.", **summary}), 200


@cart_bp.route("/api/cart", methods=["DELETE"])
def api_clear_cart():
    user = get_current_user()
    clear_cart(user.id if user else None)
    return jsonify({"message": "Cart cleared.", **get_cart_summary(user.id if user else None)}), 200
