from datetime import datetime, timezone
from database import db


class CartItem(db.Model):
    __tablename__ = "cart_items"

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
    quantity = db.Column(db.Integer, nullable=False, default=1)
    selected_variant = db.Column(db.String(120), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    user = db.relationship("User", back_populates="cart_items")
    product = db.relationship("Product", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_cart_user_product"),
        db.CheckConstraint("quantity > 0", name="ck_cart_qty_pos"),
    )

    def to_dict(self) -> dict:
        unit_price = self.product.effective_price if self.product else 0.0
        return {
            "id": self.id,
            "product_id": self.product_id,
            "name": self.product.name if self.product else "Unavailable Product",
            "price": unit_price,
            "original_price": float(self.product.original_price)
            if self.product and self.product.original_price is not None
            else None,
            "image": self.product.image if self.product else "",
            "category": self.product.category if self.product else "",
            "stock": self.product.stock if self.product else 0,
            "selected_variant": self.selected_variant or "Standard",
            "quantity": self.quantity,
            "line_total": round(unit_price * self.quantity, 2),
        }
