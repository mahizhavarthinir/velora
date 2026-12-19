import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import current_app
from database import db
from models.cart import CartItem
from models.extras import Coupon, GiftCard, Notification
from models.operations import InventoryReservation, StockMovement
from models.order import Order, OrderItem, ORDER_STATUSES, PaymentTransaction
from models.product import Product, ProductVariant
from models.user import User
from services.otp_service import notify_order_sms_event
from services.quick_commerce_service import (
    _INVENTORY_LOCK,
    QuickCommerceError,
    allocate_center_stock_for_order,
    check_cart_serviceability,
    finalize_center_stock_on_delivery,
    record_order_status_history,
    release_center_stock_for_order,
    reserve_center_stock_for_lines,
)
from services.tax_service import (
    calculate_order_taxes,
    get_store_tax_settings,
    resolve_customer_state,
)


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


def _supports_for_update() -> bool:
    return db.engine.dialect.name != "sqlite"


def release_expired_reservations(now_dt: datetime | None = None) -> int:
    """Release awaiting-payment inventory reservations whose TTL has elapsed."""
    now = now_dt or datetime.now(timezone.utc)
    if now.tzinfo is not None:
        now_cmp = now.replace(tzinfo=None)
    else:
        now_cmp = now

    with _INVENTORY_LOCK:
        stale_orders = Order.query.filter(
            Order.inventory_reservation_status == "reserved",
            Order.reservation_expires_at.isnot(None),
        ).all()
        released_count = 0
        for order in stale_orders:
            exp = order.reservation_expires_at
            exp_cmp = exp.replace(tzinfo=None) if (exp and exp.tzinfo is not None) else exp
            if not exp_cmp or exp_cmp > now_cmp:
                continue
            _release_reserved_rows_for_order(order, mark_expired=True)
            released_count += 1
        if released_count > 0:
            db.session.commit()
        return released_count


def _release_reserved_rows_for_order(order: Order, *, mark_expired: bool = False) -> None:
    if order.inventory_reservation_status != "reserved":
        return
    if order.is_quick_commerce and order.fulfillment_center_id:
        release_center_stock_for_order(order, from_reservation=True, actor_user_id=order.user_id)
    res_rows = InventoryReservation.query.filter_by(order_id=order.id, status="reserved").all()
    new_res_status = "expired" if mark_expired else "released"
    mv_type = "reservation_expired" if mark_expired else "reservation_released"

    for row in res_rows:
        if not row.fulfillment_center_id:
            prod = db.session.get(Product, row.product_id)
            if prod:
                prod.reserved_stock = max(0, int(prod.reserved_stock or 0) - int(row.quantity))
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=prod.id,
                        change_amount=int(row.quantity),
                        balance_after=prod.available_stock,
                        movement_type=mv_type,
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=f"{mv_type} for order {order.order_number}",
                        created_by_user_id=order.user_id,
                    )
                )
        row.status = new_res_status

    order.inventory_reservation_status = new_res_status
    if mark_expired and order.payment_status == "Awaiting Payment":
        prev = order.status
        order.payment_status = "Expired"
        order.status = "Cancelled"
        order.cancellation_reason = "Checkout reservation expired before payment"
        record_order_status_history(
            order,
            prev,
            "Cancelled",
            note="Inventory reservation expired",
            changed_by_user_id=order.user_id,
        )


def reserve_inventory_for_order(
    order: Order, line_specs: list[tuple], ttl_minutes: int | None = None
) -> None:
    """Lock and reserve global or centre inventory for awaiting-payment orders."""
    tax_cfg = get_store_tax_settings()
    ttl = max(1, int(ttl_minutes if ttl_minutes is not None else (tax_cfg.reservation_ttl_minutes or 15)))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl)

    release_expired_reservations()
    with _INVENTORY_LOCK:
        if order.is_quick_commerce and order.fulfillment_center_id:
            try:
                reserve_center_stock_for_lines(
                    center_id=order.fulfillment_center_id,
                    line_specs=line_specs,
                    reference_id=order.order_number,
                    actor_user_id=order.user_id,
                )
            except QuickCommerceError as err:
                raise OrderError(err.message, err.status_code)
            for entry in line_specs:
                prod, qty = entry[0], int(entry[1])
                vid = entry[4] if len(entry) > 4 else None
                db.session.add(
                    InventoryReservation(
                        order_id=order.id,
                        product_id=prod.id,
                        variant_id=vid,
                        fulfillment_center_id=order.fulfillment_center_id,
                        quantity=qty,
                        status="reserved",
                        expires_at=expires_at,
                    )
                )
        else:
            sorted_lines = sorted(line_specs, key=lambda x: x[0].id)
            locked = []
            for entry in sorted_lines:
                prod_ref, qty = entry[0], int(entry[1])
                vid = entry[4] if len(entry) > 4 else None
                q = Product.query.filter_by(id=prod_ref.id)
                if _supports_for_update():
                    q = q.with_for_update()
                prod = q.first()
                if not prod or prod.available_stock < qty:
                    avail = prod.available_stock if prod else 0
                    raise OrderError(
                        f"Insufficient available stock for '{prod_ref.name}' (Available: {avail}).",
                        400,
                    )
                if vid:
                    v_q = ProductVariant.query.filter_by(id=vid)
                    if _supports_for_update():
                        v_q = v_q.with_for_update()
                    v_obj = v_q.first()
                    if not v_obj or v_obj.stock < qty:
                        raise OrderError(
                            f"Insufficient variant stock for '{prod_ref.name}'.",
                            400,
                        )
                locked.append((prod, qty, vid))

            for prod, qty, vid in locked:
                prod.reserved_stock = int(prod.reserved_stock or 0) + qty
                db.session.flush()
                db.session.add(
                    InventoryReservation(
                        order_id=order.id,
                        product_id=prod.id,
                        variant_id=vid,
                        fulfillment_center_id=None,
                        quantity=qty,
                        status="reserved",
                        expires_at=expires_at,
                    )
                )
                db.session.add(
                    StockMovement(
                        product_id=prod.id,
                        change_amount=-qty,
                        balance_after=prod.available_stock,
                        movement_type="reservation",
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=f"Reserved qty {qty} for Razorpay order {order.order_number}",
                        created_by_user_id=order.user_id,
                    )
                )

        order.inventory_reservation_status = "reserved"
        order.reservation_expires_at = expires_at


def prepare_checkout_snapshot(user_id: int, shipping_data: dict) -> dict:
    """Validate delivery details, cart stock, GST breakdown, coupon, loyalty points & gift card in INR."""
    release_expired_reservations()

    customer_name = (shipping_data.get("customer_name") or "").strip()
    customer_email = (shipping_data.get("customer_email") or "").strip().lower()
    customer_phone = (shipping_data.get("customer_phone") or "").strip()
    shipping_address = (shipping_data.get("shipping_address") or "").strip()
    city = (shipping_data.get("city") or "").strip()
    postal_code = (shipping_data.get("postal_code") or "").strip()
    shipping_state = resolve_customer_state(
        shipping_data.get("shipping_state") or shipping_data.get("state"),
        postal_code,
    )
    delivery_date = (shipping_data.get("delivery_date") or "").strip() or (
        datetime.now(timezone.utc) + timedelta(days=3)
    ).strftime("%a, %b %d")
    delivery_slot = (shipping_data.get("delivery_slot") or "").strip() or "Afternoon (12 PM - 4 PM)"
    payment_method = (shipping_data.get("payment_method") or "").strip() or "Demo Card"
    coupon_code = (shipping_data.get("coupon_code") or "").strip().upper() or None
    gift_card_code = (shipping_data.get("gift_card_code") or "").strip().upper() or None
    use_loyalty_points = bool(shipping_data.get("use_loyalty_points", False))
    delivery_mode = (shipping_data.get("delivery_mode") or "standard").strip().lower()
    if delivery_mode not in ("standard", "quick"):
        delivery_mode = "standard"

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
        if delivery_mode != "quick" and product.available_stock < cart_row.quantity:
            raise OrderError(
                f"Insufficient stock for '{product.name}'. Only {product.available_stock} left.",
                400,
            )
        unit_price = Decimal(f"{product.effective_price:.2f}")
        v_obj = db.session.get(ProductVariant, cart_row.variant_id) if cart_row.variant_id else None
        if v_obj and v_obj.product_id == product.id:
            if delivery_mode != "quick" and v_obj.stock < cart_row.quantity:
                raise OrderError(
                    f"Insufficient variant stock for '{product.name}' ({v_obj.variant_name}). Only {v_obj.stock} left.",
                    400,
                )
            unit_price = max(
                Decimal("0.00"),
                unit_price + Decimal(f"{float(v_obj.price_delta or 0):.2f}"),
            )
        subtotal += unit_price * cart_row.quantity
        line_specs.append(
            (
                product,
                cart_row.quantity,
                unit_price,
                cart_row.selected_variant,
                v_obj.id if v_obj else None,
                v_obj.sku if v_obj else None,
            )
        )

    threshold = Decimal(str(current_app.config.get("FREE_SHIPPING_THRESHOLD", 999.00)))
    std_fee = Decimal(str(current_app.config.get("STANDARD_SHIPPING_FEE", 79.00)))
    shipping_cost = Decimal("0.00") if subtotal >= threshold else std_fee
    fulfillment_center_id = None
    delivery_zone_id = None
    is_quick_commerce = False
    estimated_delivery = delivery_date
    tax_cfg = get_store_tax_settings()
    seller_state = tax_cfg.seller_state or "Karnataka"

    if delivery_mode == "quick":
        pin_to_check = postal_code or (user.delivery_pincode or "")
        qc = check_cart_serviceability(pin_to_check, line_specs, require_quick=True)
        if not qc["serviceable"]:
            raise OrderError(qc["reason"], 400)
        if not qc["min_order_met"]:
            raise OrderError(qc["reason"], 400)
        zone_info = qc["zone"]
        center_info = qc["fulfillment_center"]
        fulfillment_center_id = center_info["id"]
        delivery_zone_id = zone_info["id"]
        shipping_cost = Decimal(f"{float(qc['delivery_fee']):.2f}")
        is_quick_commerce = True
        estimated_delivery = qc["eta_label"]
        delivery_slot = delivery_slot or qc["eta_label"]
        if center_info.get("state"):
            seller_state = center_info["state"]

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

    tax_info = calculate_order_taxes(
        line_specs=line_specs,
        subtotal=subtotal,
        discount_amount=discount_amount,
        shipping_cost=shipping_cost,
        seller_state=seller_state,
        customer_state=shipping_state,
        settings=tax_cfg,
    )

    remaining = max(
        Decimal("0.00"),
        subtotal + shipping_cost + tax_info["exclusive_tax_added"] - discount_amount,
    )

    loyalty_points_used = 0
    loyalty_discount = Decimal("0.00")
    if use_loyalty_points and (user.loyalty_points or 0) >= 100 and remaining > 0:
        blocks = min(user.loyalty_points // 100, int(remaining // Decimal("100.00")))
        if blocks > 0:
            loyalty_points_used = blocks * 100
            loyalty_discount = Decimal(blocks) * Decimal("100.00")
            remaining -= loyalty_discount

    gift_card_amount = Decimal("0.00")
    applied_gift_card = None
    if gift_card_code and remaining > 0:
        gc = GiftCard.query.filter_by(code=gift_card_code, is_active=True).first()
        if not gc or float(gc.balance) <= 0:
            raise OrderError(f"Gift card '{gift_card_code}' is invalid or has zero balance.", 400)
        gc_bal = Decimal(f"{float(gc.balance):.2f}")
        gift_card_amount = min(gc_bal, remaining)
        remaining -= gift_card_amount
        applied_gift_card = gc

    total_amount = max(Decimal("0.00"), remaining)
    points_earned = max(1, int(float(total_amount) // 100))

    return {
        "user": user,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "shipping_address": f"{shipping_address}, {city} - {postal_code}",
        "city": city,
        "shipping_state": shipping_state,
        "seller_state": seller_state,
        "postal_code": postal_code,
        "tax_info": tax_info,
        "delivery_date": delivery_date,
        "delivery_slot": delivery_slot,
        "estimated_delivery": estimated_delivery,
        "payment_method": payment_method,
        "fulfillment_center_id": fulfillment_center_id,
        "delivery_zone_id": delivery_zone_id,
        "is_quick_commerce": is_quick_commerce,
        "line_specs": line_specs,
        "subtotal": subtotal,
        "shipping_cost": shipping_cost,
        "discount_amount": discount_amount,
        "applied_coupon": applied_coupon,
        "loyalty_points_used": loyalty_points_used,
        "loyalty_discount": loyalty_discount,
        "applied_gift_card": applied_gift_card,
        "gift_card_amount": gift_card_amount,
        "total_amount": total_amount,
        "amount_paise": int((total_amount * Decimal("100")).to_integral_value()),
        "points_earned": points_earned,
    }


def _deduct_inventory_and_rewards(order: Order) -> None:
    """Deduct stock (global or centre-allocated), coupon usage, gift card balance & loyalty points atomically once."""
    if order.inventory_reservation_status in ("allocated", "finalized"):
        return
    if order.inventory_reservation_status == "expired":
        raise OrderError(
            "Checkout reservation expired before payment confirmation. Please retry checkout.",
            409,
        )

    from_reserved = order.inventory_reservation_status == "reserved"
    with _INVENTORY_LOCK:
        if order.is_quick_commerce and order.fulfillment_center_id:
            try:
                allocate_center_stock_for_order(
                    order,
                    from_reservation=from_reserved,
                    actor_user_id=order.user_id,
                )
            except QuickCommerceError as err:
                raise OrderError(err.message, err.status_code)
            for res in InventoryReservation.query.filter_by(order_id=order.id, status="reserved").all():
                res.status = "allocated"
        else:
            res_map = {
                (r.product_id, r.variant_id): r
                for r in InventoryReservation.query.filter_by(order_id=order.id, status="reserved").all()
            }
            sorted_items = sorted([i for i in order.items if i.product_id], key=lambda x: x.product_id)
            for item in sorted_items:
                q = Product.query.filter_by(id=item.product_id)
                if _supports_for_update():
                    q = q.with_for_update()
                product = q.first()
                res_row = res_map.get((item.product_id, item.variant_id)) or res_map.get((item.product_id, None))
                if res_row and from_reserved:
                    if not product or product.stock < item.quantity:
                        avail = product.stock if product else 0
                        raise OrderError(
                            f"Insufficient stock for '{item.product_name}' (Available: {avail}).",
                            400,
                        )
                    product.reserved_stock = max(0, int(product.reserved_stock or 0) - item.quantity)
                    product.stock -= item.quantity
                    res_row.status = "allocated"
                else:
                    if not product or product.available_stock < item.quantity:
                        avail = product.available_stock if product else 0
                        raise OrderError(
                            f"Insufficient stock for '{item.product_name}' (Available: {avail}).",
                            400,
                        )
                    product.stock -= item.quantity
                    db.session.add(
                        InventoryReservation(
                            order_id=order.id,
                            product_id=product.id,
                            variant_id=item.variant_id,
                            fulfillment_center_id=None,
                            quantity=item.quantity,
                            status="allocated",
                        )
                    )
                if item.variant_id:
                    vq = ProductVariant.query.filter_by(id=item.variant_id)
                    if _supports_for_update():
                        vq = vq.with_for_update()
                    v_obj = vq.first()
                    if v_obj:
                        if v_obj.stock < item.quantity:
                            raise OrderError(
                                f"Insufficient variant stock for '{item.product_name}' ({item.selected_variant}).",
                                400,
                            )
                        v_obj.stock -= item.quantity
                db.session.flush()
                db.session.add(
                    StockMovement(
                        product_id=product.id,
                        change_amount=-item.quantity,
                        balance_after=product.available_stock,
                        movement_type="order_allocation",
                        reference_type="order",
                        reference_id=order.order_number,
                        notes=f"Allocated {item.quantity} unit(s) for {order.order_number}",
                        created_by_user_id=order.user_id,
                    )
                )
        order.inventory_reservation_status = "allocated"
        order.reservation_expires_at = None

    if order.coupon_code:
        coupon = Coupon.query.filter_by(code=order.coupon_code).first()
        if coupon:
            coupon.usage_count = (coupon.usage_count or 0) + 1

    if order.gift_card_code and Decimal(str(order.gift_card_amount or 0)) > 0:
        gc = GiftCard.query.filter_by(code=order.gift_card_code).first()
        if gc:
            gc_bal = Decimal(f"{float(gc.balance):.2f}")
            used = Decimal(f"{float(order.gift_card_amount):.2f}")
            gc.balance = max(Decimal("0.00"), gc_bal - used)

    user = db.session.get(User, order.user_id)
    if user:
        user.loyalty_points = (
            max(0, (user.loyalty_points or 0) - (order.loyalty_points_used or 0))
            + (order.loyalty_points_earned or 0)
        )

    CartItem.query.filter_by(user_id=order.user_id).delete()


def finalize_verified_order_payment(
    order: Order,
    tx: PaymentTransaction,
    method_label: str = "Razorpay",
) -> Order:
    """Confirm order, clear cart, deduct inventory/rewards & dispatch SMS strictly after verification."""
    if order.payment_status == "Paid" and tx.status in ("captured", "refunded"):
        return order

    _deduct_inventory_and_rewards(order)

    now = datetime.now(timezone.utc)
    prev_status = order.status
    order.status = "Confirmed"
    order.payment_status = "Paid"
    order.payment_gateway = "razorpay"
    order.payment_method = method_label or order.payment_method or "Razorpay"
    order.razorpay_order_id = tx.razorpay_order_id or order.razorpay_order_id
    order.razorpay_payment_id = tx.razorpay_payment_id or order.razorpay_payment_id
    order.paid_at = order.paid_at or now
    record_order_status_history(
        order,
        prev_status,
        "Confirmed",
        note=f"Payment verified via {order.payment_method}",
        changed_by_user_id=order.user_id,
    )
    db.session.commit()

    from services.notification_service import dispatch_notification_event

    amt_str = f"₹{float(order.total_amount):,.0f}"
    dispatch_notification_event(
        user_id=order.user_id,
        event_type="order_confirmed",
        category="order",
        order_id=order.id,
        context={
            "order_number": order.order_number,
            "amount": amt_str,
            "estimated_delivery": order.estimated_delivery or "2-4 business days",
            "loyalty_points": order.loyalty_points_earned,
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ord:{order.id}:order_confirmed",
    )
    dispatch_notification_event(
        user_id=order.user_id,
        event_type="payment_confirmed",
        category="payment",
        order_id=order.id,
        context={
            "order_number": order.order_number,
            "amount": amt_str,
            "payment_method": order.payment_method,
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ord:{order.id}:payment_confirmed",
    )

    notify_order_sms_event(order, "order_confirmed")
    notify_order_sms_event(order, "payment_confirmed")
    return order


def create_order_from_cart(user_id: int, shipping_data: dict) -> Order:
    """Create a Development-mode Demo Checkout order with concurrency locking & idempotency."""
    if not current_app.config.get("ALLOW_DEMO_CHECKOUT", False):
        raise OrderError(
            "Demo Checkout is disabled in production mode. Please use Razorpay.",
            403,
        )

    with _INVENTORY_LOCK:
        return _create_order_from_cart_tx(user_id, shipping_data)


def _create_order_from_cart_tx(user_id: int, shipping_data: dict) -> Order:
    idemp_key = (shipping_data.get("idempotency_key") or "").strip()[:120] or None
    if idemp_key:
        existing_ord = Order.query.filter_by(idempotency_key=idemp_key).first()
        if existing_ord and existing_ord.user_id == user_id:
            return existing_ord

    try:
        snap = prepare_checkout_snapshot(user_id, shipping_data)
        payment_method = snap["payment_method"]
        if payment_method.lower() == "razorpay":
            raise OrderError("Use the Razorpay payment endpoint to initiate online payments.", 400)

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
            idempotency_key=idemp_key,
            payment_method=payment_method,
            payment_status="Demo Paid",
            payment_gateway="demo",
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
        db.session.flush()

        _deduct_inventory_and_rewards(order)
        record_order_status_history(
            order,
            None,
            "Pending",
            note=(
                "Quick-commerce order placed & centre stock allocated"
                if order.is_quick_commerce
                else "Order placed (Demo Checkout)"
            ),
            changed_by_user_id=user_id,
        )

        demo_tx = PaymentTransaction(
            order_id=order.id,
            user_id=user_id,
            gateway="demo",
            currency="INR",
            amount=snap["total_amount"],
            amount_paise=snap["amount_paise"],
            method=payment_method.lower().replace(" ", "_"),
            status="demo_paid",
            signature_verified=False,
        )
        db.session.add(demo_tx)
        db.session.commit()
    except OrderError:
        db.session.rollback()
        raise

    from services.notification_service import dispatch_notification_event

    amt_str = f"₹{float(snap['total_amount']):,.0f}"
    dispatch_notification_event(
        user_id=user_id,
        event_type="order_confirmed",
        category="order",
        order_id=order.id,
        context={
            "order_number": order.order_number,
            "amount": amt_str,
            "estimated_delivery": order.estimated_delivery or "2-4 business days",
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ord:{order.id}:order_confirmed",
    )
    dispatch_notification_event(
        user_id=user_id,
        event_type="payment_confirmed",
        category="payment",
        order_id=order.id,
        context={
            "order_number": order.order_number,
            "amount": amt_str,
            "payment_method": payment_method,
        },
        link="/orders",
        channels=("in_app", "email"),
        idempotency_key=f"ord:{order.id}:payment_confirmed",
    )

    notify_order_sms_event(order, "order_confirmed")
    notify_order_sms_event(order, "payment_confirmed")
    return order


def update_order_status(
    order_id: int,
    new_status: str,
    note: str = "",
    actor_user_id: int | None = None,
) -> Order:
    """Validate and update an order's status, managing global/centre stock and audit timeline."""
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
        if order.payment_status in ("Paid", "Demo Paid", "Refunded"):
            if order.is_quick_commerce and order.fulfillment_center_id:
                release_center_stock_for_order(
                    order, from_reservation=False, actor_user_id=actor_user_id or order.user_id
                )
            else:
                for item in order.items:
                    if item.product_id:
                        product = db.session.get(Product, item.product_id)
                        if product:
                            product.stock += item.quantity
                        if item.variant_id:
                            v_obj = db.session.get(ProductVariant, item.variant_id)
                            if v_obj:
                                v_obj.stock += item.quantity
                order.inventory_reservation_status = "released"
                for rrow in InventoryReservation.query.filter_by(order_id=order.id, status="allocated").all():
                    rrow.status = "released"
            user = db.session.get(User, order.user_id)
            if user:
                user.loyalty_points = max(
                    0,
                    (user.loyalty_points or 0)
                    - (order.loyalty_points_earned or 0)
                    + (order.loyalty_points_used or 0),
                )
    elif previous_status == "Cancelled" and new_status != "Cancelled":
        if order.is_quick_commerce and order.fulfillment_center_id:
            try:
                allocate_center_stock_for_order(
                    order, from_reservation=False, actor_user_id=actor_user_id or order.user_id
                )
            except QuickCommerceError as err:
                raise OrderError(err.message, err.status_code)
        else:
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
            if item.variant_id:
                v_obj = db.session.get(ProductVariant, item.variant_id)
                if v_obj:
                    if v_obj.stock < item.quantity:
                        raise OrderError(
                            f"Insufficient variant stock for '{item.product_name}' ({item.selected_variant}).",
                            400,
                        )
                    v_obj.stock -= item.quantity

    order.status = new_status
    if new_status == "Delivered":
        order.delivered_at = order.delivered_at or datetime.now(timezone.utc)
        order.delivery_status = "Delivered"
        finalize_center_stock_on_delivery(order, actor_user_id=actor_user_id or order.user_id)
    elif new_status == "Out for Delivery":
        order.delivery_status = "Out for Delivery"

    record_order_status_history(
        order,
        previous_status,
        new_status,
        note=note or (order.cancellation_reason if new_status == "Cancelled" else f"Order status updated to {new_status}"),
        changed_by_user_id=actor_user_id,
    )
    db.session.commit()

    status_event_map = {
        "Confirmed": "order_confirmed",
        "Processing": "order_processing",
        "Shipped": "order_shipped",
        "Out for Delivery": "out_for_delivery",
        "Delivered": "order_delivered",
        "Cancelled": "order_cancelled",
    }
    evt = status_event_map.get(new_status)
    from services.notification_service import dispatch_notification_event

    note_txt = f"Reason: {order.cancellation_reason}." if new_status == "Cancelled" and order.cancellation_reason else (note or "")
    if evt:
        dispatch_notification_event(
            user_id=order.user_id,
            event_type=evt,
            category="order",
            order_id=order.id,
            context={
                "order_number": order.order_number,
                "amount": f"₹{float(order.total_amount):,.0f}",
                "estimated_delivery": order.estimated_delivery or "2-4 business days",
                "delivery_slot": order.delivery_slot or "Standard window",
                "note": note_txt,
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"ord:{order.id}:{evt}",
        )
        notify_order_sms_event(order, evt, extra_note=note_txt)
    else:
        dispatch_notification_event(
            user_id=order.user_id,
            event_type=f"order_status_{new_status.lower().replace(' ', '_')}",
            category="order",
            order_id=order.id,
            context={
                "title": f"Order {order.order_number} Updated",
                "message": f"Your order status is now {new_status}.",
                "order_number": order.order_number,
            },
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key=f"ord:{order.id}:status:{new_status}",
        )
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
