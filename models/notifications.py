"""Phase 10H notification preferences, versioned templates & transactional outbox delivery logs."""
from datetime import datetime, timezone
from database import db


class NotificationPreference(db.Model):
    """Per-customer communication preferences strictly separating transactional & promotional consent."""

    __tablename__ = "notification_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    order_delivery_updates = db.Column(db.Boolean, nullable=False, default=True)
    payment_updates = db.Column(db.Boolean, nullable=False, default=True)
    returns_refunds = db.Column(db.Boolean, nullable=False, default=True)
    promotional_messages = db.Column(db.Boolean, nullable=False, default=False)
    in_app_enabled = db.Column(db.Boolean, nullable=False, default=True)
    email_enabled = db.Column(db.Boolean, nullable=False, default=True)
    sms_transactional_enabled = db.Column(db.Boolean, nullable=False, default=False)
    promotional_sms_opt_in = db.Column(db.Boolean, nullable=False, default=False)
    promotional_email_opt_in = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "order_delivery_updates": bool(self.order_delivery_updates),
            "payment_updates": bool(self.payment_updates),
            "returns_refunds": bool(self.returns_refunds),
            "promotional_messages": bool(self.promotional_messages),
            "in_app_enabled": bool(self.in_app_enabled),
            "email_enabled": bool(self.email_enabled),
            "sms_transactional_enabled": bool(self.sms_transactional_enabled),
            "promotional_sms_opt_in": bool(self.promotional_sms_opt_in),
            "promotional_email_opt_in": bool(self.promotional_email_opt_in),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class NotificationTemplate(db.Model):
    """Versioned notification templates for in-app, email, and SMS/DLT references."""

    __tablename__ = "notification_templates"

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(60), unique=True, nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, default="order", index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    title_template = db.Column(db.String(160), nullable=False)
    in_app_template = db.Column(db.String(300), nullable=False)
    email_subject_template = db.Column(db.String(180), nullable=False)
    email_body_template = db.Column(db.Text, nullable=False)
    sms_template = db.Column(db.String(320), nullable=True)
    dlt_template_id_override = db.Column(db.String(60), nullable=True)
    is_promotional = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "category": self.category,
            "version": int(self.version or 1),
            "title_template": self.title_template,
            "in_app_template": self.in_app_template,
            "email_subject_template": self.email_subject_template,
            "email_body_template": self.email_body_template,
            "sms_template": self.sms_template or "",
            "dlt_template_id_override": self.dlt_template_id_override or "",
            "is_promotional": bool(self.is_promotional),
            "is_active": bool(self.is_active),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class NotificationOutbox(db.Model):
    """Reliable transactional outbox & delivery ledger for in-app, email, and SMS notifications."""

    __tablename__ = "notification_outbox"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    order_id = db.Column(
        db.Integer, db.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    return_request_id = db.Column(db.Integer, nullable=True, index=True)
    refund_id = db.Column(db.Integer, nullable=True, index=True)
    sms_log_id = db.Column(
        db.Integer, db.ForeignKey("sms_logs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    event_type = db.Column(db.String(60), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, default="order", index=True)
    template_version = db.Column(db.Integer, nullable=False, default=1)
    channel = db.Column(db.String(20), nullable=False, index=True)
    is_promotional = db.Column(db.Boolean, nullable=False, default=False)
    idempotency_key = db.Column(db.String(180), unique=True, nullable=False, index=True)
    recipient_masked = db.Column(db.String(140), nullable=True)
    subject = db.Column(db.String(180), nullable=True)
    payload_json = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="queued", index=True)
    retry_count = db.Column(db.Integer, nullable=False, default=0)
    max_retries = db.Column(db.Integer, nullable=False, default=3)
    next_retry_at = db.Column(db.DateTime, nullable=True)
    provider_name = db.Column(db.String(40), nullable=True)
    provider_message_id = db.Column(db.String(120), nullable=True, index=True)
    provider_response = db.Column(db.String(300), nullable=True)
    failure_reason = db.Column(db.String(300), nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User")

    def to_dict(self, include_pii_summary: bool = False) -> dict:
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "customer_name": self.user.name if self.user else "",
            "order_id": self.order_id,
            "return_request_id": self.return_request_id,
            "refund_id": self.refund_id,
            "sms_log_id": self.sms_log_id,
            "event_type": self.event_type,
            "category": self.category,
            "template_version": int(self.template_version or 1),
            "channel": self.channel,
            "is_promotional": bool(self.is_promotional),
            "recipient_masked": self.recipient_masked or "",
            "subject": self.subject or "",
            "status": self.status,
            "retry_count": int(self.retry_count or 0),
            "max_retries": int(self.max_retries or 3),
            "provider_name": self.provider_name or "",
            "provider_message_id": self.provider_message_id or "",
            "provider_response": self.provider_response or "",
            "failure_reason": self.failure_reason or "",
            "delivered_at": self.delivered_at.isoformat() if self.delivered_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_pii_summary:
            data["sms_consent"] = bool(getattr(self.user, "sms_opt_in", False)) if self.user else False
        return data
