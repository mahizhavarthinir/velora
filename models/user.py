from datetime import datetime, timezone
from database import db, bcrypt


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="customer")
    phone = db.Column(db.String(40), nullable=True)
    mobile_number = db.Column(db.String(20), unique=True, nullable=True, index=True)
    is_mobile_verified = db.Column(db.Boolean, nullable=False, default=False)
    sms_opt_in = db.Column(db.Boolean, nullable=False, default=False)
    delivery_pincode = db.Column(db.String(10), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    session_version = db.Column(db.Integer, nullable=False, default=1)
    loyalty_points = db.Column(db.Integer, nullable=False, default=100)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True
    )

    orders = db.relationship(
        "Order",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="Order.created_at.desc()",
    )
    cart_items = db.relationship(
        "CartItem",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    addresses = db.relationship(
        "Address",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="Address.is_default.desc(), Address.created_at.desc()",
    )
    wishlist_items = db.relationship(
        "WishlistItem",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    notifications = db.relationship(
        "Notification",
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="Notification.created_at.desc()",
    )

    __table_args__ = (
        db.CheckConstraint(
            "role IN ('customer', 'admin', 'delivery_partner')",
            name="ck_users_role",
        ),
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = bcrypt.generate_password_hash(raw_password).decode("utf-8")

    def check_password(self, raw_password: str) -> bool:
        return bcrypt.check_password_hash(self.password_hash, raw_password)

    def to_dict(self, include_stats: bool = False) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "phone": self.phone or "",
            "mobile_number": self.mobile_number or self.phone or "",
            "is_mobile_verified": bool(self.is_mobile_verified),
            "sms_opt_in": bool(self.sms_opt_in),
            "delivery_pincode": self.delivery_pincode or "",
            "is_active": bool(self.is_active),
            "session_version": int(self.session_version or 1),
            "loyalty_points": int(self.loyalty_points or 0),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_stats:
            data["order_count"] = len(self.orders)
            data["total_spent"] = round(
                sum(
                    float(o.total_amount)
                    for o in self.orders
                    if o.status != "Cancelled"
                ),
                2,
            )
        return data
