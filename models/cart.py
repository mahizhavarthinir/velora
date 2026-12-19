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
    variant_id = db.Column(
        db.Integer,
        db.ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    selected_variant = db.Column(db.String(120), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    user = db.relationship("User", back_populates="cart_items")
    product = db.relationship("Product", lazy="joined")
    variant_obj = db.relationship("ProductVariant", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_cart_user_product"),
        db.CheckConstraint("quantity > 0", name="ck_cart_qty_pos"),
    )

    def to_dict(self) -> dict:
        base_price = self.product.effective_price if self.product else 0.0
        delta = float(self.variant_obj.price_delta or 0) if self.variant_obj else 0.0
        unit_price = round(max(0.0, base_price + delta), 2)
        eff_stock = (
            int(self.variant_obj.stock or 0)
            if self.variant_obj
            else (self.product.stock if self.product else 0)
        )
        return {
            "id": self.id,
            "product_id": self.product_id,
            "variant_id": self.variant_id,
            "variant_sku": self.variant_obj.sku if self.variant_obj and self.variant_obj.sku else "",
            "name": self.product.name if self.product else "Unavailable Product",
            "price": unit_price,
            "original_price": float(self.product.original_price)
            if self.product and self.product.original_price is not None
            else None,
            "image": (
                self.variant_obj.image_url
                if self.variant_obj and self.variant_obj.image_url
                else (self.product.image if self.product else "")
            ),
            "category": self.product.category if self.product else "",
            "stock": eff_stock,
            "selected_variant": self.selected_variant or (self.variant_obj.variant_name if self.variant_obj else "Standard"),
            "quantity": self.quantity,
            "line_total": round(unit_price * self.quantity, 2),
        }
