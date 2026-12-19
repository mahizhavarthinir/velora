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


class Brand(db.Model):
    __tablename__ = "brands"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    logo_url = db.Column(db.String(500), nullable=True)
    banner_url = db.Column(db.String(500), nullable=True)
    manufacturer = db.Column(db.String(140), nullable=True)
    description = db.Column(db.String(300), nullable=True)
    is_featured = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    products = db.relationship("Product", back_populates="brand_obj")

    def to_dict(self, product_count: int | None = None) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "logo_url": self.logo_url or "",
            "banner_url": self.banner_url or "",
            "manufacturer": self.manufacturer or self.name,
            "description": self.description or "",
            "is_featured": bool(self.is_featured),
            "is_active": bool(self.is_active),
            "sort_order": int(self.sort_order or 0),
        }
        if product_count is not None:
            data["product_count"] = product_count
        return data


class ProductImage(db.Model):
    __tablename__ = "product_images"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    image_url = db.Column(db.String(500), nullable=False)
    alt_text = db.Column(db.String(180), nullable=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    product = db.relationship("Product", back_populates="image_records")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "image_url": self.image_url,
            "alt_text": self.alt_text or "",
            "sort_order": self.sort_order,
            "is_primary": bool(self.is_primary),
        }


class ProductVariant(db.Model):
    __tablename__ = "product_variants"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku = db.Column(db.String(80), nullable=True)
    variant_name = db.Column(db.String(120), nullable=False)
    shade = db.Column(db.String(80), nullable=True)
    color = db.Column(db.String(60), nullable=True)
    size = db.Column(db.String(60), nullable=True)
    volume = db.Column(db.String(60), nullable=True)
    model = db.Column(db.String(80), nullable=True)
    price_delta = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    stock = db.Column(db.Integer, nullable=False, default=0)
    image_url = db.Column(db.String(500), nullable=True)

    product = db.relationship("Product", back_populates="variant_records")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "sku": self.sku or "",
            "variant_name": self.variant_name,
            "shade": self.shade or "",
            "color": self.color or "",
            "size": self.size or "",
            "volume": self.volume or "",
            "model": self.model or "",
            "price_delta": float(self.price_delta or 0),
            "stock": int(self.stock or 0),
            "image_url": self.image_url or "",
        }


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False, index=True)
    brand = db.Column(db.String(80), nullable=True, index=True)
    brand_id = db.Column(
        db.Integer, db.ForeignKey("brands.id", ondelete="SET NULL"), nullable=True, index=True
    )
    manufacturer = db.Column(db.String(140), nullable=True)
    sku = db.Column(db.String(60), nullable=True, index=True)
    gtin_barcode = db.Column(db.String(64), nullable=True, index=True)
    country_of_origin = db.Column(db.String(80), nullable=True)
    hsn_code = db.Column(db.String(20), nullable=True)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=True)
    tax_inclusive = db.Column(db.Boolean, nullable=False, default=True)
    verification_status = db.Column(db.String(30), nullable=False, default="unverified")
    supplier_id = db.Column(
        db.Integer, db.ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    description = db.Column(db.Text, nullable=False)
    ingredients = db.Column(db.Text, nullable=True)
    benefits = db.Column(db.Text, nullable=True)
    how_to_use = db.Column(db.Text, nullable=True)
    skin_type = db.Column(db.String(120), nullable=True)
    hair_type = db.Column(db.String(120), nullable=True)
    specifications = db.Column(db.Text, nullable=True)  # JSON dict of verified specs
    data_source = db.Column(db.String(60), nullable=True)
    price = db.Column(db.Numeric(10, 2), nullable=False)
    mrp = db.Column(db.Numeric(10, 2), nullable=True)
    original_price = db.Column(db.Numeric(10, 2), nullable=True)
    image = db.Column(db.String(500), nullable=False)
    gallery_images = db.Column(db.Text, nullable=True)  # JSON list of image URLs
    category = db.Column(db.String(80), nullable=False, index=True)
    subcategory = db.Column(db.String(80), nullable=True, index=True)
    variants = db.Column(db.Text, nullable=True)  # JSON {"colors": [], "sizes": [], "models": []}
    stock = db.Column(db.Integer, nullable=False, default=0)
    reserved_stock = db.Column(db.Integer, nullable=False, default=0)
    damaged_quarantine_stock = db.Column(db.Integer, nullable=False, default=0)
    rating = db.Column(db.Numeric(3, 2), nullable=True)
    review_count = db.Column(db.Integer, nullable=False, default=0)
    is_rating_verified = db.Column(db.Boolean, nullable=False, default=False)
    image_needs_review = db.Column(db.Boolean, nullable=False, default=False)
    is_featured = db.Column(db.Boolean, nullable=False, default=False)
    is_new_arrival = db.Column(db.Boolean, nullable=False, default=False)
    is_best_seller = db.Column(db.Boolean, nullable=False, default=False)
    is_flash_sale = db.Column(db.Boolean, nullable=False, default=False)
    flash_sale_price = db.Column(db.Numeric(10, 2), nullable=True)
    flash_sale_ends_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    brand_obj = db.relationship("Brand", back_populates="products")
    supplier = db.relationship("Supplier", back_populates="products")
    image_records = db.relationship(
        "ProductImage",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductImage.sort_order.asc()",
    )
    variant_records = db.relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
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
        for rec in getattr(self, "image_records", []) or []:
            if rec.image_url and rec.image_url not in imgs:
                imgs.append(rec.image_url)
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

    def get_specifications(self) -> dict:
        if not self.specifications:
            return {}
        try:
            parsed = json.loads(self.specifications)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def get_variants(self) -> dict:
        default_variants = {"colors": ["Signature"], "sizes": ["Standard"], "models": []}
        if self.variants:
            try:
                parsed = json.loads(self.variants)
                if isinstance(parsed, dict):
                    return {
                        "colors": parsed.get("colors") or ["Signature"],
                        "sizes": parsed.get("sizes") or ["Standard"],
                        "models": parsed.get("models") or [],
                    }
            except Exception:
                pass
        v_recs = getattr(self, "variant_records", []) or []
        if v_recs:
            colors = list(dict.fromkeys(v.color for v in v_recs if v.color))
            sizes = list(dict.fromkeys(v.size for v in v_recs if v.size))
            models = list(dict.fromkeys(v.model for v in v_recs if v.model))
            return {
                "colors": colors or ["Signature"],
                "sizes": sizes or ["Standard"],
                "models": models,
            }
        return default_variants

    @property
    def available_stock(self) -> int:
        return max(0, int(self.stock or 0) - int(self.reserved_stock or 0))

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
        has_verified_rating = bool(
            (self.is_rating_verified and self.rating is not None)
            or (self.review_count and self.review_count > 0 and self.rating is not None)
        )
        return {
            "id": self.id,
            "name": self.name,
            "brand": self.brand or "VELORA",
            "brand_slug": self.brand_obj.slug if self.brand_obj else "",
            "manufacturer": self.manufacturer or self.brand or "VELORA Commerce",
            "sku": self.sku or f"VLR-{self.id:05d}",
            "gtin_barcode": self.gtin_barcode or None,
            "country_of_origin": self.country_of_origin or None,
            "hsn_code": self.hsn_code or "",
            "gst_rate": float(self.gst_rate) if self.gst_rate is not None else None,
            "tax_inclusive": bool(self.tax_inclusive),
            "tax_verified": self.gst_rate is not None,
            "verification_status": self.verification_status or "unverified",
            "supplier_id": self.supplier_id,
            "description": self.description,
            "ingredients": self.ingredients or "",
            "benefits": self.benefits or "",
            "how_to_use": self.how_to_use or "",
            "skin_type": self.skin_type or "",
            "hair_type": self.hair_type or "",
            "specifications": self.get_specifications(),
            "data_source": self.data_source or "Curated Catalog",
            "price": eff_price,
            "mrp": float(self.mrp) if self.mrp is not None else None,
            "base_price": float(self.price),
            "original_price": compare_price,
            "discount_percent": self.discount_percent,
            "image": self.image,
            "gallery_images": self.get_gallery(),
            "category": self.category,
            "subcategory": self.subcategory or self.category,
            "variants": self.get_variants(),
            "variant_items": [v.to_dict() for v in (self.variant_records or [])],
            "stock": self.stock,
            "reserved_stock": int(self.reserved_stock or 0),
            "damaged_quarantine_stock": int(self.damaged_quarantine_stock or 0),
            "available_stock": self.available_stock,
            "in_stock": self.available_stock > 0,
            "is_rating_verified": has_verified_rating,
            "image_needs_review": bool(self.image_needs_review),
            "rating": float(self.rating) if has_verified_rating else None,
            "review_count": int(self.review_count or 0) if has_verified_rating else 0,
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


class BeautyCollection(db.Model):
    __tablename__ = "beauty_collections"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    slug = db.Column(db.String(140), unique=True, nullable=False, index=True)
    subtitle = db.Column(db.String(220), nullable=True)
    description = db.Column(db.Text, nullable=True)
    banner_url = db.Column(db.String(500), nullable=True)
    target_subcategory = db.Column(db.String(80), nullable=True)
    product_ids = db.Column(db.Text, nullable=True)  # JSON list of curated product IDs
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    def get_product_ids(self) -> list[int]:
        if not self.product_ids:
            return []
        try:
            parsed = json.loads(self.product_ids)
            return [int(x) for x in parsed if str(x).isdigit()] if isinstance(parsed, list) else []
        except Exception:
            return [int(x.strip()) for x in self.product_ids.split(",") if x.strip().isdigit()]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "subtitle": self.subtitle or "",
            "description": self.description or "",
            "banner_url": self.banner_url or "",
            "target_subcategory": self.target_subcategory or "",
            "product_ids": self.get_product_ids(),
            "is_active": bool(self.is_active),
            "sort_order": int(self.sort_order or 0),
        }


class FrequentlyBoughtAssociation(db.Model):
    __tablename__ = "frequently_bought_associations"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    associated_product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    product = db.relationship("Product", foreign_keys=[product_id])
    associated_product = db.relationship("Product", foreign_keys=[associated_product_id])

    __table_args__ = (
        db.UniqueConstraint(
            "product_id", "associated_product_id", name="uq_fbt_product_assoc"
        ),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "associated_product_id": self.associated_product_id,
            "sort_order": int(self.sort_order or 0),
            "associated_product": (
                self.associated_product.to_dict() if self.associated_product else None
            ),
        }
