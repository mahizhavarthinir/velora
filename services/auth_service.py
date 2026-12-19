from functools import wraps
from flask import session, jsonify, redirect, url_for, request
from database import db
from models.user import User


def get_current_user() -> User | None:
    """Return the authenticated User from the current session, or None."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = db.session.get(User, user_id)
    if not user or not bool(user.is_active):
        return None
    sess_ver = session.get("user_session_version")
    if sess_ver is not None and int(sess_ver) != int(user.session_version or 1):
        return None
    return user


def login_required(fn):
    """Protect API or page routes requiring an authenticated user."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.login_page", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    """Protect API or page routes requiring an authenticated admin role."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.login_page", next=request.path))
        if user.role != "admin":
            if request.path.startswith("/api/"):
                return (
                    jsonify({"error": "Administrator privileges required."}),
                    403,
                )
            return redirect(url_for("products.home_page"))
        return fn(*args, **kwargs)

    return wrapper


def delivery_partner_required(fn):
    """Protect API or page routes requiring an active Delivery Partner account."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        from models.operations import DeliveryPartner

        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("auth.login_page", next=request.path))
        if user.role != "delivery_partner":
            if request.path.startswith("/api/"):
                return (
                    jsonify({"error": "Delivery partner account required."}),
                    403,
                )
            return redirect(url_for("products.home_page"))
        partner = DeliveryPartner.query.filter_by(user_id=user.id, is_active=True).first()
        if not partner:
            if request.path.startswith("/api/"):
                return (
                    jsonify({"error": "Delivery partner profile is inactive or unlinked."}),
                    403,
                )
            return redirect(url_for("products.home_page"))
        return fn(*args, **kwargs)

    return wrapper
