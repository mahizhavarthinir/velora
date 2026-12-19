from datetime import datetime, timezone
from database import db


class WishlistItem(db.Model):
    __tablename__ = "wishlists"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    user = db.relationship("User", back_populates="wishlist_items")
    product = db.relationship("Product", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),
    )

    def to_dict(self) -> dict:
        if not self.product:
            return {"id": self.id, "product_id": self.product_id}
        data = self.product.to_dict()
        data["wishlist_id"] = self.id
        data["product_id"] = self.product_id
        return data


class Review(db.Model):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewer_name = db.Column(db.String(120), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(160), nullable=False)
    comment = db.Column(db.Text, nullable=False)
    is_approved = db.Column(db.Boolean, nullable=False, default=True)
    is_verified_purchase = db.Column(db.Boolean, nullable=False, default=False)
    image_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    product = db.relationship("Product", back_populates="reviews")

    __table_args__ = (
        db.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_reviews_rating"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "user_id": self.user_id,
            "reviewer_name": self.reviewer_name,
            "rating": self.rating,
            "title": self.title,
            "comment": self.comment,
            "is_approved": bool(self.is_approved),
            "is_verified_purchase": bool(self.is_verified_purchase),
            "image_url": self.image_url or "",
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Coupon(db.Model):
    __tablename__ = "coupons"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    description = db.Column(db.String(220), nullable=False)
    discount_type = db.Column(db.String(20), nullable=False, default="percent")
    discount_value = db.Column(db.Numeric(10, 2), nullable=False)
    min_order_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    max_discount = db.Column(db.Numeric(10, 2), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    usage_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def is_currently_valid(self, subtotal: float) -> tuple[bool, str]:
        if not self.is_active:
            return False, "This coupon is currently inactive."
        if self.expires_at:
            exp = self.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= datetime.now(timezone.utc):
                return False, "This coupon has expired."
        if subtotal < float(self.min_order_amount or 0):
            return (
                False,
                f"Minimum order amount of ₹{float(self.min_order_amount):,.0f} required for {self.code}.",
            )
        return True, "Coupon applied."

    def compute_discount(self, subtotal: float) -> float:
        if self.discount_type == "fixed":
            disc = float(self.discount_value)
        else:
            disc = subtotal * (float(self.discount_value) / 100.0)
        if self.max_discount is not None:
            disc = min(disc, float(self.max_discount))
        return round(min(disc, subtotal), 2)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "code": self.code,
            "description": self.description,
            "discount_type": self.discount_type,
            "discount_value": float(self.discount_value),
            "min_order_amount": float(self.min_order_amount or 0),
            "max_discount": float(self.max_discount)
            if self.max_discount is not None
            else None,
            "is_active": bool(self.is_active),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "usage_count": int(self.usage_count or 0),
        }


class GiftCard(db.Model):
    __tablename__ = "gift_cards"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    initial_balance = db.Column(db.Numeric(10, 2), nullable=False)
    balance = db.Column(db.Numeric(10, 2), nullable=False)
    recipient_email = db.Column(db.String(180), nullable=True)
    message = db.Column(db.String(300), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "code": self.code,
            "initial_balance": float(self.initial_balance),
            "balance": float(self.balance),
            "recipient_email": self.recipient_email or "",
            "message": self.message or "",
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Address(db.Model):
    __tablename__ = "addresses"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label = db.Column(db.String(50), nullable=False, default="Home")
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40), nullable=False)
    street_address = db.Column(db.Text, nullable=False)
    city = db.Column(db.String(100), nullable=False)
    postal_code = db.Column(db.String(20), nullable=False)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    user = db.relationship("User", back_populates="addresses")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "full_name": self.full_name,
            "phone": self.phone,
            "street_address": self.street_address,
            "city": self.city,
            "postal_code": self.postal_code,
            "is_default": bool(self.is_default),
        }


RETURN_STATUSES = (
    "Requested",
    "Approved",
    "Pickup Scheduled",
    "Picked Up",
    "Received",
    "Inspected",
    "Refund Approved",
    "Refunded",
    "Rejected",
    "Cancelled",
    "Failed",
)


class ReturnPolicy(db.Model):
    __tablename__ = "return_policies"

    id = db.Column(db.Integer, primary_key=True)
    category_name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    is_returnable = db.Column(db.Boolean, nullable=False, default=True)
    return_window_days = db.Column(db.Integer, nullable=False, default=7)
    requires_proof_image = db.Column(db.Boolean, nullable=False, default=False)
    notes = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "category_name": self.category_name,
            "is_returnable": bool(self.is_returnable),
            "return_window_days": int(self.return_window_days or 0),
            "requires_proof_image": bool(self.requires_proof_image),
            "notes": self.notes or "",
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class CancellationRequest(db.Model):
    __tablename__ = "cancellation_requests"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_item_id = db.Column(
        db.Integer,
        db.ForeignKey("order_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scope = db.Column(db.String(20), nullable=False, default="full_order")
    cancelled_quantity = db.Column(db.Integer, nullable=False, default=1)
    reason_code = db.Column(db.String(40), nullable=False, default="changed_mind")
    reason_text = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(30), nullable=False, default="Completed", index=True)
    reviewed_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    admin_notes = db.Column(db.String(255), nullable=True)
    stock_released = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    order = db.relationship("Order")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "order_number": self.order.order_number if self.order else "",
            "order_item_id": self.order_item_id,
            "user_id": self.user_id,
            "scope": self.scope,
            "cancelled_quantity": int(self.cancelled_quantity or 1),
            "reason_code": self.reason_code,
            "reason_text": self.reason_text,
            "status": self.status,
            "admin_notes": self.admin_notes or "",
            "stock_released": bool(self.stock_released),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ReturnRequest(db.Model):
    __tablename__ = "return_requests"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_item_id = db.Column(
        db.Integer,
        db.ForeignKey("order_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    request_type = db.Column(db.String(20), nullable=False, default="Return")
    return_quantity = db.Column(db.Integer, nullable=True)
    reason_code = db.Column(db.String(40), nullable=False, default="other")
    reason = db.Column(db.Text, nullable=False)
    evidence_image_url = db.Column(db.String(500), nullable=True)
    pickup_status = db.Column(
        db.String(60), nullable=False, default="Pending Manual Arrangement"
    )
    inspection_status = db.Column(db.String(40), nullable=True)
    inspection_notes = db.Column(db.String(300), nullable=True)
    inventory_disposition = db.Column(
        db.String(40), nullable=False, default="Pending Inspection"
    )
    requested_refund_amount = db.Column(db.Numeric(10, 2), nullable=True)
    approved_refund_amount = db.Column(db.Numeric(10, 2), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Requested", index=True)
    admin_notes = db.Column(db.String(255), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    order = db.relationship("Order", back_populates="return_requests")
    order_item = db.relationship("OrderItem")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "order_number": self.order.order_number if self.order else "",
            "order_item_id": self.order_item_id,
            "product_name": self.order_item.product_name if self.order_item else "",
            "user_id": self.user_id,
            "customer_name": self.order.customer_name if self.order else "",
            "customer_email": self.order.customer_email if self.order else "",
            "request_type": self.request_type,
            "return_quantity": self.return_quantity,
            "reason_code": self.reason_code or "other",
            "reason": self.reason,
            "evidence_image_url": self.evidence_image_url or "",
            "pickup_status": self.pickup_status or "Pending Manual Arrangement",
            "inspection_status": self.inspection_status or "Pending",
            "inspection_notes": self.inspection_notes or "",
            "inventory_disposition": self.inventory_disposition or "Pending Inspection",
            "requested_refund_amount": float(self.requested_refund_amount)
            if self.requested_refund_amount is not None
            else None,
            "approved_refund_amount": float(self.approved_refund_amount)
            if self.approved_refund_amount is not None
            else None,
            "status": self.status,
            "admin_notes": self.admin_notes or "",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = db.Column(db.String(40), nullable=False, default="general", index=True)
    event_type = db.Column(db.String(60), nullable=True, index=True)
    idempotency_key = db.Column(db.String(160), unique=True, nullable=True, index=True)
    related_order_id = db.Column(
        db.Integer, db.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    related_return_id = db.Column(db.Integer, nullable=True)
    title = db.Column(db.String(140), nullable=False)
    message = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(200), nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    user = db.relationship("User", back_populates="notifications")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "category": self.category or "general",
            "event_type": self.event_type or "",
            "related_order_id": self.related_order_id,
            "related_return_id": self.related_return_id,
            "title": self.title,
            "message": self.message,
            "link": self.link or "/orders",
            "is_read": bool(self.is_read),
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class RecentlyViewed(db.Model):
    __tablename__ = "recently_viewed"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )
    viewed_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    product = db.relationship("Product", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_recent_user_product"),
    )


class SupportTicket(db.Model):
    __tablename__ = "support_tickets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), nullable=False)
    subject = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="Open")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "subject": self.subject,
            "message": self.message,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


CONVERSATION_STATUSES = ("Open", "Replied", "Resolved")


class SupportConversation(db.Model):
    __tablename__ = "support_conversations"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_name = db.Column(db.String(120), nullable=False)
    customer_email = db.Column(db.String(180), nullable=False, index=True)
    subject = db.Column(db.String(180), nullable=False)
    order_number = db.Column(db.String(60), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Open", index=True)
    unread_by_admin = db.Column(db.Boolean, nullable=False, default=True, index=True)
    unread_by_customer = db.Column(db.Boolean, nullable=False, default=False, index=True)
    last_message_preview = db.Column(db.String(260), nullable=True)
    last_message_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    resolved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    messages = db.relationship(
        "SupportMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="SupportMessage.id.asc()",
    )

    def to_dict(self, include_messages: bool = False) -> dict:
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "customer_name": self.customer_name,
            "customer_email": self.customer_email,
            "subject": self.subject,
            "order_number": self.order_number or "",
            "status": self.status,
            "unread_by_admin": bool(self.unread_by_admin),
            "unread_by_customer": bool(self.unread_by_customer),
            "last_message_preview": self.last_message_preview or "",
            "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "message_count": len(self.messages),
        }
        if include_messages:
            data["messages"] = [m.to_dict() for m in self.messages]
        return data


class SupportMessage(db.Model):
    __tablename__ = "support_messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("support_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    sender_role = db.Column(db.String(30), nullable=False, default="customer")
    sender_name = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    conversation = db.relationship("SupportConversation", back_populates="messages")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "sender_user_id": self.sender_user_id,
            "sender_role": self.sender_role,
            "sender_name": self.sender_name,
            "body": self.body,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class OtpVerification(db.Model):
    __tablename__ = "otp_verifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    mobile_number = db.Column(db.String(20), nullable=False, index=True)
    purpose = db.Column(db.String(30), nullable=False, default="register")
    otp_hash = db.Column(db.String(128), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    resend_count = db.Column(db.Integer, nullable=False, default=0)
    last_sent_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    verified_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class SmsLog(db.Model):
    __tablename__ = "sms_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    order_id = db.Column(
        db.Integer, db.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    mobile_number = db.Column(db.String(20), nullable=False, index=True)
    event_type = db.Column(db.String(50), nullable=False, index=True)
    provider = db.Column(db.String(40), nullable=False, default="development")
    sender_id = db.Column(db.String(20), nullable=True)
    dlt_pe_id = db.Column(db.String(60), nullable=True)
    dlt_template_id = db.Column(db.String(60), nullable=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    message_body = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="dev_simulated", index=True)
    retry_count = db.Column(db.Integer, nullable=False, default=0)
    provider_message_id = db.Column(db.String(120), nullable=True, index=True)
    gateway_status_code = db.Column(db.String(40), nullable=True)
    delivery_status_detail = db.Column(db.String(255), nullable=True)
    dlr_payload = db.Column(db.Text, nullable=True)
    error_message = db.Column(db.String(300), nullable=True)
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

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "order_id": self.order_id,
            "mobile_number": self.mobile_number,
            "event_type": self.event_type,
            "provider": self.provider,
            "sender_id": self.sender_id or "",
            "dlt_pe_id": self.dlt_pe_id or "",
            "dlt_template_id": self.dlt_template_id or "",
            "idempotency_key": self.idempotency_key or "",
            "message_body": self.message_body,
            "status": self.status,
            "retry_count": int(self.retry_count or 0),
            "provider_message_id": self.provider_message_id or "",
            "gateway_status_code": self.gateway_status_code or "",
            "delivery_status_detail": self.delivery_status_detail or "",
            "error_message": self.error_message or "",
            "delivered_at": self.delivered_at.isoformat() if self.delivered_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    actor_email = db.Column(db.String(180), nullable=True)
    action = db.Column(db.String(80), nullable=False, index=True)
    target_type = db.Column(db.String(60), nullable=False)
    target_id = db.Column(db.String(60), nullable=True)
    details = db.Column(db.String(500), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "actor_user_id": self.actor_user_id,
            "actor_email": self.actor_email or "",
            "action": self.action,
            "target_type": self.target_type,
            "target_id": self.target_id or "",
            "details": self.details or "",
            "ip_address": self.ip_address or "",
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
