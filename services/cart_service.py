from flask import current_app, session
from database import db
from models.cart import CartItem
from models.product import Product, ProductVariant


class CartError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _calculate_totals(items: list[dict]) -> dict:
    subtotal = round(sum(item["line_total"] for item in items), 2)
    threshold = float(current_app.config.get("FREE_SHIPPING_THRESHOLD", 999.00))
    std_fee = float(current_app.config.get("STANDARD_SHIPPING_FEE", 79.00))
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
        "currency": "INR",
    }


def _get_guest_cart_dict() -> dict[str, dict]:
    raw = session.get("guest_cart", {})
    if not isinstance(raw, dict):
        return {}
    normalized = {}
    for k, v in raw.items():
        if isinstance(v, int):
            normalized[str(k)] = {"qty": v, "variant": "Standard", "variant_id": None}
        elif isinstance(v, dict):
            normalized[str(k)] = {
                "qty": int(v.get("qty", 0)),
                "variant": v.get("variant") or "Standard",
                "variant_id": v.get("variant_id"),
            }
    return normalized


def _resolve_variant_for_product(
    product: Product, variant: str | None = None, variant_id: int | None = None
) -> tuple[ProductVariant | None, str]:
    """Validate and resolve a ProductVariant row when variant selection applies."""
    variants_list = ProductVariant.query.filter_by(product_id=product.id).all()
    if variant_id is not None:
        matched = next((v for v in variants_list if v.id == variant_id), None)
        if not matched:
            raise CartError("Selected product variant is invalid.", 400)
        return matched, matched.variant_name

    clean_name = (variant or "").strip()
    if len(variants_list) > 1:
        if clean_name:
            matched = next(
                (v for v in variants_list if v.variant_name.lower() == clean_name.lower()),
                None,
            )
            if matched:
                return matched, matched.variant_name
        raise CartError(
            "Please select a valid shade, colour, or size variant before adding to cart.",
            400,
        )

    return None, (clean_name or (variants_list[0].variant_name if variants_list else "Standard"))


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
    for pid_str, entry in guest_cart.items():
        try:
            pid = int(pid_str)
            qty_int = int(entry.get("qty", 0))
        except (ValueError, TypeError):
            continue
        if qty_int <= 0:
            continue
        product = db.session.get(Product, pid)
        if not product or product.stock <= 0:
            continue
        capped_qty = min(qty_int, product.stock)
        variant = entry.get("variant") or "Standard"
        vid = entry.get("variant_id")
        v_obj = db.session.get(ProductVariant, int(vid)) if vid else None
        if v_obj and v_obj.product_id == pid:
            if v_obj.stock <= 0:
                continue
            capped_qty = min(qty_int, v_obj.stock, product.stock)
            unit_price = round(max(0.0, product.effective_price + float(v_obj.price_delta or 0)), 2)
            eff_stock = min(v_obj.stock, product.stock)
            img = v_obj.image_url or product.image
            v_sku = v_obj.sku or ""
        else:
            vid = None
            unit_price = product.effective_price
            eff_stock = product.stock
            img = product.image
            v_sku = ""
        cleaned_cart[str(pid)] = {"qty": capped_qty, "variant": variant, "variant_id": vid}
        items.append(
            {
                "id": pid,
                "product_id": pid,
                "variant_id": vid,
                "variant_sku": v_sku,
                "name": product.name,
                "price": unit_price,
                "original_price": float(product.original_price)
                if product.original_price is not None
                else None,
                "image": img,
                "category": product.category,
                "stock": eff_stock,
                "selected_variant": variant,
                "quantity": capped_qty,
                "line_total": round(unit_price * capped_qty, 2),
            }
        )
    if cleaned_cart != session.get("guest_cart"):
        session["guest_cart"] = cleaned_cart
        session.modified = True
    return _calculate_totals(items)


def add_to_cart(
    user_id: int | None,
    product_id: int,
    quantity: int = 1,
    variant: str | None = None,
    variant_id: int | None = None,
) -> dict:
    """Validate product & variant stock and add quantity to persistent or guest cart."""
    if quantity <= 0:
        raise CartError("Quantity must be at least 1.", 400)

    product = db.session.get(Product, product_id)
    if not product:
        raise CartError("Product not found.", 404)

    variant_obj, resolved_label = _resolve_variant_for_product(
        product, variant=variant, variant_id=variant_id
    )
    max_stock = int(variant_obj.stock) if variant_obj else int(product.stock)
    if variant_obj and product.stock > 0:
        max_stock = min(int(variant_obj.stock), int(product.stock)) if product.stock > 0 else 0
    if max_stock <= 0:
        msg = (
            f"Variant '{resolved_label}' of '{product.name}' is currently out of stock."
            if variant_obj
            else f"'{product.name}' is currently out of stock."
        )
        raise CartError(msg, 400)

    if user_id:
        existing = CartItem.query.filter_by(
            user_id=user_id, product_id=product_id
        ).first()
        same_variant = (
            existing
            and (existing.variant_id == (variant_obj.id if variant_obj else None))
        )
        current_qty = existing.quantity if same_variant else 0
        new_qty = current_qty + quantity
        if new_qty > max_stock:
            raise CartError(
                f"Only {max_stock} unit(s) available for '{product.name}' ({resolved_label}).",
                400,
            )
        if existing:
            existing.quantity = new_qty
            existing.variant_id = variant_obj.id if variant_obj else None
            existing.selected_variant = resolved_label
        else:
            db.session.add(
                CartItem(
                    user_id=user_id,
                    product_id=product_id,
                    variant_id=variant_obj.id if variant_obj else None,
                    quantity=new_qty,
                    selected_variant=resolved_label,
                )
            )
        db.session.commit()
    else:
        guest_cart = _get_guest_cart_dict()
        current_entry = guest_cart.get(
            str(product_id), {"qty": 0, "variant": "Standard", "variant_id": None}
        )
        same_var = current_entry.get("variant_id") == (variant_obj.id if variant_obj else None)
        new_qty = (int(current_entry["qty"]) if same_var else 0) + quantity
        if new_qty > max_stock:
            raise CartError(
                f"Only {max_stock} unit(s) available for '{product.name}' ({resolved_label}).",
                400,
            )
        guest_cart[str(product_id)] = {
            "qty": new_qty,
            "variant": resolved_label,
            "variant_id": variant_obj.id if variant_obj else None,
        }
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
        max_avail = min(product.stock, existing.variant_obj.stock) if existing.variant_obj else product.stock
        if quantity > max_avail:
            raise CartError(f"Only {max_avail} unit(s) available in stock.", 400)
        existing.quantity = quantity
        db.session.commit()
    else:
        guest_cart = _get_guest_cart_dict()
        if str(product_id) not in guest_cart:
            raise CartError("Item not found in cart.", 404)
        vid = guest_cart[str(product_id)].get("variant_id")
        v_obj = db.session.get(ProductVariant, int(vid)) if vid else None
        max_avail = min(product.stock, v_obj.stock) if v_obj else product.stock
        if quantity > max_avail:
            raise CartError(f"Only {max_avail} unit(s) available in stock.", 400)
        guest_cart[str(product_id)]["qty"] = quantity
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
        guest_cart = _get_guest_cart_dict()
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

    for pid_str, entry in guest_cart.items():
        try:
            pid = int(pid_str)
            qty_int = int(entry.get("qty", 0))
        except (ValueError, TypeError):
            continue
        if qty_int <= 0:
            continue
        product = db.session.get(Product, pid)
        if not product or product.stock <= 0:
            continue
        variant = entry.get("variant") or "Standard"
        vid = entry.get("variant_id")
        existing = CartItem.query.filter_by(user_id=user_id, product_id=pid).first()
        if existing:
            existing.quantity = min(existing.quantity + qty_int, product.stock)
            if variant != "Standard":
                existing.selected_variant = variant
            if vid:
                existing.variant_id = vid
        else:
            db.session.add(
                CartItem(
                    user_id=user_id,
                    product_id=pid,
                    variant_id=vid,
                    quantity=min(qty_int, product.stock),
                    selected_variant=variant,
                )
            )
    db.session.commit()
    session.pop("guest_cart", None)
    session.modified = True
