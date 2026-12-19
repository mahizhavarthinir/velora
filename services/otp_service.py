"""Secure hashed OTP generation, verification, rate-limiting & order SMS hooks."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from flask import current_app
from database import db
from models.extras import OtpVerification
from services.sms_service import normalize_indian_mobile, send_transactional_sms


class OtpError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _hash_otp(otp_code: str, mobile_number: str) -> str:
    secret = (current_app.config.get("SECRET_KEY") or "velora-otp-secret").encode("utf-8")
    payload = f"{mobile_number}:{otp_code}".encode("utf-8")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def issue_otp(
    *,
    mobile_number: str,
    purpose: str = "login",
    user_id: int | None = None,
    is_resend: bool = False,
) -> dict:
    """Create a hashed OTP record with resend cooldown/rate-limits and send via SMS."""
    normalized = normalize_indian_mobile(mobile_number)
    now = _utc_now()
    cooldown = int(current_app.config.get("OTP_RESEND_COOLDOWN_SECONDS", 30))
    max_resends = int(current_app.config.get("OTP_MAX_RESENDS_PER_WINDOW", 5))
    expiry_mins = int(current_app.config.get("OTP_EXPIRY_MINUTES", 10))

    latest = (
        OtpVerification.query.filter_by(mobile_number=normalized, purpose=purpose)
        .order_by(OtpVerification.created_at.desc())
        .first()
    )
    resend_count = 0
    if latest and latest.verified_at is None:
        last_sent = _as_aware(latest.last_sent_at)
        elapsed = (now - last_sent).total_seconds()
        if elapsed < cooldown and is_resend:
            wait_sec = max(1, int(cooldown - elapsed))
            raise OtpError(
                f"Please wait {wait_sec}s before requesting another OTP.",
                429,
            )
        window_elapsed = (now - _as_aware(latest.created_at)).total_seconds()
        if window_elapsed < 3600:
            resend_count = latest.resend_count + (1 if is_resend else 0)
            if resend_count > max_resends:
                raise OtpError(
                    "Maximum OTP resend limit reached. Please try again after 1 hour.",
                    429,
                )

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = _hash_otp(otp_code, normalized)

    record = OtpVerification(
        user_id=user_id,
        mobile_number=normalized,
        purpose=purpose,
        otp_hash=otp_hash,
        expires_at=now + timedelta(minutes=expiry_mins),
        attempts=0,
        resend_count=resend_count,
        last_sent_at=now,
    )
    db.session.add(record)
    db.session.flush()

    action_labels = {
        "register": "account verification",
        "login": "sign in",
        "reset": "password reset",
    }
    action_label = action_labels.get(purpose, "account verification")
    sms_body = (
        f"Your VELORA OTP for {action_label} is {otp_code}. "
        f"Valid for {expiry_mins} minutes. Do not share this code with anyone."
    )
    sms_res = send_transactional_sms(
        mobile_number=normalized,
        event_type=f"otp_{purpose}",
        message_body=sms_body,
        variables={"var1": otp_code, "var2": str(expiry_mins)},
        user_id=user_id,
        commit=True,
    )

    response_payload = {
        "mobile_number": normalized,
        "masked_mobile": sms_res.get("masked_mobile", normalized),
        "expires_in_minutes": expiry_mins,
        "resend_cooldown_seconds": cooldown,
        "sms_status": sms_res["status"],
        "sms_mode": sms_res["mode"],
        "delivered_via_carrier": sms_res["delivered_via_carrier"],
        "sms_notice": sms_res["notice"],
    }
    # Only expose dev OTP preview in explicit non-carrier development/testing mode
    if not sms_res["delivered_via_carrier"]:
        response_payload["dev_test_otp"] = otp_code

    return response_payload


def verify_otp(*, mobile_number: str, otp_code: str, purpose: str) -> OtpVerification:
    """Verify submitted OTP against latest active hashed record using constant-time digest match."""
    normalized = normalize_indian_mobile(mobile_number)
    code_clean = re_digits(otp_code)
    if len(code_clean) != 6:
        raise OtpError("Please enter the 6-digit OTP.", 400)

    record = (
        OtpVerification.query.filter_by(mobile_number=normalized, purpose=purpose)
        .filter(OtpVerification.verified_at.is_(None))
        .order_by(OtpVerification.created_at.desc())
        .first()
    )
    if not record:
        raise OtpError("No active OTP found for this mobile number. Please request a new OTP.", 400)

    now = _utc_now()
    if _as_aware(record.expires_at) <= now:
        raise OtpError("This OTP has expired. Please request a new OTP.", 400)

    if record.attempts >= 5:
        raise OtpError("Too many incorrect OTP attempts. Please request a new OTP.", 429)

    candidate_hash = _hash_otp(code_clean, normalized)
    if not hmac.compare_digest(candidate_hash, record.otp_hash):
        record.attempts += 1
        db.session.commit()
        remaining = max(0, 5 - record.attempts)
        raise OtpError(f"Incorrect OTP. {remaining} attempt(s) remaining.", 400)

    record.verified_at = now
    db.session.commit()
    return record


def re_digits(raw: str) -> str:
    return "".join(ch for ch in str(raw or "") if ch.isdigit())


def notify_order_sms_event(order, event_type: str, extra_note: str = "") -> dict | None:
    """Send DLT-formatted transactional SMS ONLY to verified registered customer mobile with consent."""
    user = getattr(order, "user", None) if order else None
    if not user or not bool(user.is_mobile_verified) or not user.mobile_number:
        current_app.logger.info(
            "Skipped order SMS event=%s order_id=%s: customer mobile missing or unverified.",
            event_type,
            getattr(order, "id", None),
        )
        return {"skipped": True, "reason": "unverified_or_missing_registered_mobile"}

    if not bool(getattr(user, "sms_opt_in", False)):
        current_app.logger.info(
            "Skipped order SMS event=%s user_id=%s: customer has not opted in to SMS notifications.",
            event_type,
            user.id,
        )
        return {"skipped": True, "reason": "sms_opt_out"}

    try:
        normalized = normalize_indian_mobile(user.mobile_number)
    except ValueError:
        return {"skipped": True, "reason": "invalid_registered_mobile"}

    amt = f"Rs.{float(order.total_amount):,.0f}"
    templates = {
        "order_confirmed": f"VELORA: Order {order.order_number} for {amt} is confirmed. Est. delivery: {order.estimated_delivery}. Track at /orders.",
        "payment_confirmed": f"VELORA: Payment of {amt} ({order.payment_method}) received for Order {order.order_number}. Thank you for shopping!",
        "payment_failed": f"VELORA: Payment of {amt} failed for Order {order.order_number}. No money was captured; retry from /orders. {extra_note}".strip(),
        "order_processing": f"VELORA: Your Order {order.order_number} is being packed and prepared for dispatch.",
        "order_shipped": f"VELORA: Good news! Order {order.order_number} has been shipped and is on its way.",
        "out_for_delivery": f"VELORA: Order {order.order_number} is Out for Delivery today ({order.delivery_slot}). Keep your phone handy!",
        "order_delivered": f"VELORA: Order {order.order_number} has been delivered. Enjoy your purchase!",
        "order_cancelled": f"VELORA: Order {order.order_number} ({amt}) has been cancelled. {extra_note}".strip(),
        "refund_update": f"VELORA: Refund/Return update for Order {order.order_number}: {extra_note}".strip(),
    }
    msg = templates.get(
        event_type,
        f"VELORA: Update for Order {order.order_number}: {extra_note or order.status}.",
    )
    idemp_key = f"order:{order.id}:{event_type}:{extra_note[:40]}" if order and order.id else None
    return send_transactional_sms(
        mobile_number=normalized,
        event_type=event_type,
        message_body=msg,
        variables={"var1": order.order_number, "var2": amt},
        user_id=order.user_id,
        order_id=order.id,
        idempotency_key=idemp_key,
        commit=True,
    )
