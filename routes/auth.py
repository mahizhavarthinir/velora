import re
from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import or_
from database import db
from models.extras import Notification, SmsLog
from models.user import User
from services.auth_service import get_current_user, login_required
from services.cart_service import merge_guest_cart_to_user
from services.notification_service import dispatch_notification_event
from services.otp_service import OtpError, issue_otp, verify_otp
from services.security_service import check_rate_limit, get_client_ip
from services.sms_service import mask_mobile, normalize_indian_mobile

auth_bp = Blueprint("auth", __name__)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _establish_user_session(user: User) -> None:
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["user_session_version"] = int(user.session_version or 1)
    if user.delivery_pincode and not session.get("delivery_pincode"):
        session["delivery_pincode"] = user.delivery_pincode
    session.permanent = True
    merge_guest_cart_to_user(user.id)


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
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("register", ip, limit=10, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many registration attempts. Please try again in {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password")

    if len(name) < 2:
        return jsonify({"error": "Full name must be at least 2 characters."}), 400
    if not EMAIL_REGEX.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400
    if confirm_password is not None and password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400

    existing_email = User.query.filter_by(email=email).first()
    if existing_email and existing_email.is_active:
        return jsonify({"error": "An account with this email already exists."}), 409

    existing_mobile = User.query.filter(
        or_(User.mobile_number == mobile_number, User.phone == mobile_number)
    ).first()
    if existing_mobile and existing_mobile.is_active:
        return jsonify({"error": "An account with this mobile number already exists."}), 409

    # Reuse unverified pending account if re-attempting registration before activation
    user = existing_email or existing_mobile
    if user:
        user.name = name
        user.email = email
        user.phone = mobile_number
        user.mobile_number = mobile_number
        user.is_mobile_verified = False
        user.sms_opt_in = bool(data.get("sms_opt_in", False))
        user.is_active = False
        user.set_password(password)
    else:
        user = User(
            name=name,
            email=email,
            phone=mobile_number,
            mobile_number=mobile_number,
            is_mobile_verified=False,
            sms_opt_in=bool(data.get("sms_opt_in", False)),
            is_active=False,
            role="customer",
            loyalty_points=100,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        db.session.add(
            Notification(
                user_id=user.id,
                title="Welcome to VELORA!",
                message="You received 100 bonus loyalty points once your mobile is verified.",
                link="/account",
            )
        )
    db.session.commit()

    try:
        otp_info = issue_otp(mobile_number=mobile_number, purpose="register", user_id=user.id)
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify(
        {
            "message": "OTP sent to your registered mobile number. Verify OTP to activate your account.",
            "requires_otp": True,
            "user": user.to_dict(),
            "otp_dispatch": otp_info,
        }
    ), 201


@auth_bp.route("/api/auth/register/verify-otp", methods=["POST"])
def api_verify_registration_otp():
    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    otp_code = data.get("otp") or data.get("otp_code") or ""

    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
        verify_otp(mobile_number=mobile_number, otp_code=otp_code, purpose="register")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if not user:
        return jsonify({"error": "Registered account not found."}), 404

    user.is_mobile_verified = True
    user.is_active = True
    db.session.commit()
    _establish_user_session(user)

    dispatch_notification_event(
        user_id=user.id,
        event_type="account_registered",
        category="account",
        context={"loyalty_points": user.loyalty_points or 100},
        link="/account",
        channels=("in_app", "email"),
        idempotency_key=f"acct_reg:{user.id}",
    )

    return jsonify(
        {
            "message": "Mobile verified and account activated successfully.",
            "user": user.to_dict(),
        }
    ), 200


@auth_bp.route("/api/auth/otp/request", methods=["POST"])
def api_request_otp():
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("otp_request", ip, limit=12, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many OTP requests. Please wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    purpose = (data.get("purpose") or "login").strip().lower()
    if purpose not in ("login", "register"):
        purpose = "login"

    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if purpose == "login" and (not user or not user.is_active):
        return jsonify(
            {
                "message": "If an active account is registered with this mobile number, an OTP has been sent.",
                "otp_dispatch": {
                    "mobile_number": mobile_number,
                    "masked_mobile": mask_mobile(mobile_number),
                    "sms_notice": "If an active account exists for this number, an OTP has been dispatched.",
                    "resend_cooldown_seconds": 30,
                },
            }
        ), 200

    try:
        otp_info = issue_otp(
            mobile_number=mobile_number,
            purpose=purpose,
            user_id=user.id if user else None,
            is_resend=False,
        )
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "OTP generated.", "otp_dispatch": otp_info}), 200


@auth_bp.route("/api/auth/otp/resend", methods=["POST"])
def api_resend_otp():
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("otp_resend", ip, limit=10, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many OTP resend attempts. Please wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    purpose = (data.get("purpose") or "login").strip().lower()
    if purpose not in ("login", "register"):
        purpose = "login"

    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if not user or not user.is_active:
        return jsonify(
            {
                "message": "If an active account is registered with this mobile number, an OTP has been resent.",
                "otp_dispatch": {
                    "mobile_number": mobile_number,
                    "masked_mobile": mask_mobile(mobile_number),
                    "sms_notice": "If an active account exists for this number, an OTP has been dispatched.",
                    "resend_cooldown_seconds": 30,
                },
            }
        ), 200

    try:
        otp_info = issue_otp(
            mobile_number=mobile_number,
            purpose=purpose,
            user_id=user.id,
            is_resend=True,
        )
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "OTP resent successfully.", "otp_dispatch": otp_info}), 200


@auth_bp.route("/api/auth/otp/login", methods=["POST"])
def api_otp_login():
    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    otp_code = data.get("otp") or data.get("otp_code") or ""

    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
        verify_otp(mobile_number=mobile_number, otp_code=otp_code, purpose="login")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if not user:
        return jsonify({"error": "Account not found."}), 404

    user.is_mobile_verified = True
    user.is_active = True
    db.session.commit()
    _establish_user_session(user)

    return jsonify({"message": "Signed in with mobile OTP.", "user": user.to_dict()}), 200


@auth_bp.route("/api/login", methods=["POST"])
def api_login():
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("login", ip, limit=15, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many login attempts. Please wait {retry_after}s before trying again."}), 429

    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid email or password."}), 401

    if not user.is_active:
        return jsonify(
            {
                "error": "Please verify your mobile number via OTP to activate your account.",
                "requires_otp": True,
                "mobile_number": user.mobile_number or "",
            }
        ), 403

    _establish_user_session(user)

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
    recent_sms = (
        SmsLog.query.filter_by(user_id=user.id)
        .order_by(SmsLog.created_at.desc())
        .limit(10)
        .all()
    )
    return jsonify(
        {
            "user": user.to_dict(include_stats=True),
            "sms_logs": [s.to_dict() for s in recent_sms],
        }
    ), 200


@auth_bp.route("/api/account/profile", methods=["PUT"])
@login_required
def api_update_account_profile():
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    if "name" in data:
        new_name = (data.get("name") or "").strip()
        if len(new_name) < 2:
            return jsonify({"error": "Full name must be at least 2 characters."}), 400
        user.name = new_name

    if "sms_opt_in" in data:
        user.sms_opt_in = bool(data.get("sms_opt_in"))

    db.session.commit()
    return jsonify({"message": "Profile preferences updated.", "user": user.to_dict(include_stats=True)}), 200


@auth_bp.route("/api/account/password", methods=["POST"])
@login_required
def api_change_password():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    current_pw = data.get("current_password") or ""
    new_pw = data.get("new_password") or ""
    confirm_pw = data.get("confirm_password")

    if not current_pw or not user.check_password(current_pw):
        return jsonify({"error": "Current password is incorrect."}), 401
    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters long."}), 400
    if confirm_pw is not None and new_pw != confirm_pw:
        return jsonify({"error": "New passwords do not match."}), 400

    user.set_password(new_pw)
    db.session.commit()
    import time as _t

    dispatch_notification_event(
        user_id=user.id,
        event_type="password_changed",
        category="account",
        link="/account",
        channels=("in_app", "email"),
        idempotency_key=f"pw_chg:{user.id}:{int(_t.time() * 1000)}",
    )
    return jsonify({"message": "Password updated successfully."}), 200


@auth_bp.route("/api/account/mobile/verify", methods=["POST"])
@login_required
def api_verify_account_mobile():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "verify").strip().lower()
    target_mobile = user.mobile_number or data.get("mobile_number") or ""
    if not target_mobile:
        return jsonify({"error": "Please link an Indian mobile number first."}), 400

    try:
        mobile_number = normalize_indian_mobile(target_mobile)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    if action == "request":
        conflict = User.query.filter(
            User.id != user.id,
            or_(User.mobile_number == mobile_number, User.phone == mobile_number),
            User.is_active.is_(True),
        ).first()
        if conflict:
            return jsonify({"error": "This mobile number is already linked to another account."}), 409
        if user.mobile_number != mobile_number:
            user.mobile_number = mobile_number
            user.phone = mobile_number
            user.is_mobile_verified = False
            db.session.commit()
        try:
            otp_info = issue_otp(mobile_number=mobile_number, purpose="register", user_id=user.id)
        except OtpError as err:
            return jsonify({"error": err.message}), err.status_code
        return jsonify({"message": "OTP sent to your registered mobile number.", "otp_dispatch": otp_info}), 200

    otp_code = data.get("otp") or data.get("otp_code") or ""
    try:
        verify_otp(mobile_number=mobile_number, otp_code=otp_code, purpose="register")
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    user.mobile_number = mobile_number
    user.phone = mobile_number
    user.is_mobile_verified = True
    db.session.commit()
    dispatch_notification_event(
        user_id=user.id,
        event_type="mobile_verified",
        category="account",
        context={"masked_mobile": mask_mobile(mobile_number)},
        link="/account",
        channels=("in_app", "email"),
        idempotency_key=f"mob_ver:{user.id}:{mobile_number}",
    )
    return jsonify({"message": "Mobile number verified.", "user": user.to_dict()}), 200


@auth_bp.route("/api/auth/password/reset-request", methods=["POST"])
def api_password_reset_request():
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("pw_reset_req", ip, limit=8, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many password reset requests. Please wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if not user or not user.is_active:
        return jsonify(
            {
                "message": "If an active account is registered with this mobile number, a reset OTP has been dispatched.",
                "otp_dispatch": {
                    "mobile_number": mobile_number,
                    "masked_mobile": mask_mobile(mobile_number),
                    "sms_notice": "If an active account exists for this number, a password reset OTP has been sent.",
                    "resend_cooldown_seconds": 30,
                },
            }
        ), 200

    try:
        otp_info = issue_otp(
            mobile_number=mobile_number,
            purpose="reset",
            user_id=user.id,
            is_resend=False,
        )
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify(
        {
            "message": "If an active account is registered with this mobile number, a reset OTP has been dispatched.",
            "otp_dispatch": otp_info,
        }
    ), 200


@auth_bp.route("/api/auth/password/reset-confirm", methods=["POST"])
def api_password_reset_confirm():
    ip = get_client_ip()
    allowed, retry_after = check_rate_limit("pw_reset_confirm", ip, limit=12, window_seconds=600)
    if not allowed:
        return jsonify({"error": f"Too many password reset verification attempts. Wait {retry_after}s."}), 429

    data = request.get_json(silent=True) or {}
    raw_mobile = data.get("mobile_number") or data.get("phone") or ""
    otp_code = data.get("otp") or data.get("otp_code") or ""
    new_pw = data.get("new_password") or ""
    confirm_pw = data.get("confirm_password")

    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters long."}), 400
    if confirm_pw is not None and new_pw != confirm_pw:
        return jsonify({"error": "New passwords do not match."}), 400

    try:
        mobile_number = normalize_indian_mobile(raw_mobile)
        verify_otp(mobile_number=mobile_number, otp_code=otp_code, purpose="reset")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    except OtpError as err:
        return jsonify({"error": err.message}), err.status_code

    user = User.query.filter_by(mobile_number=mobile_number).first()
    if not user or not user.is_active:
        return jsonify({"error": "Unable to reset password for this account."}), 400

    user.set_password(new_pw)
    db.session.commit()
    import time as _t

    dispatch_notification_event(
        user_id=user.id,
        event_type="password_reset_completed",
        category="account",
        link="/login",
        channels=("in_app", "email"),
        idempotency_key=f"pw_rst:{user.id}:{int(_t.time() * 1000)}",
    )
    return jsonify({"message": "Password reset successfully. You may now sign in with your new password."}), 200
