import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import Blueprint, current_app, jsonify, render_template, request, session
from database import db
from models.extras import (
    Address,
    Coupon,
    GiftCard,
    Notification,
    ReturnRequest,
    SupportConversation,
    SupportMessage,
    SupportTicket,
    WishlistItem,
)
from models.operations import DeliveryZone, NewsletterSubscriber
from models.product import Product
from services.auth_service import get_current_user, login_required
from services.quick_commerce_service import (
    INDIAN_PIN_REGEX,
    check_cart_serviceability,
    resolve_zone_and_center,
)
from services.currency_service import (
    get_active_currency,
    get_inr_to_usd_info,
    set_active_currency,
)
from services.sms_service import process_msg91_dlr_payload, verify_webhook_auth

features_bp = Blueprint("features", __name__)


@features_bp.route("/api/currency", methods=["GET", "POST"])
def api_currency():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        try:
            chosen = set_active_currency(data.get("currency"))
        except ValueError as err:
            return jsonify({"error": str(err)}), 400
    else:
        chosen = get_active_currency()

    fx = get_inr_to_usd_info()
    return jsonify(
        {
            "currency": chosen,
            "supported": ["INR", "USD"],
            "rate": fx["rate"],
            "rate_inr_to_usd": fx["rate"],
            "source": fx["source"],
            "rate_source": fx["source"],
            "rate_updated_at": fx["fetched_at"],
        }
    ), 200


@features_bp.route("/api/location/pincode", methods=["GET", "POST"])
def api_location_pincode():
    """Validate Indian 6-digit PIN code (100000-999999) and check active operational zones."""
    user = get_current_user()
    if request.method == "GET":
        saved_pin = session.get("delivery_pincode") or (user.delivery_pincode if user and user.delivery_pincode else "")
        resolved = resolve_zone_and_center(saved_pin) if saved_pin else {"serviceable": False, "zone": None, "fulfillment_center": None, "reason": ""}
        zone = resolved.get("zone")
        center = resolved.get("fulfillment_center")
        return jsonify(
            {
                "pincode": saved_pin,
                "serviceable": bool(resolved.get("serviceable")),
                "zone_configured": zone is not None,
                "zone": zone.to_dict() if zone else None,
                "fulfillment_center": center.to_dict() if center else None,
                "eta_label": resolved.get("eta_label", ""),
                "reason": resolved.get("reason", ""),
            }
        ), 200

    data = request.get_json(silent=True) or {}
    raw_pin = (data.get("pincode") or "").strip()
    if not raw_pin:
        session.pop("delivery_pincode", None)
        session.modified = True
        if user:
            user.delivery_pincode = None
            db.session.commit()
        return jsonify({"pincode": "", "serviceable": False, "zone_configured": False, "zone": None, "message": "Delivery PIN cleared."}), 200

    if not INDIAN_PIN_REGEX.match(raw_pin):
        return jsonify(
            {
                "error": "Please enter a valid 6-digit Indian PIN code (first digit 1-9, digits only, e.g. 560001)."
            }
        ), 400

    session["delivery_pincode"] = raw_pin
    session.modified = True
    if user:
        user.delivery_pincode = raw_pin
        db.session.commit()

    resolved = resolve_zone_and_center(raw_pin)
    zone = resolved.get("zone")
    center = resolved.get("fulfillment_center")
    return jsonify(
        {
            "pincode": raw_pin,
            "serviceable": bool(resolved.get("serviceable")),
            "zone_configured": zone is not None,
            "zone": zone.to_dict() if zone else None,
            "fulfillment_center": center.to_dict() if center else None,
            "eta_label": resolved.get("eta_label", ""),
            "reason": resolved.get("reason", ""),
            "message": f"Delivery PIN updated to {raw_pin}.",
        }
    ), 200


@features_bp.route("/api/newsletter/subscribe", methods=["POST"])
def api_newsletter_subscribe():
    """Persist email newsletter subscription cleanly in MySQL without duplicates."""
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    source = (data.get("source") or "homepage").strip()[:60]
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return jsonify({"error": "Please enter a valid email address."}), 400

    existing = NewsletterSubscriber.query.filter_by(email=email).first()
    if existing:
        if existing.is_active:
            return jsonify({"message": "You are already subscribed to VELORA updates.", "subscriber": existing.to_dict()}), 200
        existing.is_active = True
        existing.unsubscribed_at = None
        db.session.commit()
        return jsonify({"message": "Welcome back! Your newsletter subscription is active.", "subscriber": existing.to_dict()}), 200

    sub = NewsletterSubscriber(email=email, source=source, is_active=True)
    db.session.add(sub)
    db.session.commit()
    return jsonify({"message": "Subscribed successfully! Thank you for joining VELORA.", "subscriber": sub.to_dict()}), 201


@features_bp.route("/account")
@login_required
def account_page():
    from models.cart import CartItem
    from models.order import Order

    user = get_current_user()
    addresses = Address.query.filter_by(user_id=user.id).order_by(
        Address.is_default.desc(), Address.created_at.desc()
    ).all()
    returns = ReturnRequest.query.filter_by(user_id=user.id).order_by(
        ReturnRequest.created_at.desc()
    ).all()
    recent_orders = (
        Order.query.filter_by(user_id=user.id)
        .order_by(Order.created_at.desc())
        .limit(5)
        .all()
    )
    wishlist_count = WishlistItem.query.filter_by(user_id=user.id).count()
    cart_count = sum(c.quantity for c in CartItem.query.filter_by(user_id=user.id).all())
    return render_template(
        "account.html",
        addresses=addresses,
        returns=returns,
        recent_orders=recent_orders,
        wishlist_count=wishlist_count,
        account_cart_count=cart_count,
    )


@features_bp.route("/gift-cards")
def gift_cards_page():
    return render_template("gift_cards.html")


@features_bp.route("/support")
def support_page():
    return render_template("support.html")


@features_bp.route("/compare")
def compare_page():
    return render_template("compare.html")


# ----------------- Persistent Wishlist -----------------
@features_bp.route("/api/wishlist", methods=["GET"])
def api_get_wishlist():
    user = get_current_user()
    if not user:
        return jsonify({"items": [], "authenticated": False}), 200
    rows = WishlistItem.query.filter_by(user_id=user.id).order_by(
        WishlistItem.created_at.desc()
    ).all()
    return jsonify(
        {
            "items": [r.to_dict() for r in rows if r.product],
            "authenticated": True,
        }
    ), 200


@features_bp.route("/api/wishlist", methods=["POST"])
@login_required
def api_toggle_wishlist():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        pid = int(data.get("product_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid product_id is required."}), 400

    product = db.session.get(Product, pid)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    existing = WishlistItem.query.filter_by(user_id=user.id, product_id=pid).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        saved = False
    else:
        db.session.add(WishlistItem(user_id=user.id, product_id=pid))
        db.session.commit()
        saved = True

    rows = WishlistItem.query.filter_by(user_id=user.id).order_by(
        WishlistItem.created_at.desc()
    ).all()
    return jsonify(
        {
            "saved": saved,
            "items": [r.to_dict() for r in rows if r.product],
        }
    ), 200


@features_bp.route("/api/wishlist/<int:product_id>", methods=["DELETE"])
@login_required
def api_delete_wishlist(product_id: int):
    user = get_current_user()
    existing = WishlistItem.query.filter_by(user_id=user.id, product_id=product_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
    rows = WishlistItem.query.filter_by(user_id=user.id).order_by(
        WishlistItem.created_at.desc()
    ).all()
    return jsonify({"items": [r.to_dict() for r in rows if r.product]}), 200


@features_bp.route("/api/wishlist/sync", methods=["POST"])
@login_required
def api_sync_wishlist():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    product_ids = data.get("product_ids") or []
    if isinstance(product_ids, list):
        for raw_pid in product_ids[:50]:
            try:
                pid = int(raw_pid)
            except (TypeError, ValueError):
                continue
            if db.session.get(Product, pid):
                exists = WishlistItem.query.filter_by(user_id=user.id, product_id=pid).first()
                if not exists:
                    db.session.add(WishlistItem(user_id=user.id, product_id=pid))
        db.session.commit()
    rows = WishlistItem.query.filter_by(user_id=user.id).order_by(
        WishlistItem.created_at.desc()
    ).all()
    return jsonify({"items": [r.to_dict() for r in rows if r.product]}), 200


# ----------------- Product Comparison -----------------
@features_bp.route("/api/products/compare", methods=["GET"])
def api_compare_products():
    raw_ids = (request.args.get("ids") or "").strip()
    ids = []
    for part in raw_ids.split(","):
        if part.strip().isdigit():
            ids.append(int(part.strip()))
    ids = list(dict.fromkeys(ids))[:3]
    if not ids:
        return jsonify({"products": []}), 200
    products = Product.query.filter(Product.id.in_(ids)).all()
    prod_map = {p.id: p.to_dict() for p in products}
    return jsonify({"products": [prod_map[i] for i in ids if i in prod_map]}), 200


# ----------------- PIN Code Delivery Checker (Strict Zone Lookup) -----------------
@features_bp.route("/api/delivery/check", methods=["GET"])
def api_check_delivery():
    pin = (request.args.get("pincode") or "").strip()
    if not INDIAN_PIN_REGEX.match(pin):
        return jsonify(
            {
                "serviceable": False,
                "error": "Please enter a valid 6-digit Indian PIN code (first digit 1-9, digits only).",
            }
        ), 400

    require_quick = str(request.args.get("quick") or "0").lower() in ("1", "true", "yes")
    product_id_raw = request.args.get("product_id")
    line_specs = []
    if product_id_raw and str(product_id_raw).isdigit():
        prod = db.session.get(Product, int(product_id_raw))
        if prod:
            qty = max(1, int(request.args.get("quantity") or 1))
            line_specs.append((prod, qty))

    if line_specs:
        result = check_cart_serviceability(pin, line_specs, require_quick=require_quick)
        return jsonify(
            {
                "serviceable": bool(result["serviceable"]),
                "pincode": pin,
                "express_available": bool(result["zone"] and result["zone"].get("is_quick_eligible")),
                "zone": result["zone"],
                "fulfillment_center": result["fulfillment_center"],
                "estimated_date": result.get("eta_label", ""),
                "delivery_fee": result.get("delivery_fee", 0.0),
                "min_order_amount": result.get("min_order_amount", 0.0),
                "message": result["reason"],
                "slots": [
                    "Morning (9 AM - 12 PM)",
                    "Afternoon (12 PM - 4 PM)",
                    "Evening (5 PM - 8 PM)",
                ],
            }
        ), 200

    resolved = resolve_zone_and_center(pin, require_quick=require_quick)
    zone = resolved.get("zone")
    center = resolved.get("fulfillment_center")
    if not resolved["serviceable"] or not zone or not center:
        return jsonify(
            {
                "serviceable": False,
                "pincode": pin,
                "express_available": False,
                "zone": None,
                "fulfillment_center": None,
                "message": resolved["reason"],
                "slots": [],
            }
        ), 200

    return jsonify(
        {
            "serviceable": True,
            "pincode": pin,
            "express_available": bool(zone.is_quick_eligible),
            "zone": zone.to_dict(),
            "fulfillment_center": center.to_dict(),
            "estimated_date": resolved.get("eta_label", ""),
            "delivery_fee": float(zone.delivery_fee or 0),
            "min_order_amount": float(zone.min_order_amount or 0),
            "message": resolved.get("eta_label") or resolved["reason"],
            "slots": [
                "Morning (9 AM - 12 PM)",
                "Afternoon (12 PM - 4 PM)",
                "Evening (5 PM - 8 PM)",
            ],
        }
    ), 200


# ----------------- Coupons -----------------
@features_bp.route("/api/coupons/public", methods=["GET"])
def api_public_coupons():
    coupons = Coupon.query.filter_by(is_active=True).order_by(Coupon.id.asc()).all()
    return jsonify({"coupons": [c.to_dict() for c in coupons]}), 200


@features_bp.route("/api/coupons/validate", methods=["POST"])
def api_validate_coupon():
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    try:
        subtotal = float(data.get("subtotal", 0))
    except (TypeError, ValueError):
        subtotal = 0.0

    if not code:
        return jsonify({"error": "Please enter a coupon code."}), 400

    coupon = Coupon.query.filter_by(code=code).first()
    if not coupon:
        return jsonify({"error": f"Coupon '{code}' not found."}), 404

    ok, msg = coupon.is_currently_valid(subtotal)
    if not ok:
        return jsonify({"error": msg}), 400

    discount = coupon.compute_discount(subtotal)
    return jsonify(
        {
            "valid": True,
            "code": coupon.code,
            "discount_amount": discount,
            "message": f"{coupon.code} applied! You save ₹{discount:,.0f}.",
            "coupon": coupon.to_dict(),
        }
    ), 200


# ----------------- Gift Cards -----------------
@features_bp.route("/api/gift-cards", methods=["GET"])
@login_required
def api_list_user_gift_cards():
    user = get_current_user()
    cards = GiftCard.query.filter(
        db.or_(
            GiftCard.created_by_user_id == user.id,
            GiftCard.recipient_email == user.email,
        )
    ).order_by(GiftCard.created_at.desc()).all()
    return jsonify({"gift_cards": [c.to_dict() for c in cards]}), 200


@features_bp.route("/api/gift-cards/purchase", methods=["POST"])
@login_required
def api_purchase_gift_card():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        amount = Decimal(str(data.get("amount", 0)))
    except Exception:
        return jsonify({"error": "Invalid gift card amount."}), 400
    if amount < 250 or amount > 50000:
        return jsonify({"error": "Gift card amount must be between ₹250 and ₹50,000."}), 400

    recipient_email = (data.get("recipient_email") or user.email).strip().lower()
    message = (data.get("message") or "Enjoy shopping at VELORA!").strip()[:300]
    code = f"VLR-GC-{uuid.uuid4().hex[:6].upper()}"
    gc = GiftCard(
        code=code,
        initial_balance=amount,
        balance=amount,
        recipient_email=recipient_email,
        message=message,
        is_active=True,
        created_by_user_id=user.id,
    )
    db.session.add(gc)
    db.session.add(
        Notification(
            user_id=user.id,
            title="Gift Card Created",
            message=f"Demo Gift Card {code} (₹{float(amount):,.0f}) is ready for use at checkout.",
            link="/gift-cards",
        )
    )
    db.session.commit()
    return jsonify({"message": "Demo gift card issued!", "gift_card": gc.to_dict()}), 201


@features_bp.route("/api/gift-cards/check", methods=["POST"])
def api_check_gift_card():
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    if not code:
        return jsonify({"error": "Enter a gift card code."}), 400
    gc = GiftCard.query.filter_by(code=code, is_active=True).first()
    if not gc:
        return jsonify({"error": f"Gift card '{code}' not found or inactive."}), 404
    return jsonify({"gift_card": gc.to_dict()}), 200


# ----------------- Saved Addresses -----------------
@features_bp.route("/api/addresses", methods=["GET", "POST"])
@login_required
def api_addresses():
    user = get_current_user()
    if request.method == "GET":
        rows = Address.query.filter_by(user_id=user.id).order_by(
            Address.is_default.desc(), Address.created_at.desc()
        ).all()
        return jsonify({"addresses": [a.to_dict() for a in rows]}), 200

    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "Home").strip()
    full_name = (data.get("full_name") or "").strip()
    phone = (data.get("phone") or "").strip()
    street_address = (data.get("street_address") or "").strip()
    city = (data.get("city") or "").strip()
    postal_code = (data.get("postal_code") or "").strip()
    is_default = bool(data.get("is_default", False))

    if not all([full_name, phone, street_address, city, postal_code]):
        return jsonify({"error": "All address fields are required."}), 400

    if is_default:
        Address.query.filter_by(user_id=user.id).update({"is_default": False})

    addr = Address(
        user_id=user.id,
        label=label,
        full_name=full_name,
        phone=phone,
        street_address=street_address,
        city=city,
        postal_code=postal_code,
        is_default=is_default or Address.query.filter_by(user_id=user.id).count() == 0,
    )
    db.session.add(addr)
    db.session.commit()
    return jsonify({"message": "Address saved.", "address": addr.to_dict()}), 201


@features_bp.route("/api/addresses/<int:addr_id>", methods=["DELETE"])
@login_required
def api_delete_address(addr_id: int):
    user = get_current_user()
    addr = db.session.get(Address, addr_id)
    if not addr or addr.user_id != user.id:
        return jsonify({"error": "Address not found."}), 404
    db.session.delete(addr)
    db.session.commit()
    return jsonify({"message": "Address deleted."}), 200


# ----------------- Notifications & Customer Preferences -----------------
@features_bp.route("/notifications")
@login_required
def notifications_page():
    from services.notification_service import get_or_create_preferences

    user = get_current_user()
    prefs = get_or_create_preferences(user.id)
    rows = (
        Notification.query.filter_by(user_id=user.id)
        .order_by(Notification.created_at.desc())
        .limit(80)
        .all()
    )
    unread_count = Notification.query.filter_by(user_id=user.id, is_read=False).count()
    return render_template(
        "notifications.html",
        notifications_list=rows,
        unread_count=unread_count,
        preferences=prefs,
    )


@features_bp.route("/api/notifications", methods=["GET"])
def api_notifications():
    user = get_current_user()
    if not user:
        return jsonify({"notifications": [], "unread_count": 0}), 200
    category = (request.args.get("category") or "").strip().lower()
    unread_only = str(request.args.get("unread_only") or "").strip().lower() in ("1", "true", "yes")
    try:
        limit = max(1, min(100, int(request.args.get("limit", 40))))
    except (TypeError, ValueError):
        limit = 40

    q = Notification.query.filter_by(user_id=user.id)
    if category and category != "all":
        q = q.filter(Notification.category == category)
    if unread_only:
        q = q.filter(Notification.is_read.is_(False))
    rows = q.order_by(Notification.created_at.desc()).limit(limit).all()
    unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
    return jsonify(
        {
            "notifications": [n.to_dict() for n in rows],
            "unread_count": unread,
        }
    ), 200


@features_bp.route("/api/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def api_mark_single_notification_read(notif_id: int):
    user = get_current_user()
    notif = db.session.get(Notification, notif_id)
    if not notif or notif.user_id != user.id:
        return jsonify({"error": "Notification not found."}), 404
    now = datetime.now(timezone.utc)
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = now
        db.session.commit()
    unread = Notification.query.filter_by(user_id=user.id, is_read=False).count()
    return jsonify(
        {
            "message": "Notification marked as read.",
            "notification": notif.to_dict(),
            "unread_count": unread,
        }
    ), 200


@features_bp.route("/api/notifications/read", methods=["POST"])
@login_required
def api_mark_notifications_read():
    user = get_current_user()
    now = datetime.now(timezone.utc)
    Notification.query.filter_by(user_id=user.id, is_read=False).update(
        {"is_read": True, "read_at": now}
    )
    db.session.commit()
    return jsonify({"message": "Notifications marked as read.", "unread_count": 0}), 200


@features_bp.route("/api/notifications/preferences", methods=["GET", "PUT"])
@login_required
def api_notification_preferences():
    from services.notification_service import get_or_create_preferences, update_user_preferences

    user = get_current_user()
    if request.method == "GET":
        pref = get_or_create_preferences(user.id)
        return jsonify({"preferences": pref.to_dict()}), 200

    data = request.get_json(silent=True) or {}
    pref = update_user_preferences(user.id, data)
    return jsonify(
        {
            "message": "Notification preferences saved.",
            "preferences": pref.to_dict(),
        }
    ), 200


# ----------------- Customer Support & Messaging -----------------
@features_bp.route("/api/support", methods=["POST"])
def api_create_support_ticket():
    from services.notification_service import notify_owners_of_customer_message

    user = get_current_user()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or (user.name if user else "")).strip()
    email = (data.get("email") or (user.email if user else "")).strip().lower()
    subject = (data.get("subject") or "").strip()
    message = (data.get("message") or "").strip()
    order_number = (data.get("order_number") or "").strip()[:60] or None

    if len(name) < 2 or "@" not in email or len(subject) < 3 or len(message) < 10:
        return jsonify({"error": "Please fill in your name, email, subject, and message (10+ characters)."}), 400

    now = datetime.now(timezone.utc)
    ticket = SupportTicket(
        user_id=user.id if user else None,
        name=name,
        email=email,
        subject=subject,
        message=message,
    )
    db.session.add(ticket)

    conv = SupportConversation(
        user_id=user.id if user else None,
        customer_name=name,
        customer_email=email,
        subject=subject,
        order_number=order_number,
        status="Open",
        unread_by_admin=True,
        unread_by_customer=False,
        last_message_preview=message[:240],
        last_message_at=now,
    )
    db.session.add(conv)
    db.session.flush()

    msg_row = SupportMessage(
        conversation_id=conv.id,
        sender_user_id=user.id if user else None,
        sender_role="customer",
        sender_name=name,
        body=message,
    )
    db.session.add(msg_row)
    db.session.commit()

    owner_alert = notify_owners_of_customer_message(conv, msg_row)
    return jsonify(
        {
            "message": "Your support request has been received. Our concierge team will respond shortly.",
            "ticket": ticket.to_dict(),
            "conversation": conv.to_dict(include_messages=True),
            "owner_notified": owner_alert,
        }
    ), 201


@features_bp.route("/api/support/conversations", methods=["GET", "POST"])
@login_required
def api_customer_conversations():
    from services.notification_service import notify_owners_of_customer_message

    user = get_current_user()
    if request.method == "GET":
        rows = (
            SupportConversation.query.filter_by(user_id=user.id)
            .order_by(SupportConversation.last_message_at.desc())
            .all()
        )
        unread_count = sum(1 for r in rows if r.unread_by_customer)
        return jsonify(
            {
                "conversations": [r.to_dict() for r in rows],
                "unread_count": unread_count,
            }
        ), 200

    data = request.get_json(silent=True) or {}
    subject = (data.get("subject") or "").strip()
    body = (data.get("message") or data.get("body") or "").strip()
    order_number = (data.get("order_number") or "").strip()[:60] or None
    if len(subject) < 3 or len(body) < 3:
        return jsonify({"error": "Subject (3+ chars) and message (3+ chars) are required."}), 400

    now = datetime.now(timezone.utc)
    conv = SupportConversation(
        user_id=user.id,
        customer_name=user.name,
        customer_email=user.email,
        subject=subject[:180],
        order_number=order_number,
        status="Open",
        unread_by_admin=True,
        unread_by_customer=False,
        last_message_preview=body[:240],
        last_message_at=now,
    )
    db.session.add(conv)
    db.session.flush()
    msg_row = SupportMessage(
        conversation_id=conv.id,
        sender_user_id=user.id,
        sender_role="customer",
        sender_name=user.name,
        body=body,
    )
    db.session.add(msg_row)
    db.session.commit()
    owner_alert = notify_owners_of_customer_message(conv, msg_row)
    return jsonify(
        {
            "message": "Conversation started. You will be notified when VELORA replies.",
            "conversation": conv.to_dict(include_messages=True),
            "owner_notified": owner_alert,
        }
    ), 201


@features_bp.route("/api/support/conversations/<int:conv_id>", methods=["GET"])
@login_required
def api_customer_conversation_detail(conv_id: int):
    user = get_current_user()
    conv = db.session.get(SupportConversation, conv_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    if conv.user_id != user.id and user.role != "admin":
        return jsonify({"error": "Access denied."}), 403
    if conv.user_id == user.id and conv.unread_by_customer:
        conv.unread_by_customer = False
        db.session.commit()
    return jsonify({"conversation": conv.to_dict(include_messages=True)}), 200


@features_bp.route("/api/support/conversations/<int:conv_id>/reply", methods=["POST"])
@login_required
def api_customer_conversation_reply(conv_id: int):
    from services.notification_service import notify_owners_of_customer_message

    user = get_current_user()
    conv = db.session.get(SupportConversation, conv_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    if conv.user_id != user.id:
        return jsonify({"error": "Access denied."}), 403

    data = request.get_json(silent=True) or {}
    body = (data.get("message") or data.get("body") or "").strip()
    if len(body) < 2:
        return jsonify({"error": "Reply message cannot be empty."}), 400

    msg_row = SupportMessage(
        conversation_id=conv.id,
        sender_user_id=user.id,
        sender_role="customer",
        sender_name=user.name,
        body=body,
    )
    conv.status = "Open"
    conv.resolved_at = None
    conv.unread_by_admin = True
    conv.unread_by_customer = False
    conv.last_message_preview = body[:240]
    conv.last_message_at = datetime.now(timezone.utc)
    db.session.add(msg_row)
    db.session.commit()
    owner_alert = notify_owners_of_customer_message(conv, msg_row)
    return jsonify(
        {
            "message": "Reply sent to VELORA Support.",
            "conversation": conv.to_dict(include_messages=True),
            "owner_notified": owner_alert,
        }
    ), 201


# ----------------- MSG91 Delivery Report (DLR) Webhook -----------------
@features_bp.route("/api/webhooks/msg91/dlr", methods=["POST"])
def api_msg91_dlr_webhook():
    raw_body = request.get_data() or b""
    if not current_app.config.get("MSG91_WEBHOOK_SECRET"):
        return jsonify({"error": "MSG91 webhook authentication secret is not configured."}), 503
    if not verify_webhook_auth(request.headers, raw_body):
        current_app.logger.warning("Unauthorized MSG91 DLR webhook attempt rejected.")
        return jsonify({"error": "Unauthorized webhook request."}), 401

    payload = request.get_json(silent=True)
    if payload is None and request.form:
        payload = request.form.to_dict()
        for key in ("reports", "data"):
            if key in payload and isinstance(payload[key], str):
                try:
                    import json as _json
                    payload = _json.loads(payload[key])
                except Exception:
                    pass
    if payload is None:
        return jsonify({"error": "Invalid or empty webhook payload."}), 400

    try:
        result = process_msg91_dlr_payload(payload)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    return jsonify({"message": "DLR callback processed.", **result}), 200
