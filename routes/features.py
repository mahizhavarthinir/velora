import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import Blueprint, jsonify, render_template, request
from database import db
from models.extras import (
    Address,
    Coupon,
    GiftCard,
    Notification,
    ReturnRequest,
    SupportTicket,
    WishlistItem,
)
from models.product import Product
from services.auth_service import get_current_user, login_required

features_bp = Blueprint("features", __name__)


@features_bp.route("/account")
@login_required
def account_page():
    user = get_current_user()
    addresses = Address.query.filter_by(user_id=user.id).order_by(
        Address.is_default.desc(), Address.created_at.desc()
    ).all()
    returns = ReturnRequest.query.filter_by(user_id=user.id).order_by(
        ReturnRequest.created_at.desc()
    ).all()
    return render_template(
        "account.html",
        addresses=addresses,
        returns=returns,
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


# ----------------- PIN Code Delivery Checker -----------------
@features_bp.route("/api/delivery/check", methods=["GET"])
def api_check_delivery():
    pin = (request.args.get("pincode") or "").strip()
    if not re.match(r"^[A-Za-z0-9\- ]{4,10}$", pin) or not any(ch.isdigit() for ch in pin):
        return jsonify(
            {
                "serviceable": False,
                "error": "Please enter a valid 5 or 6 digit PIN / Postal code.",
            }
        ), 400

    # Deterministic serviceability simulation based on PIN prefix
    digits = "".join(ch for ch in pin if ch.isdigit())
    express = len(digits) >= 5 and int(digits[-1]) % 2 == 0
    today = datetime.now(timezone.utc)
    eta_days = 2 if express else 4
    eta_date = (today + timedelta(days=eta_days)).strftime("%a, %b %d")

    return jsonify(
        {
            "serviceable": True,
            "pincode": pin,
            "express_available": express,
            "estimated_date": eta_date,
            "message": (
                f"Express delivery available by {eta_date} (Free over $150)"
                if express
                else f"Standard doorstep delivery by {eta_date}"
            ),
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
            "message": f"{coupon.code} applied! You save ${discount:.2f}.",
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
    if amount < 10 or amount > 1000:
        return jsonify({"error": "Gift card amount must be between $10 and $1,000."}), 400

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
            message=f"Demo Gift Card {code} (${float(amount):.2f}) is ready for use at checkout.",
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


# ----------------- Notifications -----------------
@features_bp.route("/api/notifications", methods=["GET"])
def api_notifications():
    user = get_current_user()
    if not user:
        return jsonify({"notifications": [], "unread_count": 0}), 200
    rows = Notification.query.filter_by(user_id=user.id).order_by(
        Notification.created_at.desc()
    ).limit(15).all()
    unread = sum(1 for r in rows if not r.is_read)
    return jsonify(
        {
            "notifications": [n.to_dict() for n in rows],
            "unread_count": unread,
        }
    ), 200


@features_bp.route("/api/notifications/read", methods=["POST"])
@login_required
def api_mark_notifications_read():
    user = get_current_user()
    Notification.query.filter_by(user_id=user.id, is_read=False).update(
        {"is_read": True}
    )
    db.session.commit()
    return jsonify({"message": "Notifications marked as read.", "unread_count": 0}), 200


# ----------------- Customer Support -----------------
@features_bp.route("/api/support", methods=["POST"])
def api_create_support_ticket():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or (user.name if user else "")).strip()
    email = (data.get("email") or (user.email if user else "")).strip().lower()
    subject = (data.get("subject") or "").strip()
    message = (data.get("message") or "").strip()

    if len(name) < 2 or "@" not in email or len(subject) < 3 or len(message) < 10:
        return jsonify({"error": "Please fill in your name, email, subject, and message (10+ characters)."}), 400

    ticket = SupportTicket(
        user_id=user.id if user else None,
        name=name,
        email=email,
        subject=subject,
        message=message,
    )
    db.session.add(ticket)
    db.session.commit()
    return jsonify(
        {
            "message": "Your support request has been received. Our concierge team will respond shortly.",
            "ticket": ticket.to_dict(),
        }
    ), 201
