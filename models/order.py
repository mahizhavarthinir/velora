from datetime import datetime, timezone
from database import db

ORDER_STATUSES = (
    "Pending",
    "Confirmed",
    "Processing",
    "Shipped",
    "Out for Delivery",
    "Delivered",
    "Cancelled",
)


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    order_number = db.Column(db.String(32), unique=True, nullable=False, index=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_name = db.Column(db.String(120), nullable=False)
    customer_email = db.Column(db.String(180), nullable=False)
    customer_phone = db.Column(db.String(40), nullable=False)
    subtotal_amount = db.Column(db.Numeric(10, 2), nullable=False)
    shipping_cost = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    discount_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    coupon_code = db.Column(db.String(40), nullable=True)
    gift_card_code = db.Column(db.String(40), nullable=True)
    gift_card_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    loyalty_points_used = db.Column(db.Integer, nullable=False, default=0)
    loyalty_discount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    loyalty_points_earned = db.Column(db.Integer, nullable=False, default=0)
    total_amount = db.Column(db.Numeric(10, 2), nullable=False)
    shipping_address = db.Column(db.Text, nullable=False)
    city = db.Column(db.String(100), nullable=False)
    shipping_state = db.Column(db.String(80), nullable=True)
    seller_state = db.Column(db.String(80), nullable=True)
    postal_code = db.Column(db.String(20), nullable=False)
    taxable_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    cgst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    sgst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    igst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    total_tax_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    delivery_date = db.Column(db.String(40), nullable=True)
    delivery_slot = db.Column(db.String(80), nullable=True)
    estimated_delivery = db.Column(db.String(60), nullable=True)
    payment_method = db.Column(db.String(40), nullable=False, default="Demo Checkout")
    payment_status = db.Column(db.String(40), nullable=False, default="Demo Paid")
    payment_gateway = db.Column(db.String(30), nullable=False, default="demo")
    razorpay_order_id = db.Column(db.String(80), nullable=True, index=True)
    razorpay_payment_id = db.Column(db.String(80), nullable=True, index=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    cancellation_reason = db.Column(db.String(255), nullable=True)
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    delivery_zone_id = db.Column(
        db.Integer,
        db.ForeignKey("delivery_zones.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    delivery_partner_id = db.Column(
        db.Integer,
        db.ForeignKey("delivery_partners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_quick_commerce = db.Column(db.Boolean, nullable=False, default=False)
    delivery_status = db.Column(db.String(40), nullable=True)
    assigned_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    delivery_proof_note = db.Column(db.String(255), nullable=True)
    inventory_finalized = db.Column(db.Boolean, nullable=False, default=False)
    inventory_reservation_status = db.Column(db.String(30), nullable=False, default="none")
    reservation_expires_at = db.Column(db.DateTime, nullable=True)
    total_refunded_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    status = db.Column(db.String(30), nullable=False, default="Pending", index=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )

    user = db.relationship("User", back_populates="orders")
    items = db.relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan",
        lazy="joined",
    )
    return_requests = db.relationship(
        "ReturnRequest",
        back_populates="order",
        cascade="all, delete-orphan",
    )
    payments = db.relationship(
        "PaymentTransaction",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="PaymentTransaction.created_at.desc()",
    )
    status_history = db.relationship(
        "OrderStatusHistory",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.created_at.asc()",
    )
    delivery_attempts = db.relationship(
        "DeliveryAttempt",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="DeliveryAttempt.attempted_at.desc()",
    )
    fulfillment_center = db.relationship("FulfillmentCenter")
    delivery_zone = db.relationship("DeliveryZone")
    delivery_partner = db.relationship("DeliveryPartner")
    refunds = db.relationship(
        "RefundTransaction",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="RefundTransaction.created_at.desc()",
    )

    __table_args__ = (
        db.CheckConstraint("total_amount >= 0", name="ck_orders_total_nonneg"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_number": self.order_number,
            "user_id": self.user_id,
            "customer_name": self.customer_name,
            "customer_email": self.customer_email,
            "customer_phone": self.customer_phone,
            "subtotal_amount": float(self.subtotal_amount),
            "shipping_cost": float(self.shipping_cost),
            "discount_amount": float(self.discount_amount or 0),
            "coupon_code": self.coupon_code,
            "gift_card_code": self.gift_card_code,
            "gift_card_amount": float(self.gift_card_amount or 0),
            "loyalty_points_used": int(self.loyalty_points_used or 0),
            "loyalty_discount": float(self.loyalty_discount or 0),
            "loyalty_points_earned": int(self.loyalty_points_earned or 0),
            "total_amount": float(self.total_amount),
            "shipping_address": self.shipping_address,
            "city": self.city,
            "shipping_state": self.shipping_state or "",
            "seller_state": self.seller_state or "",
            "postal_code": self.postal_code,
            "taxable_amount": float(self.taxable_amount or 0),
            "cgst_amount": float(self.cgst_amount or 0),
            "sgst_amount": float(self.sgst_amount or 0),
            "igst_amount": float(self.igst_amount or 0),
            "total_tax_amount": float(self.total_tax_amount or 0),
            "is_intra_state": bool(
                self.seller_state
                and self.shipping_state
                and self.seller_state.strip().lower() == self.shipping_state.strip().lower()
            ),
            "delivery_date": self.delivery_date or "",
            "delivery_slot": self.delivery_slot or "Standard Delivery (9 AM - 8 PM)",
            "estimated_delivery": self.estimated_delivery or "2-4 Business Days",
            "payment_method": self.payment_method or "Demo Checkout",
            "payment_status": self.payment_status or "Demo Paid",
            "payment_gateway": self.payment_gateway or "demo",
            "razorpay_order_id": self.razorpay_order_id or "",
            "razorpay_payment_id": self.razorpay_payment_id or "",
            "paid_at": self.paid_at.isoformat() if self.paid_at else None,
            "cancellation_reason": self.cancellation_reason,
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_name": self.fulfillment_center.name if self.fulfillment_center else "",
            "delivery_zone_id": self.delivery_zone_id,
            "delivery_partner_id": self.delivery_partner_id,
            "delivery_partner": self.delivery_partner.to_dict(include_contact=False) if self.delivery_partner else None,
            "is_quick_commerce": bool(self.is_quick_commerce),
            "delivery_status": self.delivery_status or "",
            "assigned_at": self.assigned_at.isoformat() if self.assigned_at else None,
            "delivered_at": self.delivered_at.isoformat() if self.delivered_at else None,
            "delivery_proof_note": self.delivery_proof_note or "",
            "inventory_reservation_status": self.inventory_reservation_status or "none",
            "reservation_expires_at": self.reservation_expires_at.isoformat() if self.reservation_expires_at else None,
            "total_refunded_amount": float(self.total_refunded_amount or 0),
            "refund_transactions": [rf.to_dict() for rf in (self.refunds or [])],
            "latest_payment": self.payments[0].to_dict() if self.payments else None,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "items": [item.to_dict() for item in self.items],
            "item_count": sum(item.quantity for item in self.items),
            "return_requests": [r.to_dict() for r in self.return_requests],
            "status_history": [h.to_dict() for h in self.status_history],
            "delivery_attempts": [a.to_dict() for a in self.delivery_attempts],
        }


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
    )
    product_name = db.Column(db.String(180), nullable=False)
    product_image = db.Column(db.String(500), nullable=True)
    variant_id = db.Column(
        db.Integer,
        db.ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    variant_sku = db.Column(db.String(80), nullable=True)
    selected_variant = db.Column(db.String(120), nullable=True)
    hsn_code = db.Column(db.String(20), nullable=True)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0.00)
    tax_inclusive = db.Column(db.Boolean, nullable=False, default=True)
    taxable_value = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    cgst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    sgst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    igst_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    tax_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    quantity = db.Column(db.Integer, nullable=False)
    cancelled_quantity = db.Column(db.Integer, nullable=False, default=0)
    returned_quantity = db.Column(db.Integer, nullable=False, default=0)
    item_status = db.Column(db.String(30), nullable=False, default="Active")
    cancellation_reason = db.Column(db.String(255), nullable=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)

    order = db.relationship("Order", back_populates="items")
    product = db.relationship("Product")

    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_order_items_qty_pos"),
        db.CheckConstraint("price >= 0", name="ck_order_items_price_nonneg"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "product_id": self.product_id,
            "product_name": self.product_name,
            "product_image": self.product_image or "/static/images/prod-headphones.jpg",
            "variant_id": self.variant_id,
            "variant_sku": self.variant_sku or "",
            "selected_variant": self.selected_variant or "Standard",
            "hsn_code": self.hsn_code or "",
            "gst_rate": float(self.gst_rate or 0),
            "tax_inclusive": bool(self.tax_inclusive),
            "taxable_value": float(self.taxable_value or 0),
            "cgst_amount": float(self.cgst_amount or 0),
            "sgst_amount": float(self.sgst_amount or 0),
            "igst_amount": float(self.igst_amount or 0),
            "tax_amount": float(self.tax_amount or 0),
            "quantity": self.quantity,
            "cancelled_quantity": int(self.cancelled_quantity or 0),
            "returned_quantity": int(self.returned_quantity or 0),
            "active_quantity": max(0, int(self.quantity or 0) - int(self.cancelled_quantity or 0)),
            "item_status": self.item_status or "Active",
            "cancellation_reason": self.cancellation_reason or "",
            "price": float(self.price),
            "line_total": round(float(self.price) * self.quantity, 2),
        }


class PaymentTransaction(db.Model):
    __tablename__ = "payment_transactions"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    gateway = db.Column(db.String(30), nullable=False, default="razorpay")
    currency = db.Column(db.String(10), nullable=False, default="INR")
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    amount_paise = db.Column(db.Integer, nullable=False, default=0)
    razorpay_order_id = db.Column(db.String(80), unique=True, nullable=True, index=True)
    razorpay_payment_id = db.Column(db.String(80), unique=True, nullable=True, index=True)
    razorpay_signature = db.Column(db.String(180), nullable=True)
    method = db.Column(db.String(40), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="created", index=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    refund_id = db.Column(db.String(80), nullable=True)
    refund_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    failure_code = db.Column(db.String(60), nullable=True)
    failure_reason = db.Column(db.String(255), nullable=True)
    webhook_event_id = db.Column(db.String(100), nullable=True, index=True)
    signature_verified = db.Column(db.Boolean, nullable=False, default=False)
    captured_at = db.Column(db.DateTime, nullable=True)
    refunded_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    order = db.relationship("Order", back_populates="payments")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "order_number": self.order.order_number if self.order else "",
            "customer_name": self.order.customer_name if self.order else "",
            "customer_email": self.order.customer_email if self.order else "",
            "user_id": self.user_id,
            "gateway": self.gateway,
            "currency": self.currency,
            "amount": float(self.amount or 0),
            "amount_paise": int(self.amount_paise or 0),
            "razorpay_order_id": self.razorpay_order_id or "",
            "razorpay_payment_id": self.razorpay_payment_id or "",
            "method": self.method or "",
            "status": self.status,
            "refund_id": self.refund_id or "",
            "refund_amount": float(self.refund_amount or 0),
            "failure_code": self.failure_code or "",
            "failure_reason": self.failure_reason or "",
            "signature_verified": bool(self.signature_verified),
            "captured_at": self.captured_at.isoformat() if self.captured_at else None,
            "refunded_at": self.refunded_at.isoformat() if self.refunded_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PaymentWebhookEvent(db.Model):
    __tablename__ = "payment_webhook_events"

    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.String(100), unique=True, nullable=False, index=True)
    event_type = db.Column(db.String(80), nullable=False, index=True)
    razorpay_order_id = db.Column(db.String(80), nullable=True)
    razorpay_payment_id = db.Column(db.String(80), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="processed")
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class RefundTransaction(db.Model):
    __tablename__ = "refund_transactions"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_transaction_id = db.Column(
        db.Integer,
        db.ForeignKey("payment_transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    return_request_id = db.Column(
        db.Integer,
        db.ForeignKey("return_requests.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    refund_mode = db.Column(db.String(30), nullable=False, default="razorpay")
    refund_type = db.Column(db.String(20), nullable=False, default="full")
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    amount_paise = db.Column(db.Integer, nullable=False, default=0)
    reason = db.Column(db.String(255), nullable=False)
    admin_notes = db.Column(db.String(300), nullable=True)
    provider_refund_id = db.Column(db.String(100), nullable=True, index=True)
    manual_reference = db.Column(db.String(120), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="pending", index=True)
    failure_reason = db.Column(db.String(255), nullable=True)
    idempotency_key = db.Column(db.String(120), unique=True, nullable=True, index=True)
    processed_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    processed_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    order = db.relationship("Order", back_populates="refunds")

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_refund_tx_amount_pos"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "order_number": self.order.order_number if self.order else "",
            "customer_name": self.order.customer_name if self.order else "",
            "customer_email": self.order.customer_email if self.order else "",
            "payment_transaction_id": self.payment_transaction_id,
            "return_request_id": self.return_request_id,
            "user_id": self.user_id,
            "refund_mode": self.refund_mode,
            "refund_type": self.refund_type,
            "amount": float(self.amount or 0),
            "amount_paise": int(self.amount_paise or 0),
            "reason": self.reason,
            "admin_notes": self.admin_notes or "",
            "provider_refund_id": self.provider_refund_id or "",
            "manual_reference": self.manual_reference or "",
            "status": self.status,
            "failure_reason": self.failure_reason or "",
            "idempotency_key": self.idempotency_key or "",
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
