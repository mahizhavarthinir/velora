import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import current_app
from database import db
from models.cart import CartItem
from models.extras import Coupon, GiftCard, Notification
from models.order import Order, OrderItem, ORDER_STATUSES
from models.product import Product
from models.user import User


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


def _notify(user_id: int, title: str, message: str, link: str = "/orders") -> None:
    db.session.add(
        Notification(user_id=user_id, title=title, message=message, link=link)
    )


def create_order_from_cart(user_id: int, shipping_data: dict) -> Order:
    """Validate shipping details, stock, coupon, gift card, loyalty points; create Order atomically."""
    customer_name = (shipping_data.get("customer_name") or "").strip()
    customer_email = (shipping_data.get("customer_email") or "").strip().lower()
    customer_phone = (shipping_data.get("customer_phone") or "").strip()
    shipping_address = (shipping_data.get("shipping_address") or "").strip()
    city = (shipping_data.get("city") or "").strip()
    postal_code = (shipping_data.get("postal_code") or "").strip()
    delivery_date = (shipping_data.get("delivery_date") or "").strip() or (
        datetime.now(timezone.utc) + timedelta(days=3)
    ).strftime("%a, %b %d")
    delivery_slot = (shipping_data.get("delivery_slot") or "").strip() or "Afternoon (12 PM - 4 PM)"
    payment_method = (shipping_data.get("payment_method") or "").strip() or "Demo Card"
    coupon_code = (shipping_data.get("coupon_code") or "").strip().upper() or None
    gift_card_code = (shipping_data.get("gift_card_code") or "").strip().upper() or None
    use_loyalty_points = bool(shipping_data.get("use_loyalty_points", False))

    if not all(
        [customer_name, customer_email, customer_phone, shipping_address, city, postal_code]
    ):
        raise OrderError("Please complete all required delivery fields.", 400)

    if "@" not in customer_email or "." not in customer_email:
        raise OrderError("Please provide a valid email address.", 400)

    user = db.session.get(User, user_id)
    if not user:
        raise OrderError("Customer account not found.", 404)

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
        unit_price = Decimal(f"{product.effective_price:.2f}")
        subtotal += unit_price * cart_row.quantity
        line_specs.append((product, cart_row.quantity, unit_price, cart_row.selected_variant))

    threshold = Decimal(str(current_app.config.get("FREE_SHIPPING_THRESHOLD", 150.00)))
    std_fee = Decimal(str(current_app.config.get("STANDARD_SHIPPING_FEE", 12.00)))
    shipping_cost = Decimal("0.00") if subtotal >= threshold else std_fee

    # Validate & apply optional Coupon
    discount_amount = Decimal("0.00")
    applied_coupon = None
    if coupon_code:
        coupon = Coupon.query.filter_by(code=coupon_code).first()
        if not coupon:
            raise OrderError(f"Coupon code '{coupon_code}' is invalid.", 400)
        ok, msg = coupon.is_currently_valid(float(subtotal))
        if not ok:
            raise OrderError(msg, 400)
        discount_amount = Decimal(f"{coupon.compute_discount(float(subtotal)):.2f}")
        applied_coupon = coupon

    remaining_after_coupon = max(Decimal("0.00"), subtotal + shipping_cost - discount_amount)

    # Apply optional Loyalty Points (100 pts = $5.00 off, increments of 100 pts)
    loyalty_points_used = 0
    loyalty_discount = Decimal("0.00")
    if use_loyalty_points and (user.loyalty_points or 0) >= 100 and remaining_after_coupon > 0:
        redeemable_blocks = min(
            user.loyalty_points // 100,
            int(remaining_after_coupon // Decimal("5.00")),
        )
        if redeemable_blocks > 0:
            loyalty_points_used = redeemable_blocks * 100
            loyalty_discount = Decimal(redeemable_blocks) * Decimal("5.00")
            remaining_after_coupon -= loyalty_discount

    # Validate & apply optional Gift Card
    gift_card_amount = Decimal("0.00")
    applied_gift_card = None
    if gift_card_code and remaining_after_coupon > 0:
        gc = GiftCard.query.filter_by(code=gift_card_code, is_active=True).first()
        if not gc or float(gc.balance) <= 0:
            raise OrderError(f"Gift card '{gift_card_code}' is invalid or has zero balance.", 400)
        gc_bal = Decimal(f"{float(gc.balance):.2f}")
        gift_card_amount = min(gc_bal, remaining_after_coupon)
        remaining_after_coupon -= gift_card_amount
        applied_gift_card = gc

    total_amount = max(Decimal("0.00"), remaining_after_coupon)
    points_earned = max(1, int(float(total_amount)))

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
        discount_amount=discount_amount,
        coupon_code=applied_coupon.code if applied_coupon else None,
        gift_card_code=applied_gift_card.code if applied_gift_card else None,
        gift_card_amount=gift_card_amount,
        loyalty_points_used=loyalty_points_used,
        loyalty_discount=loyalty_discount,
        loyalty_points_earned=points_earned,
        total_amount=total_amount,
        shipping_address=full_address,
        city=city,
        postal_code=postal_code,
        delivery_date=delivery_date,
        delivery_slot=delivery_slot,
        estimated_delivery=delivery_date,
        payment_method=payment_method,
        payment_status="Demo Paid",
        status="Pending",
    )
    db.session.add(order)
    db.session.flush()

    for product, qty, unit_price, variant in line_specs:
        product.stock -= qty
        order_item = OrderItem(
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            product_image=product.image,
            selected_variant=variant or "Standard",
            quantity=qty,
            price=unit_price,
        )
        db.session.add(order_item)

    if applied_coupon:
        applied_coupon.usage_count = (applied_coupon.usage_count or 0) + 1
    if applied_gift_card:
        applied_gift_card.balance = Decimal(f"{float(applied_gift_card.balance):.2f}") - gift_card_amount
        if applied_gift_card.balance <= 0:
            applied_gift_card.balance = Decimal("0.00")

    user.loyalty_points = max(0, (user.loyalty_points or 0) - loyalty_points_used) + points_earned
    _notify(
        user_id,
        f"Order {order.order_number} Confirmed!",
        f"Your order (${float(total_amount):.2f}) is placed. You earned +{points_earned} loyalty points.",
        f"/orders",
    )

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

    if new_status == "Cancelled" and previous_status != "Cancelled":
        for item in order.items:
            if item.product_id:
                product = db.session.get(Product, item.product_id)
                if product:
                    product.stock += item.quantity
        # Refund used loyalty points & remove unearned points if cancelled
        user = db.session.get(User, order.user_id)
        if user:
            user.loyalty_points = max(
                0,
                (user.loyalty_points or 0)
                - (order.loyalty_points_earned or 0)
                + (order.loyalty_points_used or 0),
            )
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
    _notify(
        order.user_id,
        f"Order {order.order_number} Updated",
        f"Your order status is now {new_status}.",
        "/orders",
    )
    db.session.commit()
    return order


def cancel_customer_order(order_id: int, user_id: int, reason: str = "") -> Order:
    """Allow customer to cancel their own Pending or Confirmed order."""
    order = db.session.get(Order, order_id)
    if not order:
        raise OrderError("Order not found.", 404)
    if order.user_id != user_id:
        raise OrderError("You are not authorized to cancel this order.", 403)
    if order.status not in ("Pending", "Confirmed"):
        raise OrderError(
            f"Orders in '{order.status}' status can no longer be cancelled directly. Please submit a return request after delivery.",
            400,
        )
    order.cancellation_reason = (reason or "Cancelled by customer").strip()[:255]
    return update_order_status(order_id, "Cancelled")
