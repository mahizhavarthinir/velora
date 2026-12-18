import json
from datetime import datetime, timezone
from database import db


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.String(300), nullable=True)
    image = db.Column(db.String(500), nullable=True)
    subcategories = db.Column(db.Text, nullable=True)  # JSON list of subcategory names
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def get_subcategories(self) -> list[str]:
        if not self.subcategories:
            return []
        try:
            parsed = json.loads(self.subcategories)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return [s.strip() for s in self.subcategories.split(",") if s.strip()]

    def to_dict(self, product_count: int | None = None) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "description": self.description or "",
            "image": self.image or "/static/images/prod-headphones.jpg",
            "subcategories": self.get_subcategories(),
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
    gallery_images = db.Column(db.Text, nullable=True)  # JSON list of image URLs
    category = db.Column(db.String(80), nullable=False, index=True)
    subcategory = db.Column(db.String(80), nullable=True, index=True)
    variants = db.Column(db.Text, nullable=True)  # JSON {"colors": [], "sizes": []}
    stock = db.Column(db.Integer, nullable=False, default=0)
    rating = db.Column(db.Numeric(3, 2), nullable=False, default=4.8)
    review_count = db.Column(db.Integer, nullable=False, default=0)
    is_featured = db.Column(db.Boolean, nullable=False, default=False)
    is_new_arrival = db.Column(db.Boolean, nullable=False, default=False)
    is_best_seller = db.Column(db.Boolean, nullable=False, default=False)
    is_flash_sale = db.Column(db.Boolean, nullable=False, default=False)
    flash_sale_price = db.Column(db.Numeric(10, 2), nullable=True)
    flash_sale_ends_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    reviews = db.relationship(
        "Review",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="Review.created_at.desc()",
    )

    __table_args__ = (
        db.CheckConstraint("price >= 0", name="ck_products_price_nonneg"),
        db.CheckConstraint("stock >= 0", name="ck_products_stock_nonneg"),
    )

    def get_gallery(self) -> list[str]:
        imgs = [self.image] if self.image else []
        if self.gallery_images:
            try:
                parsed = json.loads(self.gallery_images)
                if isinstance(parsed, list):
                    for item in parsed:
                        if item and item not in imgs:
                            imgs.append(item)
            except Exception:
                for item in self.gallery_images.split(","):
                    clean = item.strip()
                    if clean and clean not in imgs:
                        imgs.append(clean)
        return imgs

    def get_variants(self) -> dict:
        default_variants = {"colors": ["Signature"], "sizes": ["Standard"]}
        if not self.variants:
            return default_variants
        try:
            parsed = json.loads(self.variants)
            if isinstance(parsed, dict):
                return {
                    "colors": parsed.get("colors") or ["Signature"],
                    "sizes": parsed.get("sizes") or ["Standard"],
                }
        except Exception:
            pass
        return default_variants

    @property
    def active_flash_sale(self) -> bool:
        if not self.is_flash_sale or self.flash_sale_price is None:
            return False
        if self.flash_sale_ends_at:
            end_dt = self.flash_sale_ends_at
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
            if end_dt <= datetime.now(timezone.utc):
                return False
        return float(self.flash_sale_price) < float(self.price)

    @property
    def effective_price(self) -> float:
        if self.active_flash_sale:
            return float(self.flash_sale_price)
        return float(self.price)

    @property
    def discount_percent(self) -> int:
        base_compare = (
            float(self.original_price)
            if self.original_price and float(self.original_price) > self.effective_price
            else (float(self.price) if self.active_flash_sale else 0.0)
        )
        if base_compare > self.effective_price and base_compare > 0:
            pct = ((base_compare - self.effective_price) / base_compare) * 100
            return max(1, round(pct))
        return 0

    def to_dict(self) -> dict:
        eff_price = self.effective_price
        compare_price = (
            float(self.original_price)
            if self.original_price is not None
            else (float(self.price) if self.active_flash_sale else None)
        )
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "price": eff_price,
            "base_price": float(self.price),
            "original_price": compare_price,
            "discount_percent": self.discount_percent,
            "image": self.image,
            "gallery_images": self.get_gallery(),
            "category": self.category,
            "subcategory": self.subcategory or self.category,
            "variants": self.get_variants(),
            "stock": self.stock,
            "in_stock": self.stock > 0,
            "rating": float(self.rating) if self.rating is not None else 4.8,
            "review_count": self.review_count or 0,
            "is_featured": bool(self.is_featured),
            "is_new_arrival": bool(self.is_new_arrival),
            "is_best_seller": bool(self.is_best_seller),
            "is_flash_sale": bool(self.active_flash_sale),
            "flash_sale_price": float(self.flash_sale_price)
            if self.flash_sale_price is not None
            else None,
            "flash_sale_ends_at": self.flash_sale_ends_at.isoformat()
            if self.flash_sale_ends_at
            else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
