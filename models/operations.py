"""Phase 10B operational models: fulfilment, delivery zones, suppliers, inventory, banners, newsletter & order history."""
from datetime import datetime, timezone
from database import db


class Supplier(db.Model):
    __tablename__ = "suppliers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), unique=True, nullable=False, index=True)
    code = db.Column(db.String(40), unique=True, nullable=True, index=True)
    contact_email = db.Column(db.String(180), nullable=True)
    contact_phone = db.Column(db.String(40), nullable=True)
    contact_person = db.Column(db.String(120), nullable=True)
    address = db.Column(db.Text, nullable=True)
    city = db.Column(db.String(100), nullable=True)
    country = db.Column(db.String(80), nullable=False, default="India")
    gstin = db.Column(db.String(30), nullable=True)
    notes = db.Column(db.String(300), nullable=True)
    is_approved = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    products = db.relationship("Product", back_populates="supplier")
    purchase_orders = db.relationship(
        "PurchaseOrder", back_populates="supplier", cascade="all, delete-orphan"
    )

    def to_dict(self, include_sensitive: bool = True) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "code": self.code or "",
            "city": self.city or "",
            "country": self.country,
            "is_approved": bool(self.is_approved),
            "is_active": bool(self.is_active),
            "product_count": len(self.products or []),
            "po_count": len(self.purchase_orders or []),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_sensitive:
            data["contact_email"] = self.contact_email or ""
            data["contact_phone"] = self.contact_phone or ""
            data["contact_person"] = self.contact_person or ""
            data["address"] = self.address or ""
            data["gstin"] = self.gstin or ""
            data["notes"] = self.notes or ""
        return data


class FulfillmentCenter(db.Model):
    __tablename__ = "fulfillment_centers"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    name = db.Column(db.String(140), nullable=False)
    city = db.Column(db.String(100), nullable=False, index=True)
    state = db.Column(db.String(100), nullable=True)
    postal_code = db.Column(db.String(20), nullable=False)
    address = db.Column(db.Text, nullable=True)
    contact_phone = db.Column(db.String(40), nullable=True)
    contact_email = db.Column(db.String(180), nullable=True)
    operating_hours = db.Column(db.String(120), nullable=False, default="07:00 - 22:00")
    capacity_units = db.Column(db.Integer, nullable=True)
    supports_quick_commerce = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    delivery_zones = db.relationship(
        "DeliveryZone", back_populates="fulfillment_center"
    )
    inventory_items = db.relationship(
        "CenterInventory",
        back_populates="fulfillment_center",
        cascade="all, delete-orphan",
    )
    delivery_partners = db.relationship(
        "DeliveryPartner", back_populates="fulfillment_center"
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "city": self.city,
            "state": self.state or "",
            "postal_code": self.postal_code,
            "address": self.address or "",
            "contact_phone": self.contact_phone or "",
            "contact_email": self.contact_email or "",
            "operating_hours": self.operating_hours or "07:00 - 22:00",
            "capacity_units": int(self.capacity_units) if self.capacity_units is not None else None,
            "supports_quick_commerce": bool(self.supports_quick_commerce),
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class DeliveryZone(db.Model):
    __tablename__ = "delivery_zones"

    id = db.Column(db.Integer, primary_key=True)
    pincode = db.Column(db.String(16), nullable=False, index=True)
    city = db.Column(db.String(100), nullable=False)
    zone_name = db.Column(db.String(120), nullable=False)
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    delivery_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    min_order_amount = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    free_delivery_threshold = db.Column(db.Numeric(10, 2), nullable=True)
    estimated_minutes = db.Column(db.Integer, nullable=True)
    estimated_days = db.Column(db.Integer, nullable=False, default=2)
    is_quick_eligible = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    serviceability_notes = db.Column(db.String(255), nullable=True)
    cut_off_hour = db.Column(db.Integer, nullable=False, default=21)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    fulfillment_center = db.relationship(
        "FulfillmentCenter", back_populates="delivery_zones"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "pincode", "fulfillment_center_id", name="uq_delivery_zone_pin_center"
        ),
        db.CheckConstraint("delivery_fee >= 0", name="ck_delivery_zone_fee_nonneg"),
        db.CheckConstraint("min_order_amount >= 0", name="ck_delivery_zone_min_nonneg"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pincode": self.pincode,
            "city": self.city,
            "zone_name": self.zone_name,
            "fulfillment_center_id": self.fulfillment_center_id,
            "delivery_fee": float(self.delivery_fee or 0),
            "min_order_amount": float(self.min_order_amount or 0),
            "free_delivery_threshold": float(self.free_delivery_threshold)
            if self.free_delivery_threshold is not None
            else None,
            "estimated_minutes": self.estimated_minutes,
            "estimated_days": int(self.estimated_days or 2),
            "is_quick_eligible": bool(self.is_quick_eligible),
            "is_active": bool(self.is_active),
            "serviceability_notes": self.serviceability_notes or "",
            "cut_off_hour": int(self.cut_off_hour if self.cut_off_hour is not None else 21),
            "fulfillment_center_name": self.fulfillment_center.name if self.fulfillment_center else "",
            "fulfillment_center_active": bool(self.fulfillment_center.is_active) if self.fulfillment_center else False,
        }


class CenterInventory(db.Model):
    __tablename__ = "center_inventory"

    id = db.Column(db.Integer, primary_key=True)
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stock_quantity = db.Column(db.Integer, nullable=False, default=0)
    reserved_quantity = db.Column(db.Integer, nullable=False, default=0)
    allocated_quantity = db.Column(db.Integer, nullable=False, default=0)
    damaged_quantity = db.Column(db.Integer, nullable=False, default=0)
    quarantined_quantity = db.Column(db.Integer, nullable=False, default=0)
    in_transit_quantity = db.Column(db.Integer, nullable=False, default=0)
    reorder_level = db.Column(db.Integer, nullable=False, default=5)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    fulfillment_center = db.relationship(
        "FulfillmentCenter", back_populates="inventory_items"
    )
    product = db.relationship("Product")

    __table_args__ = (
        db.UniqueConstraint(
            "fulfillment_center_id", "product_id", name="uq_center_product_inventory"
        ),
        db.CheckConstraint("stock_quantity >= 0", name="ck_center_inv_stock_nonneg"),
        db.CheckConstraint(
            "reserved_quantity >= 0", name="ck_center_inv_reserved_nonneg"
        ),
        db.CheckConstraint(
            "allocated_quantity >= 0", name="ck_center_inv_allocated_nonneg"
        ),
        db.CheckConstraint(
            "damaged_quantity >= 0", name="ck_center_inv_damaged_nonneg"
        ),
        db.CheckConstraint(
            "quarantined_quantity >= 0", name="ck_center_inv_quarantined_nonneg"
        ),
        db.CheckConstraint(
            "in_transit_quantity >= 0", name="ck_center_inv_transit_nonneg"
        ),
    )

    @property
    def available_quantity(self) -> int:
        return max(
            0,
            int(self.stock_quantity or 0)
            - int(self.reserved_quantity or 0)
            - int(self.allocated_quantity or 0),
        )

    def to_dict(self) -> dict:
        avail = self.available_quantity
        reorder = int(self.reorder_level or 0)
        quarantined = int(self.quarantined_quantity or 0)
        return {
            "id": self.id,
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_name": self.fulfillment_center.name if self.fulfillment_center else "",
            "fulfillment_center_code": self.fulfillment_center.code if self.fulfillment_center else "",
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "product_sku": self.product.sku if self.product and self.product.sku else "",
            "product_category": self.product.category if self.product else "",
            "stock_quantity": int(self.stock_quantity or 0),
            "reserved_quantity": int(self.reserved_quantity or 0),
            "allocated_quantity": int(self.allocated_quantity or 0),
            "damaged_quantity": int(self.damaged_quantity or 0),
            "quarantined_quantity": quarantined,
            "physical_total": int(self.stock_quantity or 0) + quarantined,
            "in_transit_quantity": int(self.in_transit_quantity or 0),
            "available_quantity": avail,
            "reorder_level": reorder,
            "is_low_stock": avail <= reorder,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class DeliveryPartner(db.Model):
    __tablename__ = "delivery_partners"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), unique=True, nullable=False)
    vehicle_type = db.Column(db.String(40), nullable=False, default="Two-Wheeler")
    vehicle_number = db.Column(db.String(40), nullable=True)
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = db.Column(db.String(30), nullable=False, default="Available", index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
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
    fulfillment_center = db.relationship(
        "FulfillmentCenter", back_populates="delivery_partners"
    )
    attempts = db.relationship(
        "DeliveryAttempt",
        back_populates="delivery_partner",
        cascade="all, delete-orphan",
        order_by="DeliveryAttempt.attempted_at.desc()",
    )

    def to_dict(self, include_contact: bool = True) -> dict:
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "vehicle_type": self.vehicle_type,
            "vehicle_number": self.vehicle_number or "",
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_name": self.fulfillment_center.name if self.fulfillment_center else "",
            "status": self.status,
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_contact:
            data["phone"] = self.phone
            data["email"] = self.user.email if self.user else ""
        return data


class PurchaseOrder(db.Model):
    __tablename__ = "purchase_orders"

    id = db.Column(db.Integer, primary_key=True)
    po_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    supplier_id = db.Column(
        db.Integer,
        db.ForeignKey("suppliers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    quantity = db.Column(db.Integer, nullable=False)
    received_quantity = db.Column(db.Integer, nullable=False, default=0)
    unit_cost = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    expected_delivery_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Draft", index=True)
    notes = db.Column(db.String(300), nullable=True)
    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )
    received_at = db.Column(db.DateTime, nullable=True)

    supplier = db.relationship("Supplier", back_populates="purchase_orders")
    fulfillment_center = db.relationship("FulfillmentCenter")
    product = db.relationship("Product")

    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_po_qty_pos"),
        db.CheckConstraint("received_quantity >= 0", name="ck_po_rec_nonneg"),
        db.CheckConstraint("unit_cost >= 0", name="ck_po_cost_nonneg"),
    )

    def to_dict(self) -> dict:
        qty = int(self.quantity)
        rec = int(self.received_quantity or 0)
        return {
            "id": self.id,
            "po_number": self.po_number,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier.name if self.supplier else "",
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_name": self.fulfillment_center.name if self.fulfillment_center else "",
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "quantity": qty,
            "received_quantity": rec,
            "outstanding_quantity": max(0, qty - rec),
            "unit_cost": float(self.unit_cost or 0),
            "total_cost": round(float(self.unit_cost or 0) * qty, 2),
            "expected_delivery_date": self.expected_delivery_date.isoformat() if self.expected_delivery_date else None,
            "status": self.status,
            "notes": self.notes or "",
            "approved_by_user_id": self.approved_by_user_id,
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "received_at": self.received_at.isoformat() if self.received_at else None,
        }


class StockMovement(db.Model):
    __tablename__ = "stock_movements"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    change_amount = db.Column(db.Integer, nullable=False)
    previous_quantity = db.Column(db.Integer, nullable=True)
    new_quantity = db.Column(db.Integer, nullable=True)
    balance_after = db.Column(db.Integer, nullable=False)
    movement_type = db.Column(db.String(40), nullable=False, index=True)
    reference_type = db.Column(db.String(40), nullable=True)
    reference_id = db.Column(db.String(60), nullable=True)
    reason = db.Column(db.String(255), nullable=True)
    notes = db.Column(db.String(255), nullable=True)
    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )

    product = db.relationship("Product")
    fulfillment_center = db.relationship("FulfillmentCenter")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "product_name": self.product.name if self.product else "",
            "fulfillment_center_id": self.fulfillment_center_id,
            "fulfillment_center_code": self.fulfillment_center.code if self.fulfillment_center else "GLOBAL",
            "change_amount": int(self.change_amount),
            "previous_quantity": self.previous_quantity,
            "new_quantity": self.new_quantity,
            "balance_after": int(self.balance_after),
            "movement_type": self.movement_type,
            "reference_type": self.reference_type or "",
            "reference_id": self.reference_id or "",
            "reason": self.reason or "",
            "notes": self.notes or "",
            "created_by_user_id": self.created_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Banner(db.Model):
    __tablename__ = "banners"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    subtitle = db.Column(db.String(300), nullable=True)
    image_url = db.Column(db.String(500), nullable=False)
    target_url = db.Column(db.String(300), nullable=False, default="/shop")
    placement = db.Column(db.String(40), nullable=False, default="hero", index=True)
    badge_text = db.Column(db.String(60), nullable=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    starts_at = db.Column(db.DateTime, nullable=True)
    ends_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "subtitle": self.subtitle or "",
            "image_url": self.image_url,
            "target_url": self.target_url,
            "placement": self.placement,
            "badge_text": self.badge_text or "",
            "sort_order": int(self.sort_order or 0),
            "is_active": bool(self.is_active),
        }


class NewsletterSubscriber(db.Model):
    __tablename__ = "newsletter_subscribers"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    source = db.Column(db.String(60), nullable=False, default="homepage")
    subscribed_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    unsubscribed_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "is_active": bool(self.is_active),
            "source": self.source,
            "subscribed_at": self.subscribed_at.isoformat() if self.subscribed_at else None,
        }


class OrderStatusHistory(db.Model):
    __tablename__ = "order_status_history"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_status = db.Column(db.String(30), nullable=True)
    to_status = db.Column(db.String(30), nullable=False, index=True)
    note = db.Column(db.String(255), nullable=True)
    changed_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    order = db.relationship("Order", back_populates="status_history")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "from_status": self.from_status or "",
            "to_status": self.to_status,
            "note": self.note or "",
            "changed_by_user_id": self.changed_by_user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class DeliveryAttempt(db.Model):
    __tablename__ = "delivery_attempts"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    delivery_partner_id = db.Column(
        db.Integer,
        db.ForeignKey("delivery_partners.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    attempt_number = db.Column(db.Integer, nullable=False, default=1)
    outcome = db.Column(db.String(40), nullable=False, index=True)
    failure_reason = db.Column(db.String(255), nullable=True)
    proof_note = db.Column(db.String(255), nullable=True)
    proof_code = db.Column(db.String(60), nullable=True)
    attempted_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    order = db.relationship("Order", back_populates="delivery_attempts")
    delivery_partner = db.relationship("DeliveryPartner", back_populates="attempts")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "delivery_partner_id": self.delivery_partner_id,
            "delivery_partner_name": self.delivery_partner.name if self.delivery_partner else "",
            "attempt_number": int(self.attempt_number or 1),
            "outcome": self.outcome,
            "failure_reason": self.failure_reason or "",
            "proof_note": self.proof_note or "",
            "proof_code": self.proof_code or "",
            "attempted_at": self.attempted_at.isoformat() if self.attempted_at else None,
        }


class StoreTaxSetting(db.Model):
    __tablename__ = "tax_settings"

    id = db.Column(db.Integer, primary_key=True)
    seller_state = db.Column(db.String(80), nullable=False, default="Karnataka")
    seller_gstin = db.Column(db.String(30), nullable=True)
    default_gst_rate = db.Column(db.Numeric(5, 2), nullable=False, default=0.00)
    prices_tax_inclusive = db.Column(db.Boolean, nullable=False, default=True)
    reservation_ttl_minutes = db.Column(db.Integer, nullable=False, default=15)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "seller_state": self.seller_state or "Karnataka",
            "seller_gstin": self.seller_gstin or "",
            "default_gst_rate": float(self.default_gst_rate or 0),
            "prices_tax_inclusive": bool(self.prices_tax_inclusive),
            "reservation_ttl_minutes": int(self.reservation_ttl_minutes or 15),
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class InventoryReservation(db.Model):
    __tablename__ = "inventory_reservations"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    variant_id = db.Column(
        db.Integer,
        db.ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    fulfillment_center_id = db.Column(
        db.Integer,
        db.ForeignKey("fulfillment_centers.id", ondelete="SET NULL"),
        nullable=True,
    )
    quantity = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="reserved", index=True)
    expires_at = db.Column(db.DateTime, nullable=True, index=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        nullable=True,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.CheckConstraint("quantity > 0", name="ck_inv_res_qty_pos"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_id": self.order_id,
            "product_id": self.product_id,
            "variant_id": self.variant_id,
            "fulfillment_center_id": self.fulfillment_center_id,
            "quantity": int(self.quantity),
            "status": self.status,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
