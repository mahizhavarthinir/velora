from datetime import datetime, timezone
from database import db


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.String(300), nullable=True)
    image = db.Column(db.String(500), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self, product_count: int | None = None) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "description": self.description or "",
            "image": self.image or "/static/images/prod-headphones.jpg",
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if product_count is not None:
            data["product_count"] = product_count
        return data


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    original_price = db.Column(db.Numeric(10, 2), nullable=True)
    image = db.Column(db.String(500), nullable=False)
    category = db.Column(db.String(80), nullable=False, index=True)
    stock = db.Column(db.Integer, nullable=False, default=0)
    rating = db.Column(db.Numeric(3, 2), nullable=False, default=4.8)
    review_count = db.Column(db.Integer, nullable=False, default=0)
    is_featured = db.Column(db.Boolean, nullable=False, default=False)
    is_new_arrival = db.Column(db.Boolean, nullable=False, default=False)
    is_best_seller = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        db.CheckConstraint("price >= 0", name="ck_products_price_nonneg"),
        db.CheckConstraint("stock >= 0", name="ck_products_stock_nonneg"),
    )

    @property
    def discount_percent(self) -> int:
        if self.original_price and float(self.original_price) > float(self.price):
            pct = (
                (float(self.original_price) - float(self.price))
                / float(self.original_price)
            ) * 100
            return max(1, round(pct))
        return 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "price": float(self.price),
            "original_price": float(self.original_price)
            if self.original_price is not None
            else None,
            "discount_percent": self.discount_percent,
            "image": self.image,
            "category": self.category,
            "stock": self.stock,
            "in_stock": self.stock > 0,
            "rating": float(self.rating) if self.rating is not None else 4.8,
            "review_count": self.review_count or 0,
            "is_featured": bool(self.is_featured),
            "is_new_arrival": bool(self.is_new_arrival),
            "is_best_seller": bool(self.is_best_seller),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
