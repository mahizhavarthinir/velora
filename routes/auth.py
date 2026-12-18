import re
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from database import db
from models.extras import Notification
from models.user import User
from services.auth_service import get_current_user, login_required
from services.cart_service import merge_guest_cart_to_user

auth_bp = Blueprint("auth", __name__)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@auth_bp.route("/login")
def login_page():
    if get_current_user():
        return redirect(url_for("products.home_page"))
    return render_template("login.html")


@auth_bp.route("/register")
def register_page():
    if get_current_user():
        return redirect(url_for("products.home_page"))
    return render_template("register.html")


@auth_bp.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password")

    if len(name) < 2:
        return jsonify({"error": "Full name must be at least 2 characters."}), 400
    if not EMAIL_REGEX.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400
    if confirm_password is not None and password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "An account with this email already exists."}), 409

    user = User(name=name, email=email, role="customer", loyalty_points=100)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    db.session.add(
        Notification(
            user_id=user.id,
            title="Welcome to VELORA!",
            message="You received 100 bonus loyalty points to get started.",
            link="/account",
        )
    )
    db.session.commit()

    session["user_id"] = user.id
    session["user_role"] = user.role
    session.permanent = True
    merge_guest_cart_to_user(user.id)

    return jsonify(
        {
            "message": "Account created successfully.",
            "user": user.to_dict(),
        }
    ), 201


@auth_bp.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid email or password."}), 401

    session["user_id"] = user.id
    session["user_role"] = user.role
    session.permanent = True
    merge_guest_cart_to_user(user.id)

    return jsonify(
        {
            "message": "Signed in successfully.",
            "user": user.to_dict(),
        }
    ), 200


@auth_bp.route("/api/logout", methods=["POST"])
def api_logout():
    session.pop("user_id", None)
    session.pop("user_role", None)
    session.modified = True
    return jsonify({"message": "Signed out successfully."}), 200


@auth_bp.route("/api/profile", methods=["GET"])
@login_required
def api_profile():
    user = get_current_user()
    return jsonify({"user": user.to_dict(include_stats=True)}), 200
