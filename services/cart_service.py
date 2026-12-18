from flask import current_app, session
from database import db
from models.cart import CartItem
from models.product import Product


class CartError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _calculate_totals(items: list[dict]) -> dict:
    subtotal = round(sum(item["line_total"] for item in items), 2)
    threshold = float(current_app.config.get("FREE_SHIPPING_THRESHOLD", 150.00))
    std_fee = float(current_app.config.get("STANDARD_SHIPPING_FEE", 12.00))
    if subtotal == 0:
        shipping = 0.0
    elif subtotal >= threshold:
        shipping = 0.0
    else:
        shipping = std_fee
    total = round(subtotal + shipping, 2)
    total_count = sum(item["quantity"] for item in items)
    return {
        "items": items,
        "item_count": total_count,
        "subtotal": subtotal,
        "shipping": shipping,
        "free_shipping_threshold": threshold,
        "amount_to_free_shipping": round(max(0.0, threshold - subtotal), 2),
        "total": total,
    }


def _get_guest_cart_dict() -> dict[str, int]:
    raw = session.get("guest_cart", {})
    return raw if isinstance(raw, dict) else {}


def get_cart_summary(user_id: int | None) -> dict:
    """Return full cart items and calculated totals for a user or guest session."""
    if user_id:
        rows = (
            CartItem.query.filter_by(user_id=user_id)
            .order_by(CartItem.created_at.asc())
            .all()
        )
        valid_items = []
        changed = False
        for row in rows:
            if not row.product or row.product.stock <= 0:
                db.session.delete(row)
                changed = True
                continue
            if row.quantity > row.product.stock:
                row.quantity = row.product.stock
                changed = True
            valid_items.append(row.to_dict())
        if changed:
            db.session.commit()
        return _calculate_totals(valid_items)

    guest_cart = _get_guest_cart_dict()
    items = []
    cleaned_cart = {}
    for pid_str, qty in guest_cart.items():
        try:
            pid = int(pid_str)
            qty_int = int(qty)
        except (ValueError, TypeError):
            continue
        if qty_int <= 0:
            continue
        product = db.session.get(Product, pid)
        if not product or product.stock <= 0:
            continue
        capped_qty = min(qty_int, product.stock)
        cleaned_cart[str(pid)] = capped_qty
        unit_price = float(product.price)
        items.append(
            {
                "id": pid,
                "product_id": pid,
                "name": product.name,
                "price": unit_price,
                "original_price": float(product.original_price)
                if product.original_price is not None
                else None,
                "image": product.image,
                "category": product.category,
                "stock": product.stock,
                "quantity": capped_qty,
                "line_total": round(unit_price * capped_qty, 2),
            }
        )
    if cleaned_cart != guest_cart:
        session["guest_cart"] = cleaned_cart
        session.modified = True
    return _calculate_totals(items)


def add_to_cart(user_id: int | None, product_id: int, quantity: int = 1) -> dict:
    """Validate stock and add quantity of product_id to cart."""
    if quantity <= 0:
        raise CartError("Quantity must be at least 1.", 400)

    product = db.session.get(Product, product_id)
    if not product:
        raise CartError("Product not found.", 404)
    if product.stock <= 0:
        raise CartError(f"'{product.name}' is currently out of stock.", 400)

    if user_id:
        existing = CartItem.query.filter_by(
            user_id=user_id, product_id=product_id
        ).first()
        current_qty = existing.quantity if existing else 0
        new_qty = current_qty + quantity
        if new_qty > product.stock:
            raise CartError(
                f"Only {product.stock} unit(s) of '{product.name}' available in stock.",
                400,
            )
        if existing:
            existing.quantity = new_qty
        else:
            db.session.add(
                CartItem(user_id=user_id, product_id=product_id, quantity=new_qty)
            )
        db.session.commit()
    else:
        guest_cart = dict(_get_guest_cart_dict())
        current_qty = int(guest_cart.get(str(product_id), 0))
        new_qty = current_qty + quantity
        if new_qty > product.stock:
            raise CartError(
                f"Only {product.stock} unit(s) of '{product.name}' available in stock.",
                400,
            )
        guest_cart[str(product_id)] = new_qty
        session["guest_cart"] = guest_cart
        session.modified = True

    return get_cart_summary(user_id)


def update_cart_item(user_id: int | None, product_id: int, quantity: int) -> dict:
    """Set exact quantity for a product in cart (removes if quantity == 0)."""
    if quantity < 0:
        raise CartError("Quantity cannot be negative.", 400)
    if quantity == 0:
        return remove_from_cart(user_id, product_id)

    product = db.session.get(Product, product_id)
    if not product:
        raise CartError("Product not found.", 404)
    if product.stock <= 0:
        raise CartError(f"'{product.name}' is currently out of stock.", 400)
    if quantity > product.stock:
        raise CartError(
            f"Only {product.stock} unit(s) of '{product.name}' available in stock.",
            400,
        )

    if user_id:
        existing = CartItem.query.filter_by(
            user_id=user_id, product_id=product_id
        ).first()
        if not existing:
            raise CartError("Item not found in cart.", 404)
        existing.quantity = quantity
        db.session.commit()
    else:
        guest_cart = dict(_get_guest_cart_dict())
        if str(product_id) not in guest_cart:
            raise CartError("Item not found in cart.", 404)
        guest_cart[str(product_id)] = quantity
        session["guest_cart"] = guest_cart
        session.modified = True

    return get_cart_summary(user_id)


def remove_from_cart(user_id: int | None, product_id: int) -> dict:
    """Remove a product from the user's or guest's cart."""
    if user_id:
        existing = CartItem.query.filter_by(
            user_id=user_id, product_id=product_id
        ).first()
        if existing:
            db.session.delete(existing)
            db.session.commit()
    else:
        guest_cart = dict(_get_guest_cart_dict())
        if str(product_id) in guest_cart:
            guest_cart.pop(str(product_id))
            session["guest_cart"] = guest_cart
            session.modified = True

    return get_cart_summary(user_id)


def clear_cart(user_id: int | None) -> None:
    """Clear all items from the user's or guest's cart."""
    if user_id:
        CartItem.query.filter_by(user_id=user_id).delete()
        db.session.commit()
    else:
        session.pop("guest_cart", None)
        session.modified = True


def merge_guest_cart_to_user(user_id: int) -> None:
    """Merge guest session cart items into persistent MySQL cart on login/register."""
    guest_cart = _get_guest_cart_dict()
    if not guest_cart:
        return

    for pid_str, qty in guest_cart.items():
        try:
            pid = int(pid_str)
            qty_int = int(qty)
        except (ValueError, TypeError):
            continue
        if qty_int <= 0:
            continue
        product = db.session.get(Product, pid)
        if not product or product.stock <= 0:
            continue
        existing = CartItem.query.filter_by(user_id=user_id, product_id=pid).first()
        if existing:
            existing.quantity = min(existing.quantity + qty_int, product.stock)
        else:
            db.session.add(
                CartItem(
                    user_id=user_id,
                    product_id=pid,
                    quantity=min(qty_int, product.stock),
                )
            )
    db.session.commit()
    session.pop("guest_cart", None)
    session.modified = True
