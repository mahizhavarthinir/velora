import uuid
from datetime import datetime, timezone
from decimal import Decimal
from flask import current_app
from database import db
from models.cart import CartItem
from models.order import Order, OrderItem, ORDER_STATUSES
from models.product import Product


class OrderError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def generate_order_number() -> str:
    """Generate a unique human-friendly VELORA order reference."""
    year = datetime.now(timezone.utc).year
    suffix = uuid.uuid4().hex[:6].upper()
    return f"VLR-{year}-{suffix}"


def create_order_from_cart(user_id: int, shipping_data: dict) -> Order:
    """Validate shipping details & stock, create Order & OrderItems, deduct stock, clear cart."""
    customer_name = (shipping_data.get("customer_name") or "").strip()
    customer_email = (shipping_data.get("customer_email") or "").strip().lower()
    customer_phone = (shipping_data.get("customer_phone") or "").strip()
    shipping_address = (shipping_data.get("shipping_address") or "").strip()
    city = (shipping_data.get("city") or "").strip()
    postal_code = (shipping_data.get("postal_code") or "").strip()

    if not all(
        [customer_name, customer_email, customer_phone, shipping_address, city, postal_code]
    ):
        raise OrderError("Please complete all required delivery fields.", 400)

    if "@" not in customer_email or "." not in customer_email:
        raise OrderError("Please provide a valid email address.", 400)

    cart_rows = CartItem.query.filter_by(user_id=user_id).all()
    if not cart_rows:
        raise OrderError("Your shopping cart is empty.", 400)

    subtotal = Decimal("0.00")
    line_specs = []

    for cart_row in cart_rows:
        product = db.session.get(Product, cart_row.product_id)
        if not product:
            raise OrderError("One of the products in your cart is no longer available.", 400)
        if cart_row.quantity <= 0:
            raise OrderError(f"Invalid quantity for '{product.name}'.", 400)
        if product.stock < cart_row.quantity:
            raise OrderError(
                f"Insufficient stock for '{product.name}'. Only {product.stock} left.",
                400,
            )
        unit_price = Decimal(str(product.price))
        subtotal += unit_price * cart_row.quantity
        line_specs.append((product, cart_row.quantity, unit_price))

    threshold = Decimal(str(current_app.config.get("FREE_SHIPPING_THRESHOLD", 150.00)))
    std_fee = Decimal(str(current_app.config.get("STANDARD_SHIPPING_FEE", 12.00)))
    shipping_cost = Decimal("0.00") if subtotal >= threshold else std_fee
    total_amount = subtotal + shipping_cost

    order_number = generate_order_number()
    while Order.query.filter_by(order_number=order_number).first() is not None:
        order_number = generate_order_number()

    full_address = f"{shipping_address}, {city} - {postal_code}"
    order = Order(
        order_number=order_number,
        user_id=user_id,
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
        subtotal_amount=subtotal,
        shipping_cost=shipping_cost,
        total_amount=total_amount,
        shipping_address=full_address,
        city=city,
        postal_code=postal_code,
        status="Pending",
    )
    db.session.add(order)
    db.session.flush()

    for product, qty, unit_price in line_specs:
        product.stock -= qty
        order_item = OrderItem(
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            product_image=product.image,
            quantity=qty,
            price=unit_price,
        )
        db.session.add(order_item)

    CartItem.query.filter_by(user_id=user_id).delete()
    db.session.commit()
    return order


def update_order_status(order_id: int, new_status: str) -> Order:
    """Validate and update an order's status, restoring stock if cancelled."""
    if new_status not in ORDER_STATUSES:
        raise OrderError(
            f"Invalid status '{new_status}'. Allowed: {', '.join(ORDER_STATUSES)}.",
            400,
        )

    order = db.session.get(Order, order_id)
    if not order:
        raise OrderError("Order not found.", 404)

    previous_status = order.status
    if previous_status == new_status:
        return order

    # Restore stock when transitioning into Cancelled for the first time
    if new_status == "Cancelled" and previous_status != "Cancelled":
        for item in order.items:
            if item.product_id:
                product = db.session.get(Product, item.product_id)
                if product:
                    product.stock += item.quantity
    # Re-deduct stock if an admin moves an order out of Cancelled
    elif previous_status == "Cancelled" and new_status != "Cancelled":
        for item in order.items:
            if item.product_id:
                product = db.session.get(Product, item.product_id)
                if product:
                    if product.stock < item.quantity:
                        raise OrderError(
                            f"Cannot reactivate order: insufficient stock for '{product.name}'.",
                            400,
                        )
                    product.stock -= item.quantity

    order.status = new_status
    db.session.commit()
    return order
