"""Phase 10E Beauty & Personal Care Hub, Brand Showcases, Variants, Collections & FBT Admin routes."""
import json
from decimal import Decimal, InvalidOperation
from flask import Blueprint, abort, current_app, jsonify, render_template, request
from sqlalchemy import or_
from database import db
from models.operations import Banner
from models.product import (
    BeautyCollection,
    Brand,
    Category,
    FrequentlyBoughtAssociation,
    Product,
    ProductVariant,
)
from services.auth_service import admin_required, get_current_user
from services.currency_service import get_active_currency, get_inr_to_usd_info
from services.security_service import record_audit_log

beauty_bp = Blueprint("beauty", __name__)

BEAUTY_SUBHUBS = [
    {"key": "Makeup", "label": "Makeup", "keywords": ("makeup", "lipstick", "mascara", "foundation", "kajal", "eyeshadow", "blush", "concealer", "liner")},
    {"key": "Skincare", "label": "Skincare", "keywords": ("skincare", "serum", "moistur", "cleanser", "sunscreen", "cream", "toner", "mask", "vitamin c")},
    {"key": "Hair Care", "label": "Haircare", "keywords": ("hair", "shampoo", "conditioner", "scalp", "hair oil", "keratin")},
    {"key": "Fragrances", "label": "Fragrance", "keywords": ("fragrance", "perfume", "eau de", "cologne", "mist", "deodorant")},
    {"key": "Bath and Body", "label": "Bath & Body", "keywords": ("bath", "body wash", "lotion", "scrub", "soap", "shower")},
    {"key": "Personal Care", "label": "Personal Care", "keywords": ("personal", "hygiene", "oral", "sanitizer", "deodorant", "care")},
    {"key": "Men's Grooming", "label": "Men's Grooming", "keywords": ("men", "beard", "shave", "razor", "trimmer", "grooming", "aftershave")},
]


def _slugify(text_val: str) -> str:
    clean = "".join(ch if ch.isalnum() else " " for ch in (text_val or "").lower())
    return "-".join(clean.split())


def _beauty_base_query():
    return Product.query.filter(Product.category == "Beauty & Personal Care")


def _filter_subhub(products: list[Product], sub_key: str) -> list[Product]:
    meta = next((s for s in BEAUTY_SUBHUBS if s["key"].lower() == sub_key.lower()), None)
    kws = meta["keywords"] if meta else (sub_key.lower(),)
    matched = []
    for p in products:
        sub = (p.subcategory or "").lower()
        hay = f"{sub} {p.name.lower()} {p.description.lower()}"
        if sub_key.lower() in sub or any(k in hay for k in kws):
            matched.append(p)
    return matched


@beauty_bp.route("/beauty")
def beauty_hub_page():
    """Dedicated Beauty & Personal Care hub backed by real MySQL catalogue & collections."""
    active_sub = (request.args.get("subcategory") or "").strip()
    all_beauty = (
        _beauty_base_query()
        .order_by(Product.created_at.desc(), Product.id.desc())
        .all()
    )

    beauty_banners = (
        Banner.query.filter_by(is_active=True, placement="beauty")
        .order_by(Banner.sort_order.asc(), Banner.id.desc())
        .all()
    )
    collections = (
        BeautyCollection.query.filter_by(is_active=True)
        .order_by(BeautyCollection.sort_order.asc(), BeautyCollection.id.desc())
        .all()
    )

    subhub_sections = []
    for spec in BEAUTY_SUBHUBS:
        matches = _filter_subhub(all_beauty, spec["key"])
        subhub_sections.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "count": len(matches),
                "products": matches[:4],
            }
        )

    filtered_products = _filter_subhub(all_beauty, active_sub) if active_sub else all_beauty
    discounted = [p for p in filtered_products if p.discount_percent > 0][:8]
    trending = sorted(
        filtered_products,
        key=lambda p: (int(p.review_count or 0), float(p.rating or 0)),
        reverse=True,
    )[:8]
    new_arrivals = [p for p in filtered_products if p.is_new_arrival][:8] or filtered_products[:8]
    best_sellers = [p for p in filtered_products if p.is_best_seller][:8] or trending[:8]

    beauty_brand_names = {
        (p.brand or "").strip()
        for p in all_beauty
        if (p.brand or "").strip()
    }
    featured_brands = (
        Brand.query.filter(
            Brand.is_active.is_(True),
            Brand.name.in_(beauty_brand_names) if beauty_brand_names else True,
        )
        .order_by(Brand.is_featured.desc(), Brand.sort_order.asc(), Brand.name.asc())
        .limit(12)
        .all()
    )
    beauty_category = Category.query.filter_by(name="Beauty & Personal Care").first()

    return render_template(
        "beauty.html",
        beauty_banners=beauty_banners,
        beauty_category=beauty_category,
        subhub_sections=subhub_sections,
        active_subcategory=active_sub,
        beauty_offers=discounted,
        trending_beauty=trending,
        new_arrivals_beauty=new_arrivals,
        best_sellers_beauty=best_sellers,
        featured_brands=featured_brands,
        beauty_collections=collections,
        total_beauty_count=len(all_beauty),
    )


def _brand_products_query(brand: Brand, args):
    q = Product.query.filter(
        or_(
            Product.brand_id == brand.id,
            db.func.lower(Product.brand) == brand.name.lower(),
        )
    )
    search = (args.get("search") or "").strip()
    if search:
        pat = f"%{search}%"
        q = q.filter(
            or_(
                Product.name.ilike(pat),
                Product.description.ilike(pat),
                Product.sku.ilike(pat),
                Product.category.ilike(pat),
            )
        )
    category = (args.get("category") or "").strip()
    if category and category.lower() != "all":
        q = q.filter(db.func.lower(Product.category) == category.lower())

    active_curr = get_active_currency()
    fx_info = get_inr_to_usd_info()
    price_curr = (args.get("price_currency") or active_curr).strip().upper()
    fx_dec = Decimal(str(fx_info["rate_decimal"])) if fx_info.get("rate_decimal") else Decimal("0.011")

    for bound, op in (("min_price", ">="), ("max_price", "<=")):
        raw_val = args.get(bound)
        if raw_val not in (None, ""):
            val = Decimal(str(raw_val))
            if price_curr == "USD" and fx_dec > 0:
                val = (val / fx_dec).quantize(Decimal("0.01"))
            q = q.filter(Product.price >= val if op == ">=" else Product.price <= val)

    min_discount = args.get("min_discount")
    if min_discount not in (None, ""):
        pct = int(min_discount)
        if pct > 0:
            ratio = Decimal(str(1.0 - (pct / 100.0)))
            q = q.filter(
                or_(
                    db.and_(
                        Product.original_price.isnot(None),
                        Product.original_price > Product.price,
                        Product.price <= Product.original_price * ratio,
                    ),
                    db.and_(
                        Product.is_flash_sale.is_(True),
                        Product.flash_sale_price.isnot(None),
                        Product.flash_sale_price <= Product.price * ratio,
                    ),
                )
            )

    sort = (args.get("sort") or "newest").strip()
    if sort == "price_asc":
        q = q.order_by(Product.price.asc(), Product.id.asc())
    elif sort == "price_desc":
        q = q.order_by(Product.price.desc(), Product.id.desc())
    elif sort == "popular":
        q = q.order_by(Product.review_count.desc(), Product.rating.desc(), Product.id.desc())
    elif sort == "rating":
        q = q.order_by(Product.rating.desc(), Product.review_count.desc(), Product.id.desc())
    else:
        q = q.order_by(Product.created_at.desc(), Product.id.desc())
    return q


@beauty_bp.route("/brands/<slug>")
def brand_showcase_page(slug: str):
    brand = Brand.query.filter(
        db.func.lower(Brand.slug) == slug.strip().lower(),
        Brand.is_active.is_(True),
    ).first()
    if not brand:
        abort(404)

    all_brand_cats = [
        row[0]
        for row in db.session.query(Product.category)
        .filter(
            or_(
                Product.brand_id == brand.id,
                db.func.lower(Product.brand) == brand.name.lower(),
            )
        )
        .distinct()
        .order_by(Product.category.asc())
        .all()
        if row[0]
    ]

    try:
        q = _brand_products_query(brand, request.args)
    except (InvalidOperation, ValueError):
        abort(400)

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    per_page = min(60, max(1, int(request.args.get("per_page", 24) or 24)))
    pagination = q.paginate(page=page, per_page=per_page, error_out=False)

    return render_template(
        "brand.html",
        brand=brand,
        brand_categories=all_brand_cats,
        products=pagination.items,
        pagination=pagination,
    )


@beauty_bp.route("/api/brands/<slug>/products", methods=["GET"])
def api_brand_products(slug: str):
    brand = Brand.query.filter(
        db.func.lower(Brand.slug) == slug.strip().lower(),
        Brand.is_active.is_(True),
    ).first()
    if not brand:
        return jsonify({"error": "Brand not found."}), 404

    try:
        q = _brand_products_query(brand, request.args)
    except (InvalidOperation, ValueError):
        return jsonify({"error": "Invalid price or discount filter."}), 400

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    per_page = min(100, max(1, int(request.args.get("per_page", 24) or 24)))
    pagination = q.paginate(page=page, per_page=per_page, error_out=False)

    return (
        jsonify(
            {
                "brand": brand.to_dict(product_count=pagination.total),
                "products": [p.to_dict() for p in pagination.items],
                "total_products": pagination.total,
                "total_pages": pagination.pages,
                "current_page": pagination.page,
                "per_page": pagination.per_page,
            }
        ),
        200,
    )


# ----------------- Admin Beauty Console & Management APIs -----------------
@beauty_bp.route("/admin/beauty")
@admin_required
def admin_beauty_page():
    return render_template("admin/beauty.html", active_tab="beauty")


@beauty_bp.route("/api/admin/brands", methods=["GET", "POST"])
@admin_required
def api_admin_brands():
    if request.method == "GET":
        brands = Brand.query.order_by(Brand.is_featured.desc(), Brand.name.asc()).all()
        counts = {
            (b or "").lower(): cnt
            for b, cnt in db.session.query(Product.brand, db.func.count(Product.id))
            .filter(Product.brand.isnot(None))
            .group_by(Product.brand)
            .all()
        }
        return (
            jsonify(
                {
                    "brands": [
                        b.to_dict(product_count=counts.get(b.name.lower(), 0))
                        for b in brands
                    ]
                }
            ),
            200,
        )

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if len(name) < 2:
        return jsonify({"error": "Brand name must be at least 2 characters."}), 400
    if Brand.query.filter(db.func.lower(Brand.name) == name.lower()).first():
        return jsonify({"error": f"Brand '{name}' already exists."}), 409

    slug = _slugify(data.get("slug") or name) or f"brand-{Brand.query.count() + 1}"
    if Brand.query.filter_by(slug=slug).first():
        slug = f"{slug}-{Brand.query.count() + 1}"

    brand = Brand(
        name=name[:80],
        slug=slug[:100],
        logo_url=(data.get("logo_url") or "").strip()[:500] or None,
        banner_url=(data.get("banner_url") or "").strip()[:500] or None,
        manufacturer=(data.get("manufacturer") or "").strip()[:140] or None,
        description=(data.get("description") or "").strip()[:300] or None,
        is_featured=bool(data.get("is_featured", False)),
        is_active=bool(data.get("is_active", True)),
        sort_order=int(data.get("sort_order", 0) or 0),
    )
    db.session.add(brand)
    db.session.commit()
    record_audit_log(
        action="brand_created",
        target_type="brand",
        target_id=brand.id,
        details=f"name={brand.name} slug={brand.slug}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Brand created.", "brand": brand.to_dict()}), 201


@beauty_bp.route("/api/admin/brands/<int:brand_id>", methods=["PUT"])
@admin_required
def api_admin_update_brand(brand_id: int):
    brand = db.session.get(Brand, brand_id)
    if not brand:
        return jsonify({"error": "Brand not found."}), 404
    data = request.get_json(silent=True) or {}
    if "name" in data and len(str(data["name"]).strip()) >= 2:
        brand.name = str(data["name"]).strip()[:80]
    for fld, lim in (("logo_url", 500), ("banner_url", 500), ("manufacturer", 140), ("description", 300)):
        if fld in data:
            setattr(brand, fld, (data.get(fld) or "").strip()[:lim] or None)
    if "is_featured" in data:
        brand.is_featured = bool(data["is_featured"])
    if "is_active" in data:
        brand.is_active = bool(data["is_active"])
    if "sort_order" in data and data["sort_order"] not in (None, ""):
        brand.sort_order = int(data["sort_order"])
    db.session.commit()
    record_audit_log(
        action="brand_updated",
        target_type="brand",
        target_id=brand.id,
        details=f"name={brand.name} featured={brand.is_featured} active={brand.is_active}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Brand updated.", "brand": brand.to_dict()}), 200


@beauty_bp.route("/api/admin/beauty-categories", methods=["PUT"])
@admin_required
def api_admin_update_beauty_categories():
    cat = Category.query.filter_by(name="Beauty & Personal Care").first()
    if not cat:
        return jsonify({"error": "Beauty & Personal Care category not found."}), 404
    data = request.get_json(silent=True) or {}
    subs = data.get("subcategories")
    if isinstance(subs, str):
        subs = [s.strip() for s in subs.split(",") if s.strip()]
    if not isinstance(subs, list) or not subs:
        return jsonify({"error": "Provide a non-empty subcategories list."}), 400
    cat.subcategories = json.dumps([str(s).strip() for s in subs if str(s).strip()])
    if "description" in data:
        cat.description = (data.get("description") or "").strip()[:300]
    db.session.commit()
    record_audit_log(
        action="beauty_categories_updated",
        target_type="category",
        target_id=cat.id,
        details=f"subcategories={cat.subcategories}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Beauty subcategories updated.", "category": cat.to_dict()}), 200


@beauty_bp.route("/api/admin/beauty-collections", methods=["GET", "POST"])
@admin_required
def api_admin_beauty_collections():
    if request.method == "GET":
        rows = BeautyCollection.query.order_by(
            BeautyCollection.sort_order.asc(), BeautyCollection.id.desc()
        ).all()
        return jsonify({"collections": [r.to_dict() for r in rows]}), 200

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if len(name) < 2:
        return jsonify({"error": "Collection name must be at least 2 characters."}), 400
    if BeautyCollection.query.filter(db.func.lower(BeautyCollection.name) == name.lower()).first():
        return jsonify({"error": f"Collection '{name}' already exists."}), 409

    slug = _slugify(data.get("slug") or name)
    raw_pids = data.get("product_ids") or []
    if isinstance(raw_pids, str):
        raw_pids = [int(x.strip()) for x in raw_pids.split(",") if x.strip().isdigit()]
    col = BeautyCollection(
        name=name[:120],
        slug=slug[:140],
        subtitle=(data.get("subtitle") or "").strip()[:220] or None,
        description=(data.get("description") or "").strip() or None,
        banner_url=(data.get("banner_url") or "").strip()[:500] or None,
        target_subcategory=(data.get("target_subcategory") or "").strip()[:80] or None,
        product_ids=json.dumps([int(x) for x in raw_pids]) if raw_pids else None,
        is_active=bool(data.get("is_active", True)),
        sort_order=int(data.get("sort_order", 0) or 0),
    )
    db.session.add(col)
    db.session.commit()
    record_audit_log(
        action="beauty_collection_created",
        target_type="beauty_collection",
        target_id=col.id,
        details=f"name={col.name}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Beauty collection created.", "collection": col.to_dict()}), 201


@beauty_bp.route("/api/admin/beauty-collections/<int:col_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_beauty_collection_detail(col_id: int):
    col = db.session.get(BeautyCollection, col_id)
    if not col:
        return jsonify({"error": "Collection not found."}), 404
    if request.method == "DELETE":
        db.session.delete(col)
        db.session.commit()
        record_audit_log(
            action="beauty_collection_deleted",
            target_type="beauty_collection",
            target_id=col_id,
            actor_user=get_current_user(),
        )
        return jsonify({"message": "Collection deleted."}), 200

    data = request.get_json(silent=True) or {}
    for fld in ("name", "subtitle", "description", "banner_url", "target_subcategory"):
        if fld in data:
            setattr(col, fld, (data.get(fld) or "").strip() or None)
    if "product_ids" in data:
        pids = data["product_ids"]
        if isinstance(pids, str):
            pids = [int(x.strip()) for x in pids.split(",") if x.strip().isdigit()]
        col.product_ids = json.dumps([int(x) for x in pids]) if pids else None
    if "is_active" in data:
        col.is_active = bool(data["is_active"])
    db.session.commit()
    return jsonify({"message": "Collection updated.", "collection": col.to_dict()}), 200


@beauty_bp.route("/api/admin/banners", methods=["GET", "POST"])
@admin_required
def api_admin_banners():
    if request.method == "GET":
        rows = Banner.query.order_by(Banner.sort_order.asc(), Banner.id.desc()).all()
        return jsonify({"banners": [b.to_dict() for b in rows]}), 200

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    image_url = (data.get("image_url") or "").strip()
    if len(title) < 2 or not image_url:
        return jsonify({"error": "Banner title and image URL are required."}), 400
    banner = Banner(
        title=title[:160],
        subtitle=(data.get("subtitle") or "").strip()[:300] or None,
        image_url=image_url[:500],
        target_url=(data.get("target_url") or "/beauty").strip()[:300],
        placement=(data.get("placement") or "beauty").strip()[:40],
        badge_text=(data.get("badge_text") or "").strip()[:60] or None,
        sort_order=int(data.get("sort_order", 0) or 0),
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(banner)
    db.session.commit()
    record_audit_log(
        action="banner_created",
        target_type="banner",
        target_id=banner.id,
        details=f"placement={banner.placement} title={banner.title}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Banner saved.", "banner": banner.to_dict()}), 201


@beauty_bp.route("/api/admin/banners/<int:banner_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_banner_detail(banner_id: int):
    banner = db.session.get(Banner, banner_id)
    if not banner:
        return jsonify({"error": "Banner not found."}), 404
    if request.method == "DELETE":
        db.session.delete(banner)
        db.session.commit()
        return jsonify({"message": "Banner deleted."}), 200

    data = request.get_json(silent=True) or {}
    for fld in ("title", "subtitle", "image_url", "target_url", "placement", "badge_text"):
        if fld in data:
            setattr(banner, fld, (data.get(fld) or "").strip() or None)
    if "is_active" in data:
        banner.is_active = bool(data["is_active"])
    db.session.commit()
    return jsonify({"message": "Banner updated.", "banner": banner.to_dict()}), 200


@beauty_bp.route("/api/admin/products/<int:product_id>/beauty-details", methods=["PUT"])
@admin_required
def api_admin_product_beauty_details(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404
    data = request.get_json(silent=True) or {}
    for fld in (
        "ingredients",
        "benefits",
        "how_to_use",
        "skin_type",
        "hair_type",
        "manufacturer",
        "country_of_origin",
        "subcategory",
    ):
        if fld in data:
            setattr(product, fld, (data.get(fld) or "").strip() or None)
    if "specifications" in data and isinstance(data["specifications"], dict):
        product.specifications = json.dumps(data["specifications"])
    if "mrp" in data:
        product.mrp = Decimal(str(data["mrp"])) if data["mrp"] not in (None, "") else None
    db.session.commit()
    record_audit_log(
        action="product_beauty_details_updated",
        target_type="product",
        target_id=product.id,
        details=f"product={product.name[:80]}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Product beauty details updated.", "product": product.to_dict()}), 200


@beauty_bp.route("/api/admin/products/<int:product_id>/variants", methods=["GET", "POST"])
@admin_required
def api_admin_product_variants(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    if request.method == "GET":
        rows = ProductVariant.query.filter_by(product_id=product.id).order_by(ProductVariant.id.asc()).all()
        return jsonify({"variants": [v.to_dict() for v in rows]}), 200

    data = request.get_json(silent=True) or {}
    shade = (data.get("shade") or "").strip()[:80] or None
    color = (data.get("color") or "").strip()[:60] or None
    size = (data.get("size") or "").strip()[:60] or None
    volume = (data.get("volume") or "").strip()[:60] or None
    label_parts = [p for p in (shade or color, size or volume) if p]
    vname = (data.get("variant_name") or " / ".join(label_parts)).strip()
    if len(vname) < 1:
        return jsonify({"error": "Variant name or shade/size/volume is required."}), 400

    try:
        stock = max(0, int(data.get("stock", 0) or 0))
        price_delta = Decimal(str(data.get("price_delta", 0) or 0))
    except Exception:
        return jsonify({"error": "Invalid variant stock or price_delta."}), 400

    variant = ProductVariant(
        product_id=product.id,
        sku=(data.get("sku") or "").strip()[:80] or None,
        variant_name=vname[:120],
        shade=shade,
        color=color,
        size=size,
        volume=volume,
        model=(data.get("model") or "").strip()[:80] or None,
        price_delta=price_delta,
        stock=stock,
        image_url=(data.get("image_url") or "").strip()[:500] or None,
    )
    db.session.add(variant)
    db.session.flush()
    all_vars = ProductVariant.query.filter_by(product_id=product.id).all()
    if len(all_vars) > 1 or product.stock == 0:
        product.stock = sum(max(0, int(v.stock or 0)) for v in all_vars)
    db.session.commit()

    record_audit_log(
        action="product_variant_created",
        target_type="product_variant",
        target_id=variant.id,
        details=f"product_id={product.id} sku={variant.sku or ''} stock={variant.stock}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Variant added.", "variant": variant.to_dict(), "product_stock": product.stock}), 201


@beauty_bp.route("/api/admin/variants/<int:variant_id>", methods=["PUT", "DELETE"])
@admin_required
def api_admin_variant_detail(variant_id: int):
    variant = db.session.get(ProductVariant, variant_id)
    if not variant:
        return jsonify({"error": "Variant not found."}), 404
    product = variant.product

    if request.method == "DELETE":
        pid = variant.product_id
        db.session.delete(variant)
        db.session.flush()
        if product:
            rem = ProductVariant.query.filter_by(product_id=pid).all()
            if rem:
                product.stock = sum(max(0, int(v.stock or 0)) for v in rem)
        db.session.commit()
        return jsonify({"message": "Variant deleted."}), 200

    data = request.get_json(silent=True) or {}
    for fld in ("sku", "variant_name", "shade", "color", "size", "volume", "image_url"):
        if fld in data:
            setattr(variant, fld, (data.get(fld) or "").strip() or None)
    if "stock" in data:
        variant.stock = max(0, int(data["stock"]))
    if "price_delta" in data:
        variant.price_delta = Decimal(str(data["price_delta"]))
    db.session.flush()
    if product:
        rem = ProductVariant.query.filter_by(product_id=product.id).all()
        if rem:
            product.stock = sum(max(0, int(v.stock or 0)) for v in rem)
    db.session.commit()
    return jsonify({"message": "Variant updated.", "variant": variant.to_dict()}), 200


@beauty_bp.route("/api/admin/products/<int:product_id>/fbt", methods=["GET", "POST"])
@admin_required
def api_admin_product_fbt(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    if request.method == "GET":
        rows = (
            FrequentlyBoughtAssociation.query.filter_by(product_id=product.id)
            .order_by(FrequentlyBoughtAssociation.sort_order.asc(), FrequentlyBoughtAssociation.id.asc())
            .all()
        )
        return jsonify({"associations": [r.to_dict() for r in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        assoc_pid = int(data.get("associated_product_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid associated_product_id is required."}), 400
    if assoc_pid == product.id:
        return jsonify({"error": "A product cannot be associated with itself."}), 400
    if not db.session.get(Product, assoc_pid):
        return jsonify({"error": "Associated product not found."}), 404
    if FrequentlyBoughtAssociation.query.filter_by(
        product_id=product.id, associated_product_id=assoc_pid
    ).first():
        return jsonify({"error": "Association already configured."}), 409

    assoc = FrequentlyBoughtAssociation(
        product_id=product.id,
        associated_product_id=assoc_pid,
        sort_order=int(data.get("sort_order", 0) or 0),
        created_by_user_id=get_current_user().id if get_current_user() else None,
    )
    db.session.add(assoc)
    db.session.commit()
    record_audit_log(
        action="fbt_association_created",
        target_type="product",
        target_id=product.id,
        details=f"associated_product_id={assoc_pid}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "FBT association saved.", "association": assoc.to_dict()}), 201


@beauty_bp.route("/api/admin/fbt/<int:assoc_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_fbt(assoc_id: int):
    assoc = db.session.get(FrequentlyBoughtAssociation, assoc_id)
    if not assoc:
        return jsonify({"error": "Association not found."}), 404
    db.session.delete(assoc)
    db.session.commit()
    return jsonify({"message": "FBT association removed."}), 200
