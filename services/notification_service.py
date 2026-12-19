"""Phase 10H Transactional Outbox Notification Service (In-App, Email, MSG91 SMS, Preferences & Templates)."""
from collections import defaultdict
from email.message import EmailMessage
import json
import smtplib
import threading
from datetime import datetime, timezone
from flask import current_app
from database import db
from models.extras import Notification, SmsLog
from models.notifications import (
    NotificationOutbox,
    NotificationPreference,
    NotificationTemplate,
)
from models.user import User

DEFAULT_TEMPLATES = [
    {
        "event_type": "account_registered",
        "category": "account",
        "title_template": "Welcome to VELORA, {name}!",
        "in_app_template": "Your customer account is active with {loyalty_points} loyalty points.",
        "email_subject_template": "Welcome to VELORA Commerce, {name}",
        "email_body_template": "Hello {name},\n\nWelcome to VELORA! Your account is active.\nExplore curated essentials at /shop.",
        "sms_template": "VELORA: Welcome {name}! Your account is active.",
        "is_promotional": False,
    },
    {
        "event_type": "password_reset_completed",
        "category": "account",
        "title_template": "Password Reset Completed",
        "in_app_template": "Your VELORA account password was reset successfully. If this was not you, contact support immediately.",
        "email_subject_template": "Security Alert: VELORA Password Reset Confirmed",
        "email_body_template": "Hello {name},\n\nYour account password reset has been completed.\nIf you did not perform this change, please contact VELORA support immediately.",
        "sms_template": "VELORA Security: Your account password was reset successfully.",
        "is_promotional": False,
    },
    {
        "event_type": "password_changed",
        "category": "account",
        "title_template": "Password Updated",
        "in_app_template": "Your account password was changed successfully from My Account.",
        "email_subject_template": "Security Alert: VELORA Password Updated",
        "email_body_template": "Hello {name},\n\nYour VELORA password was changed cleanly.",
        "sms_template": "VELORA Security: Your account password was updated.",
        "is_promotional": False,
    },
    {
        "event_type": "mobile_verified",
        "category": "account",
        "title_template": "Mobile Number Verified",
        "in_app_template": "Your registered Indian mobile number ({masked_mobile}) has been verified.",
        "email_subject_template": "VELORA Mobile Verification Confirmed",
        "email_body_template": "Hello {name},\n\nYour mobile number {masked_mobile} is now OTP verified.",
        "sms_template": "VELORA: Mobile {masked_mobile} verified successfully.",
        "is_promotional": False,
    },
    {
        "event_type": "order_confirmed",
        "category": "order",
        "title_template": "Order {order_number} Confirmed",
        "in_app_template": "Thank you for your order of {amount}. Estimated delivery: {estimated_delivery}.",
        "email_subject_template": "Order Confirmed: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour order {order_number} for {amount} has been confirmed.\nTrack status at /orders.",
        "sms_template": "VELORA: Order {order_number} for {amount} confirmed.",
        "is_promotional": False,
    },
    {
        "event_type": "payment_confirmed",
        "category": "payment",
        "title_template": "Payment Received ({order_number})",
        "in_app_template": "Payment of {amount} via {payment_method} verified cleanly for {order_number}.",
        "email_subject_template": "Payment Confirmed for Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nWe received your payment of {amount} via {payment_method} for order {order_number}.",
        "sms_template": "VELORA: Payment {amount} received for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "payment_failed",
        "category": "payment",
        "title_template": "Payment Failed ({order_number})",
        "in_app_template": "Payment of {amount} could not be captured for {order_number}. No money was charged; you can retry from Orders.",
        "email_subject_template": "Payment Failed for Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nPayment of {amount} for order {order_number} failed ({note}). No money was captured.",
        "sms_template": "VELORA: Payment failed for {order_number}. Retry at /orders.",
        "is_promotional": False,
    },
    {
        "event_type": "payment_pending",
        "category": "payment",
        "title_template": "Payment Awaiting Confirmation ({order_number})",
        "in_app_template": "Order {order_number} ({amount}) is awaiting payment completion.",
        "email_subject_template": "Payment Pending for Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour order {order_number} for {amount} is currently awaiting payment confirmation.",
        "sms_template": "VELORA: Order {order_number} is awaiting payment confirmation.",
        "is_promotional": False,
    },
    {
        "event_type": "order_processing",
        "category": "order",
        "title_template": "Order {order_number} Processing",
        "in_app_template": "Your order {order_number} is being packed and prepared for dispatch.",
        "email_subject_template": "Order {order_number} is Being Prepared — VELORA",
        "email_body_template": "Hello {name},\n\nWe are packing order {order_number} cleanly.",
        "sms_template": "VELORA: Order {order_number} is being packed for dispatch.",
        "is_promotional": False,
    },
    {
        "event_type": "order_shipped",
        "category": "order",
        "title_template": "Order {order_number} Shipped",
        "in_app_template": "Order {order_number} has been dispatched and is on its way.",
        "email_subject_template": "Order {order_number} Shipped — VELORA",
        "email_body_template": "Hello {name},\n\nOrder {order_number} has left our warehouse. Track progress at /orders.",
        "sms_template": "VELORA: Order {order_number} has shipped.",
        "is_promotional": False,
    },
    {
        "event_type": "out_for_delivery",
        "category": "order",
        "title_template": "Out for Delivery ({order_number})",
        "in_app_template": "Order {order_number} is out for delivery today ({delivery_slot}).",
        "email_subject_template": "Out for Delivery: Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nOrder {order_number} is out for delivery ({delivery_slot}).",
        "sms_template": "VELORA: Order {order_number} is out for delivery today.",
        "is_promotional": False,
    },
    {
        "event_type": "order_delivered",
        "category": "order",
        "title_template": "Order {order_number} Delivered",
        "in_app_template": "Order {order_number} has been delivered. Download your GST invoice anytime from Orders.",
        "email_subject_template": "Delivered: Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nOrder {order_number} has been delivered. Thank you for shopping with VELORA!",
        "sms_template": "VELORA: Order {order_number} delivered.",
        "is_promotional": False,
    },
    {
        "event_type": "cancellation_requested",
        "category": "order",
        "title_template": "Cancellation Request Received ({order_number})",
        "in_app_template": "Your cancellation request for {order_number} is pending admin review.",
        "email_subject_template": "Cancellation Request Under Review: {order_number}",
        "email_body_template": "Hello {name},\n\nWe received your cancellation request for {order_number}. Our team is verifying dispatch status.",
        "sms_template": "VELORA: Cancellation request received for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "order_cancelled",
        "category": "order",
        "title_template": "Order {order_number} Cancelled",
        "in_app_template": "Cancellation accepted for {order_number}. {note}",
        "email_subject_template": "Cancellation Confirmed: Order {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nOrder {order_number} cancellation is confirmed. {note}",
        "sms_template": "VELORA: Order {order_number} cancelled. {note}",
        "is_promotional": False,
    },
    {
        "event_type": "cancellation_rejected",
        "category": "order",
        "title_template": "Cancellation Declined ({order_number})",
        "in_app_template": "Cancellation request for {order_number} was declined: {note}",
        "email_subject_template": "Cancellation Request Update: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour cancellation request for {order_number} could not be approved: {note}",
        "sms_template": "VELORA: Cancellation declined for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "return_requested",
        "category": "return",
        "title_template": "Return Request Received ({order_number})",
        "in_app_template": "Your return request for {order_number} was submitted for policy verification.",
        "email_subject_template": "Return Request Received: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nWe received return request #{return_id} for order {order_number}. Status: Requested.",
        "sms_template": "VELORA: Return request #{return_id} received for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "return_approved",
        "category": "return",
        "title_template": "Return Approved ({order_number})",
        "in_app_template": "Return #{return_id} for {order_number} is Approved. Pickup status: {pickup_status}.",
        "email_subject_template": "Return Approved: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour return #{return_id} for {order_number} is approved. Pickup status: {pickup_status}.",
        "sms_template": "VELORA: Return #{return_id} for {order_number} approved.",
        "is_promotional": False,
    },
    {
        "event_type": "return_rejected",
        "category": "return",
        "title_template": "Return Declined ({order_number})",
        "in_app_template": "Return #{return_id} for {order_number} was declined: {note}",
        "email_subject_template": "Return Request Declined: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour return #{return_id} for {order_number} was rejected: {note}",
        "sms_template": "VELORA: Return #{return_id} declined.",
        "is_promotional": False,
    },
    {
        "event_type": "pickup_updated",
        "category": "return",
        "title_template": "Return Pickup Update ({order_number})",
        "in_app_template": "Return #{return_id} pickup status: {pickup_status}. {note}",
        "email_subject_template": "Return Pickup Status Update: {order_number}",
        "email_body_template": "Hello {name},\n\nReturn #{return_id} status is now {status} (Pickup: {pickup_status}).",
        "sms_template": "VELORA: Return #{return_id} status {status}.",
        "is_promotional": False,
    },
    {
        "event_type": "return_inspected",
        "category": "return",
        "title_template": "Return Inspection Completed ({order_number})",
        "in_app_template": "Warehouse inspection for return #{return_id} finished ({disposition}).",
        "email_subject_template": "Return Inspection Completed: {order_number}",
        "email_body_template": "Hello {name},\n\nReturn #{return_id} inspection completed ({disposition}). {note}",
        "sms_template": "VELORA: Return #{return_id} inspected ({disposition}).",
        "is_promotional": False,
    },
    {
        "event_type": "refund_initiated",
        "category": "refund",
        "title_template": "Refund Initiated ({order_number})",
        "in_app_template": "Refund of {amount} initiated for {order_number}. Mode: {refund_mode}.",
        "email_subject_template": "Refund Initiated: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nWe initiated a refund of {amount} ({refund_mode}) for order {order_number}.",
        "sms_template": "VELORA: Refund of {amount} initiated for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "refund_processed",
        "category": "refund",
        "title_template": "Refund Completed ({order_number})",
        "in_app_template": "Refund of {amount} completed via {refund_mode} (Ref: {ref_code}).",
        "email_subject_template": "Refund Completed: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour refund of {amount} via {refund_mode} (Ref: {ref_code}) has been processed.",
        "sms_template": "VELORA: Refund {amount} processed for {order_number} (Ref: {ref_code}).",
        "is_promotional": False,
    },
    {
        "event_type": "refund_pending",
        "category": "refund",
        "title_template": "Manual Refund Pending ({order_number})",
        "in_app_template": "Manual COD refund of {amount} for {order_number} is pending payout confirmation.",
        "email_subject_template": "Manual COD Refund Pending: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nYour manual COD refund of {amount} for {order_number} is pending payout transfer.",
        "sms_template": "VELORA: Manual refund {amount} pending for {order_number}.",
        "is_promotional": False,
    },
    {
        "event_type": "refund_failed",
        "category": "refund",
        "title_template": "Refund Attempt Failed ({order_number})",
        "in_app_template": "Refund of {amount} for {order_number} failed at payment gateway ({note}). Admin review queued.",
        "email_subject_template": "Refund Failed Alert: {order_number} — VELORA",
        "email_body_template": "Hello {name},\n\nRefund of {amount} for {order_number} could not complete automatically: {note}.",
        "sms_template": "VELORA: Refund of {amount} for {order_number} failed; support reviewing.",
        "is_promotional": False,
    },
    {
        "event_type": "promo_campaign",
        "category": "promo",
        "title_template": "{promo_title}",
        "in_app_template": "{promo_message}",
        "email_subject_template": "{promo_title} — VELORA Offers",
        "email_body_template": "Hello {name},\n\n{promo_message}\nTo opt out anytime, visit /notifications or /account.",
        "sms_template": "VELORA Offer: {promo_message}",
        "is_promotional": True,
    },
]

_SENSITIVE_KEY_WORDS = ("otp", "password", "secret", "token", "cvv", "pin_hash", "auth_key")


def mask_email(email: str | None) -> str:
    raw = str(email or "").strip()
    if "@" not in raw:
        return ""
    local, dom = raw.split("@", 1)
    if len(local) <= 1:
        masked_local = "*"
    else:
        masked_local = f"{local[0]}***"
    return f"{masked_local}@{dom}"


def _sanitize_context(context: dict | None) -> dict:
    clean = defaultdict(str)
    for k, v in (context or {}).items():
        kl = str(k).lower()
        if any(bad in kl for bad in _SENSITIVE_KEY_WORDS):
            continue
        clean[str(k)] = "" if v is None else str(v)
    return clean


def _render_tpl(tpl: str, ctx: dict) -> str:
    safe_ctx = defaultdict(str, ctx or {})
    try:
        return (tpl or "").format_map(safe_ctx)
    except Exception:
        return tpl or ""


def seed_default_notification_templates() -> None:
    """Idempotently seed default notification templates without overwriting admin customizations."""
    existing = {t.event_type for t in NotificationTemplate.query.all()}
    added = False
    for row in DEFAULT_TEMPLATES:
        if row["event_type"] not in existing:
            db.session.add(NotificationTemplate(**row, version=1, is_active=True))
            added = True
    if added:
        db.session.commit()


def get_or_create_preferences(user_id: int) -> NotificationPreference:
    """Fetch user notification preferences, creating strict privacy-safe defaults on first access."""
    pref = NotificationPreference.query.filter_by(user_id=user_id).first()
    user = db.session.get(User, user_id)
    if not pref:
        pref = NotificationPreference(
            user_id=user_id,
            order_delivery_updates=True,
            payment_updates=True,
            returns_refunds=True,
            promotional_messages=False,  # Strict explicit opt-in default
            in_app_enabled=True,
            email_enabled=True,
            sms_transactional_enabled=bool(getattr(user, "sms_opt_in", False)) if user else False,
            promotional_sms_opt_in=False,  # Never inherited from transactional sms_opt_in
            promotional_email_opt_in=False,
        )
        db.session.add(pref)
        db.session.commit()
    return pref


def update_user_preferences(user_id: int, payload: dict) -> NotificationPreference:
    """Update notification preferences while keeping promotional consent strictly isolated."""
    pref = get_or_create_preferences(user_id)
    user = db.session.get(User, user_id)

    for bool_field in (
        "order_delivery_updates",
        "payment_updates",
        "returns_refunds",
        "in_app_enabled",
        "email_enabled",
        "sms_transactional_enabled",
    ):
        if bool_field in payload:
            setattr(pref, bool_field, bool(payload[bool_field]))

    # Keep transactional sms_opt_in synchronized without enabling promotional messages
    if "sms_transactional_enabled" in payload and user:
        user.sms_opt_in = bool(payload["sms_transactional_enabled"])
    elif "sms_opt_in" in payload:
        pref.sms_transactional_enabled = bool(payload["sms_opt_in"])
        if user:
            user.sms_opt_in = bool(payload["sms_opt_in"])

    if "promotional_messages" in payload:
        promo_on = bool(payload["promotional_messages"])
        pref.promotional_messages = promo_on
        if not promo_on:
            pref.promotional_sms_opt_in = False
            pref.promotional_email_opt_in = False

    if "promotional_sms_opt_in" in payload:
        pref.promotional_sms_opt_in = bool(payload["promotional_sms_opt_in"]) and bool(
            pref.promotional_messages
        )
    if "promotional_email_opt_in" in payload:
        pref.promotional_email_opt_in = bool(payload["promotional_email_opt_in"]) and bool(
            pref.promotional_messages
        )

    db.session.commit()
    return pref


def get_email_readiness() -> dict:
    provider = (current_app.config.get("EMAIL_PROVIDER") or "development").strip().lower()
    smtp_host = (current_app.config.get("SMTP_HOST") or "").strip()
    smtp_port = int(current_app.config.get("SMTP_PORT") or 587)
    has_creds = bool(smtp_host)
    return {
        "provider": provider,
        "smtp_configured": provider == "smtp" and has_creds,
        "smtp_host": smtp_host if provider == "smtp" else "",
        "smtp_port": smtp_port,
        "from_address": current_app.config.get("EMAIL_FROM_ADDRESS", "no-reply@velora.local"),
        "production_ready": provider == "smtp" and has_creds,
    }


def _send_email_via_smtp(*, recipient_email: str, subject: str, body_text: str) -> tuple[str, str, str | None]:
    """Dispatch email via configured SMTP or record honest local/unavailable outcome."""
    readiness = get_email_readiness()
    if not readiness["smtp_configured"]:
        if readiness["provider"] == "development":
            return (
                "logged_dev",
                "Email logged locally in development mode (SMTP not configured); NOT delivered.",
                "SMTP email provider not configured.",
            )
        return (
            "provider_unavailable",
            "EMAIL_PROVIDER=smtp configured without SMTP_HOST.",
            "SMTP_HOST missing; email cannot be sent.",
        )

    msg = EmailMessage()
    from_name = current_app.config.get("EMAIL_FROM_NAME", "VELORA Commerce")
    from_addr = readiness["from_address"]
    msg["From"] = f"{from_name} <{from_addr}>"
    msg["To"] = recipient_email
    msg["Subject"] = subject[:180]
    msg.set_content(body_text or "")

    host = readiness["smtp_host"]
    port = readiness["smtp_port"]
    username = (current_app.config.get("SMTP_USERNAME") or "").strip()
    password = (current_app.config.get("SMTP_PASSWORD") or "").strip()
    use_tls = bool(current_app.config.get("SMTP_USE_TLS", True))

    try:
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            if use_tls:
                smtp.starttls()
            if username and password:
                smtp.login(username, password)
            smtp.send_message(msg)
        return (
            "sent",
            f"Submitted to SMTP server {host}:{port} (delivery depends on recipient server).",
            None,
        )
    except Exception as exc:
        err_msg = f"SMTP dispatch failed: {type(exc).__name__}: {exc}"[:280]
        return ("failed", err_msg, err_msg)


def _category_allowed(pref: NotificationPreference, category: str, is_promotional: bool) -> tuple[bool, str]:
    cat = (category or "general").strip().lower()
    if is_promotional or cat == "promo":
        if not bool(pref.promotional_messages):
            return False, "Customer opted out of promotional messages."
        return True, ""
    if cat == "account":
        return True, ""
    if cat == "order":
        return bool(pref.order_delivery_updates), "Customer disabled order/delivery notifications."
    if cat == "payment":
        return bool(pref.payment_updates), "Customer disabled payment notifications."
    if cat in ("return", "refund"):
        return bool(pref.returns_refunds), "Customer disabled return/refund notifications."
    return True, ""


def _resolve_template(event_type: str, category: str, is_promotional: bool) -> NotificationTemplate:
    row = NotificationTemplate.query.filter_by(event_type=event_type, is_active=True).first()
    if row:
        return row
    for item in DEFAULT_TEMPLATES:
        if item["event_type"] == event_type:
            return NotificationTemplate(**item, version=1, is_active=True)
    return NotificationTemplate(
        event_type=event_type,
        category=category,
        version=1,
        title_template="{title}",
        in_app_template="{message}",
        email_subject_template="{title} — VELORA",
        email_body_template="{message}",
        sms_template="VELORA: {message}",
        is_promotional=is_promotional,
        is_active=True,
    )


def process_outbox_entry(outbox_id: int) -> NotificationOutbox | None:
    """Process one queued NotificationOutbox row cleanly without mutating business tables."""
    entry = db.session.get(NotificationOutbox, outbox_id)
    if not entry:
        return None
    if entry.status in ("delivered", "in_app_created", "sent", "skipped_opt_out"):
        return entry

    user = db.session.get(User, entry.user_id) if entry.user_id else None
    payload = {}
    if entry.payload_json:
        try:
            payload = json.loads(entry.payload_json)
        except Exception:
            payload = {}

    if entry.channel == "email":
        if not user or not user.email:
            entry.status = "failed"
            entry.failure_reason = "Customer email address missing."
            db.session.commit()
            return entry
        status, resp_msg, err_msg = _send_email_via_smtp(
            recipient_email=user.email,
            subject=entry.subject or "VELORA Notification",
            body_text=payload.get("email_body") or payload.get("message") or "",
        )
        entry.provider_name = current_app.config.get("EMAIL_PROVIDER", "development")
        entry.status = status
        entry.provider_response = resp_msg[:290] if resp_msg else None
        entry.failure_reason = err_msg[:290] if err_msg else None
        entry.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return entry

    if entry.channel == "sms":
        from services.sms_service import mask_mobile, normalize_indian_mobile, send_transactional_sms

        if entry.is_promotional:
            pref = get_or_create_preferences(entry.user_id) if entry.user_id else None
            if not pref or not (pref.promotional_messages and pref.promotional_sms_opt_in):
                entry.status = "skipped_opt_out"
                entry.failure_reason = "Promotional SMS consent not granted."
                db.session.commit()
                return entry

        if not user or not user.mobile_number or not bool(user.is_mobile_verified):
            entry.status = "failed"
            entry.failure_reason = "Verified registered Indian mobile number unavailable."
            db.session.commit()
            return entry
        try:
            mobile = normalize_indian_mobile(user.mobile_number)
        except ValueError as exc:
            entry.status = "failed"
            entry.failure_reason = str(exc)[:280]
            db.session.commit()
            return entry

        sms_res = send_transactional_sms(
            mobile_number=mobile,
            event_type=entry.event_type,
            message_body=payload.get("sms_body") or payload.get("message") or entry.subject or "",
            user_id=entry.user_id,
            order_id=entry.order_id,
            idempotency_key=f"outbox-sms-{entry.idempotency_key}" if entry.retry_count == 0 else None,
            commit=True,
        )
        sms_status = sms_res.get("status", "failed")
        entry.sms_log_id = sms_res.get("log_id") or entry.sms_log_id
        entry.recipient_masked = mask_mobile(mobile)
        entry.provider_name = sms_res.get("provider", "development")
        entry.provider_message_id = sms_res.get("provider_message_id") or None
        if sms_status == "dev_simulated":
            entry.status = "provider_unavailable"
            entry.failure_reason = sms_res.get("notice") or "MSG91 DLT credentials unavailable."
        elif sms_status in ("gateway_accepted", "sent", "delivered"):
            entry.status = sms_status
            entry.provider_response = sms_res.get("notice", "")[:290]
            entry.failure_reason = None
        else:
            entry.status = "failed"
            entry.failure_reason = (sms_res.get("notice") or sms_res.get("error") or "SMS dispatch failed")[:290]
        entry.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return entry

    return entry


_WORKER_LOCK = threading.Lock()
_ACTIVE_WORKERS: list[threading.Thread] = []
_SHUTDOWN_EVENT = threading.Event()
_WORKER_STATS = {
    "dispatched": 0,
    "succeeded": 0,
    "failed": 0,
    "last_error": "",
    "last_run_at": None,
}


def shutdown_notification_workers(timeout: float = 5.0) -> dict:
    """Signal notification workers to stop queuing new jobs and wait gracefully for active threads."""
    _SHUTDOWN_EVENT.set()
    with _WORKER_LOCK:
        workers = [t for t in _ACTIVE_WORKERS if t.is_alive()]
    for t in workers:
        t.join(timeout=timeout)
    still_alive = sum(1 for t in workers if t.is_alive())
    return {"joined": len(workers) - still_alive, "still_alive": still_alive}


def reset_worker_shutdown_for_tests() -> None:
    """Reset shutdown event explicitly during controlled worker lifecycle tests."""
    _SHUTDOWN_EVENT.clear()


def recover_pending_outbox(limit: int = 25) -> int:
    """Re-process previously queued NotificationOutbox entries safely after worker interruption."""
    if _SHUTDOWN_EVENT.is_set():
        return 0
    rows = (
        NotificationOutbox.query.filter_by(status="queued")
        .order_by(NotificationOutbox.id.asc())
        .limit(max(1, min(100, int(limit or 25))))
        .all()
    )
    processed = 0
    for r in rows:
        process_outbox_entry(r.id)
        processed += 1
    return processed


def get_worker_health() -> dict:
    """Return safe worker & outbox backlog diagnostics without exposing PII."""
    with _WORKER_LOCK:
        _ACTIVE_WORKERS[:] = [t for t in _ACTIVE_WORKERS if t.is_alive()]
        active_cnt = len(_ACTIVE_WORKERS)
        stats_copy = dict(_WORKER_STATS)
    queued_cnt = NotificationOutbox.query.filter_by(status="queued").count()
    failed_cnt = NotificationOutbox.query.filter_by(status="failed").count()
    return {
        "active_threads": active_cnt,
        "shutdown_requested": _SHUTDOWN_EVENT.is_set(),
        "queued_outbox_count": queued_cnt,
        "failed_outbox_count": failed_cnt,
        "dispatched_total": stats_copy["dispatched"],
        "succeeded_total": stats_copy["succeeded"],
        "failed_total": stats_copy["failed"],
        "last_error": stats_copy["last_error"],
        "last_run_at": stats_copy["last_run_at"],
        "single_instance_only": True,
        "scaling_limitation": "In-process Waitress daemon threads share a single process; use an external queue (e.g., Celery/RQ) for multi-instance deployments.",
    }


def _spawn_outbox_worker(app_obj, outbox_ids: list[int]) -> None:
    if not outbox_ids or _SHUTDOWN_EVENT.is_set():
        return
    # Avoid background SQLite connection races in pytest; use tracked daemon thread cleanly in Waitress/MySQL
    if bool(app_obj.config.get("TESTING", False)) or "sqlite" in str(app_obj.config.get("SQLALCHEMY_DATABASE_URI", "")):
        for oid in outbox_ids:
            try:
                _WORKER_STATS["dispatched"] += 1
                process_outbox_entry(oid)
                _WORKER_STATS["succeeded"] += 1
                _WORKER_STATS["last_run_at"] = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                _WORKER_STATS["failed"] += 1
                _WORKER_STATS["last_error"] = type(exc).__name__
                app_obj.logger.warning("Notification processing error id=%s: %s", oid, type(exc).__name__)
        return

    def _run():
        with app_obj.app_context():
            try:
                for oid in outbox_ids:
                    if _SHUTDOWN_EVENT.is_set():
                        break
                    with _WORKER_LOCK:
                        _WORKER_STATS["dispatched"] += 1
                    process_outbox_entry(oid)
                    with _WORKER_LOCK:
                        _WORKER_STATS["succeeded"] += 1
                        _WORKER_STATS["last_run_at"] = datetime.now(timezone.utc).isoformat()
            except Exception as exc:
                with _WORKER_LOCK:
                    _WORKER_STATS["failed"] += 1
                    _WORKER_STATS["last_error"] = type(exc).__name__
                app_obj.logger.warning("Async notification outbox worker error: %s", type(exc).__name__)
            finally:
                db.session.remove()

    t = threading.Thread(target=_run, daemon=True, name=f"velora-outbox-{outbox_ids[0]}")
    with _WORKER_LOCK:
        _ACTIVE_WORKERS[:] = [w for w in _ACTIVE_WORKERS if w.is_alive()]
        _ACTIVE_WORKERS.append(t)
    t.start()


def dispatch_notification_event(
    *,
    user_id: int | None,
    event_type: str,
    category: str = "order",
    context: dict | None = None,
    link: str = "/orders",
    channels: tuple[str, ...] = ("in_app", "email"),
    idempotency_key: str | None = None,
    order_id: int | None = None,
    return_request_id: int | None = None,
    refund_id: int | None = None,
    is_promotional: bool = False,
    commit: bool = True,
    force_process_sync: bool = False,
) -> dict:
    """Create database outbox entries + in-app notification atomically with idempotency & consent checks."""
    if not user_id:
        return {"created": 0, "outbox_ids": []}
    user = db.session.get(User, user_id)
    if not user:
        return {"created": 0, "outbox_ids": []}

    pref = get_or_create_preferences(user_id)
    tpl = _resolve_template(event_type, category, is_promotional)
    promo_flag = bool(is_promotional or tpl.is_promotional or category == "promo")

    safe_ctx = _sanitize_context(
        {
            "name": user.name,
            "loyalty_points": user.loyalty_points or 0,
            **(context or {}),
        }
    )
    title = _render_tpl(tpl.title_template, safe_ctx)[:140]
    in_app_msg = _render_tpl(tpl.in_app_template, safe_ctx)[:300]
    email_subject = _render_tpl(tpl.email_subject_template, safe_ctx)[:180]
    email_body = _render_tpl(tpl.email_body_template, safe_ctx)
    sms_body = _render_tpl(tpl.sms_template or tpl.in_app_template, safe_ctx)[:320]

    base_key = (idempotency_key or f"u{user_id}:{event_type}:{order_id or 0}:{return_request_id or 0}:{refund_id or 0}").strip()[:150]

    allowed_cat, block_reason = _category_allowed(pref, category, promo_flag)
    created_ids: list[int] = []
    queued_external_ids: list[int] = []

    for ch in channels:
        ch_clean = (ch or "").strip().lower()
        if ch_clean not in ("in_app", "email", "sms"):
            continue
        ch_key = f"{base_key}:{ch_clean}"
        if NotificationOutbox.query.filter_by(idempotency_key=ch_key).first():
            continue

        # Check explicit opt-in / category preference
        ch_allowed = allowed_cat
        ch_reason = block_reason
        if ch_allowed and ch_clean == "in_app" and not bool(pref.in_app_enabled) and category != "account":
            ch_allowed = False
            ch_reason = "Customer disabled in-app notifications."
        elif ch_allowed and ch_clean == "email":
            if promo_flag and not bool(pref.promotional_email_opt_in):
                ch_allowed = False
                ch_reason = "Promotional email opt-in not enabled."
            elif not promo_flag and not bool(pref.email_enabled) and category != "account":
                ch_allowed = False
                ch_reason = "Customer disabled email notifications."
        elif ch_allowed and ch_clean == "sms":
            if promo_flag and not bool(pref.promotional_sms_opt_in):
                ch_allowed = False
                ch_reason = "Promotional SMS consent not granted (transactional opt-in does not permit marketing)."
            elif not promo_flag and not bool(pref.sms_transactional_enabled):
                ch_allowed = False
                ch_reason = "Transactional SMS opt-in not granted."

        recipient = mask_email(user.email) if ch_clean == "email" else (user.name if ch_clean == "in_app" else "")
        payload_dict = {"message": in_app_msg, "link": link}
        if ch_clean == "email":
            payload_dict["email_body"] = email_body
        elif ch_clean == "sms":
            payload_dict["sms_body"] = sms_body

        if not ch_allowed:
            out_row = NotificationOutbox(
                user_id=user_id,
                order_id=order_id,
                return_request_id=return_request_id,
                refund_id=refund_id,
                event_type=event_type,
                category=category,
                template_version=int(tpl.version or 1),
                channel=ch_clean,
                is_promotional=promo_flag,
                idempotency_key=ch_key,
                recipient_masked=recipient[:140],
                subject=email_subject if ch_clean == "email" else title,
                payload_json=json.dumps(payload_dict),
                status="skipped_opt_out",
                failure_reason=ch_reason[:290],
            )
            db.session.add(out_row)
            db.session.flush()
            created_ids.append(out_row.id)
            continue

        if ch_clean == "in_app":
            if not Notification.query.filter_by(idempotency_key=ch_key).first():
                notif = Notification(
                    user_id=user_id,
                    category=category,
                    event_type=event_type,
                    idempotency_key=ch_key,
                    related_order_id=order_id,
                    related_return_id=return_request_id,
                    title=title,
                    message=in_app_msg,
                    link=link,
                    is_read=False,
                )
                db.session.add(notif)
            out_row = NotificationOutbox(
                user_id=user_id,
                order_id=order_id,
                return_request_id=return_request_id,
                refund_id=refund_id,
                event_type=event_type,
                category=category,
                template_version=int(tpl.version or 1),
                channel="in_app",
                is_promotional=promo_flag,
                idempotency_key=ch_key,
                recipient_masked=recipient[:140],
                subject=title,
                payload_json=json.dumps(payload_dict),
                status="in_app_created",
                provider_name="internal_db",
                provider_response="In-app alert persisted for customer centre.",
            )
            db.session.add(out_row)
            db.session.flush()
            created_ids.append(out_row.id)
        else:
            out_row = NotificationOutbox(
                user_id=user_id,
                order_id=order_id,
                return_request_id=return_request_id,
                refund_id=refund_id,
                event_type=event_type,
                category=category,
                template_version=int(tpl.version or 1),
                channel=ch_clean,
                is_promotional=promo_flag,
                idempotency_key=ch_key,
                recipient_masked=recipient[:140],
                subject=email_subject if ch_clean == "email" else title,
                payload_json=json.dumps(payload_dict),
                status="queued",
            )
            db.session.add(out_row)
            db.session.flush()
            created_ids.append(out_row.id)
            queued_external_ids.append(out_row.id)

    if commit:
        db.session.commit()
    else:
        db.session.flush()

    if queued_external_ids:
        if force_process_sync:
            for oid in queued_external_ids:
                process_outbox_entry(oid)
        else:
            _spawn_outbox_worker(current_app._get_current_object(), queued_external_ids)

    return {"created": len(created_ids), "outbox_ids": created_ids}


def sync_sms_log_to_outbox(sms_log: SmsLog, *, category: str = "order") -> NotificationOutbox:
    """Mirror an SmsLog entry into NotificationOutbox cleanly so Admin Communication Dashboard stays unified."""
    from services.sms_service import mask_mobile

    key = f"smslog:{sms_log.id}"
    row = NotificationOutbox.query.filter_by(idempotency_key=key).first()
    mapped_status = (
        "provider_unavailable"
        if sms_log.status == "dev_simulated"
        else sms_log.status
    )
    if not row:
        row = NotificationOutbox(
            user_id=sms_log.user_id,
            order_id=sms_log.order_id,
            sms_log_id=sms_log.id,
            event_type=sms_log.event_type,
            category=category,
            template_version=1,
            channel="sms",
            is_promotional=False,
            idempotency_key=key,
            recipient_masked=mask_mobile(sms_log.mobile_number),
            subject=sms_log.event_type,
            payload_json=json.dumps({"dlt_te_id": sms_log.dlt_template_id or ""}),
            status=mapped_status,
            retry_count=int(sms_log.retry_count or 0),
            provider_name=sms_log.provider,
            provider_message_id=sms_log.provider_message_id,
            provider_response=(sms_log.delivery_status_detail or "")[:290] or None,
            failure_reason=(sms_log.error_message or "")[:290] or None,
            delivered_at=sms_log.delivered_at,
        )
        db.session.add(row)
    else:
        row.status = mapped_status
        row.retry_count = int(sms_log.retry_count or 0)
        row.provider_name = sms_log.provider
        row.provider_message_id = sms_log.provider_message_id or row.provider_message_id
        row.provider_response = (sms_log.delivery_status_detail or row.provider_response or "")[:290] or None
        row.failure_reason = (sms_log.error_message or "")[:290] or None
        row.delivered_at = sms_log.delivered_at or row.delivered_at
        row.updated_at = datetime.now(timezone.utc)
    return row


def retry_outbox_entry(outbox_id: int) -> NotificationOutbox:
    """Safely retry eligible failed/provider_unavailable/queued outbox entry with strict retry bound."""
    entry = db.session.get(NotificationOutbox, outbox_id)
    if not entry:
        raise ValueError("Notification record not found.")
    if entry.status in ("delivered", "in_app_created", "sent", "skipped_opt_out"):
        raise ValueError(f"Cannot retry notification #{entry.id} in terminal/completed status '{entry.status}'.")
    if int(entry.retry_count or 0) >= int(entry.max_retries or 3):
        raise ValueError(
            f"Retry limit ({entry.max_retries}) exhausted for notification #{entry.id}."
        )

    entry.retry_count = int(entry.retry_count or 0) + 1
    entry.status = "queued"
    entry.updated_at = datetime.now(timezone.utc)
    db.session.commit()

    if entry.sms_log_id and entry.channel == "sms":
        from services.sms_service import retry_failed_sms_log

        sms_log = db.session.get(SmsLog, entry.sms_log_id)
        if sms_log and sms_log.status == "failed":
            try:
                retry_failed_sms_log(sms_log.id)
                sync_sms_log_to_outbox(db.session.get(SmsLog, sms_log.id), category=entry.category)
                db.session.commit()
            except ValueError as err:
                entry.status = "provider_unavailable" if "missing" in str(err).lower() else "failed"
                entry.failure_reason = str(err)[:290]
                db.session.commit()
            return entry

    return process_outbox_entry(entry.id) or entry


def notify_owners_of_customer_message(conversation, message_row) -> dict:
    """Create unread in-app notifications for owner/admin users and attempt optional configured SMTP email."""
    admins = User.query.filter_by(role="admin", is_active=True).all()
    preview = (message_row.body or "")[:140]
    notified_admin_ids = []
    for adm in admins:
        notif = Notification(
            user_id=adm.id,
            title=f"New customer message: {conversation.subject}"[:180],
            message=f"{conversation.customer_name} ({mask_email(conversation.customer_email)}): {preview}"[:380],
            category="support",
            link="/admin/messages",
            is_read=False,
        )
        db.session.add(notif)
        notified_admin_ids.append(adm.id)

    # Optional owner email if SMTP is genuinely configured (never fake delivery when unconfigured)
    email_status = "skipped_unconfigured"
    email_readiness = get_email_readiness()
    owner_email = (current_app.config.get("EMAIL_FROM_ADDRESS") or "").strip()
    if admins and admins[0].email:
        owner_email = admins[0].email
    if email_readiness.get("smtp_configured") and owner_email:
        status, resp_msg, err_msg = _send_email_via_smtp(
            recipient_email=owner_email,
            subject=f"[VELORA Inbox] New message from {conversation.customer_name}: {conversation.subject}"[:180],
            body_text=(
                f"Conversation #{conversation.id}\n"
                f"From: {conversation.customer_name} ({conversation.customer_email})\n"
                f"Subject: {conversation.subject}\n"
                f"Order: {conversation.order_number or 'N/A'}\n\n"
                f"Message:\n{message_row.body}\n\n"
                "Open /admin/messages to reply."
            ),
        )
        email_status = status
        outbox = NotificationOutbox(
            user_id=admins[0].id if admins else None,
            event_type="owner_support_alert",
            category="support",
            channel="email",
            idempotency_key=f"owner-msg-alert-{conversation.id}-{message_row.id}",
            recipient_masked=mask_email(owner_email),
            subject=f"[VELORA Inbox] {conversation.subject}"[:180],
            payload_json=json.dumps({"conversation_id": conversation.id, "message_id": message_row.id}),
            status=status,
            provider_name=email_readiness.get("provider", "smtp"),
            provider_response=(resp_msg or "")[:290] or None,
            failure_reason=(err_msg or "")[:290] or None,
            delivered_at=None,
        )
        db.session.add(outbox)
    db.session.commit()
    return {"notified_admins": len(notified_admin_ids), "email_status": email_status}


def notify_customer_of_owner_reply(conversation, message_row, resolved: bool = False) -> None:
    """Create persistent customer in-app alert and queued outbox record when owner replies or resolves."""
    if not conversation.user_id:
        return
    title = (
        f"Support conversation resolved: {conversation.subject}"
        if resolved
        else f"Owner replied: {conversation.subject}"
    )
    msg_text = (
        f"Our VELORA team marked your conversation (#{conversation.id}) as Resolved."
        if resolved
        else f"{message_row.sender_name}: {(message_row.body or '')[:220]}"
    )
    notif = Notification(
        user_id=conversation.user_id,
        title=title[:180],
        message=msg_text[:380],
        category="support",
        link="/support",
        is_read=False,
    )
    db.session.add(notif)
    outbox = NotificationOutbox(
        user_id=conversation.user_id,
        event_type="support_owner_resolved" if resolved else "support_owner_reply",
        category="support",
        channel="in_app",
        idempotency_key=f"cust-support-{conversation.id}-{message_row.id if message_row else 'resolved'}",
        recipient_masked=mask_email(conversation.customer_email),
        subject=title[:180],
        payload_json=json.dumps({"conversation_id": conversation.id}),
        status="in_app_created",
        provider_name="internal",
    )
    db.session.add(outbox)
    db.session.commit()
