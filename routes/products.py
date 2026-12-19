import csv
import difflib
import io
import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from flask import Blueprint, abort, current_app, jsonify, render_template, request, session
from sqlalchemy import or_
from database import db
from models.extras import Coupon, RecentlyViewed, Review, WishlistItem
from models.operations import Banner, StockMovement, Supplier
from models.order import Order, OrderItem
from models.product import (
    Brand,
    Category,
    FrequentlyBoughtAssociation,
    Product,
    ProductImage,
    ProductVariant,
)
from services.auth_service import admin_required, get_current_user, login_required
from services.catalog_seed import CATEGORY_ALIASES
from services.currency_service import get_active_currency, get_inr_to_usd_info
from services.security_service import record_audit_log, validate_image_upload

products_bp = Blueprint("products", __name__)


def _get_frequently_bought_products(product: Product, limit: int = 3) -> tuple[list[Product], bool]:
    """Return admin-configured FBT products first, else in-stock complementary items without fake stats."""
    assocs = (
        FrequentlyBoughtAssociation.query.filter_by(product_id=product.id)
        .order_by(FrequentlyBoughtAssociation.sort_order.asc(), FrequentlyBoughtAssociation.id.asc())
        .all()
    )
    if assocs:
        configured = [
            a.associated_product
            for a in assocs
            if a.associated_product and a.associated_product.id != product.id and a.associated_product.stock > 0
        ]
        if configured:
            return configured[:limit], True

    fallback = (
        Product.query.filter(
            Product.id != product.id,
            Product.stock > 0,
            Product.category != product.category,
        )
        .order_by(Product.is_best_seller.desc(), Product.rating.desc())
        .limit(min(2, limit))
        .all()
    )
    return fallback, False


def recompute_product_rating(product: Product) -> dict:
    """Recompute product average rating & rating distribution strictly from approved reviews."""
    approved_reviews = Review.query.filter_by(
        product_id=product.id, is_approved=True
    ).all()
    dist = {str(s): 0 for s in range(5, 0, -1)}
    for r in approved_reviews:
        k = str(max(1, min(5, int(r.rating))))
        dist[k] += 1
    if approved_reviews:
        avg = sum(r.rating for r in approved_reviews) / len(approved_reviews)
        product.rating = Decimal(f"{avg:.2f}")
        product.review_count = len(approved_reviews)
        product.is_rating_verified = True
    else:
        product.rating = None
        product.review_count = 0
        product.is_rating_verified = False
    return dist


def _parse_decimal(value, field_name: str, allow_none: bool = False):
    if value is None or value == "":
        if allow_none:
            return None
        raise ValueError(f"{field_name} is required.")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field_name} must be a valid number.")
    if dec < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return dec


def _parse_int(value, field_name: str, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be a valid integer.")
    if parsed < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return parsed


def _record_recent_view(product_id: int) -> None:
    user = get_current_user()
    if user:
        existing = RecentlyViewed.query.filter_by(
            user_id=user.id, product_id=product_id
        ).first()
        if existing:
            existing.viewed_at = datetime.now(timezone.utc)
        else:
            db.session.add(RecentlyViewed(user_id=user.id, product_id=product_id))
        db.session.commit()
    else:
        recent = list(session.get("recent_products", []))
        recent = [pid for pid in recent if pid != product_id]
        recent.insert(0, product_id)
        session["recent_products"] = recent[:8]
        session.modified = True


def _get_recent_products(limit: int = 4, exclude_id: int | None = None) -> list[Product]:
    user = get_current_user()
    if user:
        rows = (
            RecentlyViewed.query.filter_by(user_id=user.id)
            .order_by(RecentlyViewed.viewed_at.desc())
            .limit(limit + 1)
            .all()
        )
        prods = [r.product for r in rows if r.product and r.product.id != exclude_id]
        return prods[:limit]
    ids = [pid for pid in session.get("recent_products", []) if pid != exclude_id][:limit]
    if not ids:
        return []
    prod_map = {p.id: p for p in Product.query.filter(Product.id.in_(ids)).all()}
    return [prod_map[pid] for pid in ids if pid in prod_map]


def _get_personalized_recommendations(limit: int = 4) -> list[Product]:
    user = get_current_user()
    preferred_categories = []
    if user:
        wished = WishlistItem.query.filter_by(user_id=user.id).all()
        preferred_categories.extend(
            [w.product.category for w in wished if w.product]
        )
        recent = RecentlyViewed.query.filter_by(user_id=user.id).limit(5).all()
        preferred_categories.extend(
            [r.product.category for r in recent if r.product]
        )
    if preferred_categories:
        recs = (
            Product.query.filter(
                Product.category.in_(set(preferred_categories)),
                Product.stock > 0,
            )
            .order_by(Product.rating.desc(), Product.review_count.desc())
            .limit(limit)
            .all()
        )
        if recs:
            return recs
    return (
        Product.query.filter(Product.stock > 0)
        .order_by(Product.rating.desc(), Product.review_count.desc())
        .limit(limit)
        .all()
    )


@products_bp.route("/")
def home_page():
    categories = Category.query.order_by(Category.id.asc()).limit(10).all()
    total_categories_count = Category.query.count()
    featured_products = (
        Product.query.filter_by(is_featured=True)
        .order_by(Product.created_at.desc(), Product.id.desc())
        .limit(8)
        .all()
    )
    new_arrivals = (
        Product.query.filter_by(is_new_arrival=True)
        .order_by(Product.created_at.desc(), Product.id.desc())
        .limit(4)
        .all()
    )
    best_sellers = (
        Product.query.filter_by(is_best_seller=True)
        .order_by(Product.review_count.desc(), Product.id.desc())
        .limit(4)
        .all()
    )
    flash_sales = [
        p
        for p in Product.query.filter_by(is_flash_sale=True)
        .order_by(Product.created_at.desc(), Product.id.desc())
        .all()
        if p.active_flash_sale
    ][:4]
    recently_viewed = _get_recent_products(limit=4)
    recommended_products = _get_personalized_recommendations(limit=4)
    featured_brands = Brand.query.order_by(Brand.is_featured.desc(), Brand.id.asc()).limit(12).all()

    grocery_products = Product.query.filter_by(category="Grocery").filter(Product.stock > 0).order_by(Product.id.desc()).limit(4).all()
    beauty_products = Product.query.filter_by(category="Beauty & Personal Care").filter(Product.stock > 0).order_by(Product.id.desc()).limit(4).all()
    electronics_products = Product.query.filter_by(category="Electronics").filter(Product.stock > 0).order_by(Product.id.desc()).limit(4).all()
    fashion_products = Product.query.filter(Product.category.in_(["Fashion", "Men's Fashion", "Women's Fashion"])).filter(Product.stock > 0).order_by(Product.id.desc()).limit(4).all()
    household_products = Product.query.filter(Product.category.in_(["Home & Kitchen", "Home Improvement", "Kitchen Appliances"])).filter(Product.stock > 0).order_by(Product.id.desc()).limit(4).all()
    hero_banners = Banner.query.filter_by(is_active=True, placement="hero").order_by(Banner.sort_order.asc()).limit(4).all()
    active_coupons = Coupon.query.filter_by(is_active=True).order_by(Coupon.id.asc()).limit(3).all()

    return render_template(
        "index.html",
        categories=categories,
        total_categories_count=total_categories_count,
        featured_brands=featured_brands,
        featured_products=featured_products,
        new_arrivals=new_arrivals,
        best_sellers=best_sellers,
        flash_sales=flash_sales,
        recently_viewed=recently_viewed,
        recommended_products=recommended_products,
        grocery_products=grocery_products,
        beauty_products=beauty_products,
        electronics_products=electronics_products,
        fashion_products=fashion_products,
        household_products=household_products,
        hero_banners=hero_banners,
        active_coupons=active_coupons,
    )


@products_bp.route("/shop")
def shop_page():
    categories = Category.query.order_by(Category.name.asc()).all()
    counts = {
        cat_name: count
        for cat_name, count in db.session.query(
            Product.category, db.func.count(Product.id)
        )
        .group_by(Product.category)
        .all()
    }
    brand_rows = (
        db.session.query(Product.brand, db.func.count(Product.id))
        .filter(Product.brand.isnot(None), Product.brand != "")
        .group_by(Product.brand)
        .order_by(db.func.count(Product.id).desc(), Product.brand.asc())
        .all()
    )
    brands = [{"name": b, "count": c} for b, c in brand_rows]
    total_products = sum(counts.values())
    return render_template(
        "shop.html",
        categories=categories,
        category_counts=counts,
        brands=brands,
        total_products=total_products,
    )


@products_bp.route("/product/<int:product_id>")
def product_details_page(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        abort(404)

    _record_recent_view(product.id)

    related_products = (
        Product.query.filter(
            Product.category == product.category,
            Product.id != product.id,
        )
        .order_by(Product.is_best_seller.desc(), Product.created_at.desc())
        .limit(4)
        .all()
    )
    frequently_bought, fbt_configured = _get_frequently_bought_products(product)
    reviews = (
        Review.query.filter_by(product_id=product.id, is_approved=True)
        .order_by(Review.created_at.desc())
        .all()
    )
    dist = {str(s): 0 for s in range(5, 0, -1)}
    for r in reviews:
        dist[str(max(1, min(5, int(r.rating))))] += 1
    recently_viewed = _get_recent_products(limit=4, exclude_id=product.id)

    return render_template(
        "product_details.html",
        product=product,
        related_products=related_products,
        frequently_bought=frequently_bought,
        fbt_configured=fbt_configured,
        rating_distribution=dist,
        reviews=reviews,
        recently_viewed=recently_viewed,
    )


@products_bp.route("/about")
def about_page():
    return render_template("about.html")


@products_bp.route("/api/categories", methods=["GET"])
def api_list_categories():
    categories = Category.query.order_by(Category.id.asc()).all()
    counts = {
        cat_name: count
        for cat_name, count in db.session.query(
            Product.category, db.func.count(Product.id)
        )
        .group_by(Product.category)
        .all()
    }
    return jsonify(
        {
            "categories": [
                cat.to_dict(product_count=counts.get(cat.name, 0))
                for cat in categories
            ]
        }
    ), 200


@products_bp.route("/api/products/autocomplete", methods=["GET"])
def api_autocomplete_products():
    popular_searches = ["Smartwatch", "Skincare", "Headphones", "Grocery", "Laptop", "Fragrances"]
    q = (request.args.get("q") or "").strip()
    if not q:
        popular_cats = [c.name for c in Category.query.order_by(Category.id.asc()).limit(6).all()]
        return jsonify(
            {
                "suggestions": [],
                "categories": [],
                "brands": [],
                "popular_categories": popular_cats,
                "popular_searches": popular_searches,
            }
        ), 200
    pattern = f"%{q}%"
    matches = (
        Product.query.filter(
            or_(
                Product.name.ilike(pattern),
                Product.brand.ilike(pattern),
                Product.sku.ilike(pattern),
                Product.gtin_barcode.ilike(pattern),
                Product.category.ilike(pattern),
                Product.subcategory.ilike(pattern),
                Product.specifications.ilike(pattern),
            )
        )
        .order_by(Product.is_best_seller.desc(), Product.rating.desc())
        .limit(6)
        .all()
    )
    did_you_mean = ""
    if not matches and len(q) >= 3:
        all_names = [r[0] for r in db.session.query(Product.name).limit(1500).all() if r[0]]
        close = difflib.get_close_matches(q, all_names, n=3, cutoff=0.45)
        if not close:
            # Token-level fuzzy match against words inside product names
            token_map = {}
            for nm in all_names:
                for tok in nm.split():
                    tl = tok.lower().strip(",.-()")
                    if len(tl) >= 4 and tl not in token_map:
                        token_map[tl] = nm
            tok_close = difflib.get_close_matches(q.lower(), list(token_map.keys()), n=3, cutoff=0.65)
            close = [token_map[t] for t in tok_close]
            if tok_close:
                did_you_mean = tok_close[0]
        elif close:
            did_you_mean = close[0]
        if close:
            matches = Product.query.filter(Product.name.in_(close)).limit(6).all()

    cat_matches = (
        Category.query.filter(Category.name.ilike(pattern)).limit(3).all()
    )
    brand_rows = (
        db.session.query(Product.brand)
        .filter(Product.brand.isnot(None), Product.brand != "", Product.brand.ilike(pattern))
        .distinct()
        .limit(3)
        .all()
    )
    return jsonify(
        {
            "suggestions": [
                {
                    "id": p.id,
                    "name": p.name,
                    "brand": p.brand or "VELORA",
                    "sku": p.sku or f"VLR-{p.id:05d}",
                    "category": p.category,
                    "price": p.effective_price,
                    "image": p.image,
                }
                for p in matches
            ],
            "categories": [c.name for c in cat_matches],
            "brands": [r[0] for r in brand_rows if r[0]],
            "popular_searches": popular_searches,
            "did_you_mean": did_you_mean,
        }
    ), 200


@products_bp.route("/api/products", methods=["GET"])
def api_list_products():
    query = Product.query

    search = (request.args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                Product.name.ilike(pattern),
                Product.brand.ilike(pattern),
                Product.sku.ilike(pattern),
                Product.gtin_barcode.ilike(pattern),
                Product.description.ilike(pattern),
                Product.specifications.ilike(pattern),
                Product.category.ilike(pattern),
                Product.subcategory.ilike(pattern),
            )
        )

    brand_param = (request.args.get("brand") or "").strip()
    if brand_param and brand_param.lower() != "all":
        query = query.filter(db.func.lower(Product.brand) == brand_param.lower())

    category_param = (request.args.get("category") or "").strip()
    if category_param and category_param.lower() != "all":
        resolved_alias = CATEGORY_ALIASES.get(category_param.lower(), category_param)
        matched_cat = Category.query.filter(
            or_(
                db.func.lower(Category.name) == resolved_alias.lower(),
                db.func.lower(Category.slug) == resolved_alias.lower(),
                db.func.lower(Category.name) == category_param.lower(),
                db.func.lower(Category.slug) == category_param.lower(),
            )
        ).first()
        target_name = matched_cat.name if matched_cat else resolved_alias
        query = query.filter(db.func.lower(Product.category) == target_name.lower())

    subcategory_param = (request.args.get("subcategory") or "").strip()
    if subcategory_param:
        query = query.filter(
            db.func.lower(Product.subcategory) == subcategory_param.lower()
        )

    active_curr = get_active_currency()
    fx_info = get_inr_to_usd_info()
    price_curr = (request.args.get("price_currency") or active_curr).strip().upper()
    fx_rate_dec = Decimal(str(fx_info["rate_decimal"])) if fx_info.get("rate_decimal") else Decimal("0.011")

    min_price = request.args.get("min_price")
    if min_price not in (None, ""):
        try:
            min_dec = Decimal(str(min_price))
            if price_curr == "USD" and fx_rate_dec > 0:
                min_dec = (min_dec / fx_rate_dec).quantize(Decimal("0.01"))
            query = query.filter(Product.price >= min_dec)
        except (InvalidOperation, ValueError):
            return jsonify({"error": "Invalid min_price filter."}), 400

    max_price = request.args.get("max_price")
    if max_price not in (None, ""):
        try:
            max_dec = Decimal(str(max_price))
            if price_curr == "USD" and fx_rate_dec > 0:
                max_dec = (max_dec / fx_rate_dec).quantize(Decimal("0.01"))
            query = query.filter(Product.price <= max_dec)
        except (InvalidOperation, ValueError):
            return jsonify({"error": "Invalid max_price filter."}), 400

    if request.args.get("featured") == "true":
        query = query.filter(Product.is_featured.is_(True))
    if request.args.get("new_arrival") == "true":
        query = query.filter(Product.is_new_arrival.is_(True))
    if request.args.get("best_seller") == "true":
        query = query.filter(Product.is_best_seller.is_(True))
    if request.args.get("flash_sale") == "true":
        now_utc = datetime.now(timezone.utc)
        query = query.filter(
            Product.is_flash_sale.is_(True),
            or_(Product.flash_sale_ends_at.is_(None), Product.flash_sale_ends_at > now_utc),
        )
    if request.args.get("in_stock") == "true":
        query = query.filter(Product.stock > 0)
    if request.args.get("image_needs_review") == "true":
        query = query.filter(Product.image_needs_review.is_(True))

    min_rating = request.args.get("min_rating")
    if min_rating not in (None, ""):
        try:
            min_r = Decimal(str(min_rating))
            if min_r > 0:
                query = query.filter(
                    or_(Product.is_rating_verified.is_(True), Product.review_count > 0),
                    Product.rating.isnot(None),
                    Product.rating >= min_r,
                )
        except (InvalidOperation, ValueError):
            return jsonify({"error": "Invalid min_rating filter."}), 400

    min_discount = request.args.get("min_discount")
    if min_discount not in (None, ""):
        try:
            disc_pct = int(min_discount)
            if disc_pct > 0:
                ratio = Decimal(str(1.0 - (disc_pct / 100.0)))
                query = query.filter(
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
        except (ValueError, InvalidOperation):
            return jsonify({"error": "Invalid min_discount filter."}), 400

    sort = (request.args.get("sort") or "newest").strip()
    if sort == "price_asc":
        query = query.order_by(Product.price.asc(), Product.id.asc())
    elif sort == "price_desc":
        query = query.order_by(Product.price.desc(), Product.id.desc())
    elif sort == "popular":
        query = query.order_by(Product.review_count.desc(), Product.rating.desc(), Product.id.desc())
    elif sort == "rating":
        query = query.order_by(Product.rating.desc(), Product.review_count.desc(), Product.id.desc())
    else:
        query = query.order_by(Product.created_at.desc(), Product.id.desc())

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    try:
        default_size = current_app.config.get("DEFAULT_PAGE_SIZE", 25)
        raw_pp = (request.args.get("per_page") or "").strip().lower()
        if raw_pp == "all":
            per_page = 1000
        else:
            per_page = min(1000, max(1, int(request.args.get("per_page", default_size))))
    except ValueError:
        per_page = 25

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    did_you_mean = ""
    if pagination.total == 0 and search and len(search) >= 3:
        candidates = db.session.query(Product.id, Product.name, Product.brand, Product.category).limit(1500).all()
        token_ids: dict[str, list[int]] = {}
        for cid, cname, cbrand, ccat in candidates:
            for txt in (cname or "", cbrand or "", ccat or ""):
                for tok in txt.split():
                    tl = tok.lower().strip(",.-()")
                    if len(tl) >= 4:
                        token_ids.setdefault(tl, []).append(cid)
        tok_close = difflib.get_close_matches(search.lower(), list(token_ids.keys()), n=2, cutoff=0.68)
        if tok_close:
            did_you_mean = tok_close[0]
            matched_ids = list(dict.fromkeys(pid for t in tok_close for pid in token_ids.get(t, [])))
            if matched_ids:
                pagination = Product.query.filter(Product.id.in_(matched_ids)).paginate(
                    page=page, per_page=per_page, error_out=False
                )

    all_cats = Category.query.order_by(Category.name.asc()).all()
    cat_counts = {
        cat_name: count
        for cat_name, count in db.session.query(Product.category, db.func.count(Product.id))
        .group_by(Product.category)
        .all()
    }
    brand_counts = [
        {"name": b, "count": cnt}
        for b, cnt in db.session.query(Product.brand, db.func.count(Product.id))
        .filter(Product.brand.isnot(None), Product.brand != "")
        .group_by(Product.brand)
        .order_by(db.func.count(Product.id).desc(), Product.brand.asc())
        .all()
    ]
    price_bounds = db.session.query(db.func.min(Product.price), db.func.max(Product.price)).first()

    return jsonify(
        {
            "products": [p.to_dict() for p in pagination.items],
            "total_products": pagination.total,
            "total_pages": pagination.pages,
            "current_page": pagination.page,
            "per_page": pagination.per_page,
            "did_you_mean": did_you_mean,
            "available_filters": {
                "categories": [
                    {"name": c.name, "slug": c.slug, "count": cat_counts.get(c.name, 0)}
                    for c in all_cats
                ],
                "brands": brand_counts,
                "price_range": {
                    "min_inr": float(price_bounds[0] or 0) if price_bounds else 0.0,
                    "max_inr": float(price_bounds[1] or 0) if price_bounds else 0.0,
                },
                "sort_options": [
                    {"value": "newest", "label": "Sort: Newest"},
                    {"value": "price_asc", "label": "Price: Low to High"},
                    {"value": "price_desc", "label": "Price: High to Low"},
                    {"value": "popular", "label": "Most Popular"},
                    {"value": "rating", "label": "Highest Rated"},
                ],
                "currency": active_curr,
                "fx_rate_usd": fx_info["rate"],
            },
            "pagination": {
                "page": pagination.page,
                "per_page": pagination.per_page,
                "total": pagination.total,
                "pages": pagination.pages,
                "total_products": pagination.total,
                "total_pages": pagination.pages,
                "current_page": pagination.page,
                "has_next": pagination.has_next,
                "has_prev": pagination.has_prev,
            },
        }
    ), 200


@products_bp.route("/api/products/<int:product_id>", methods=["GET"])
def api_get_product(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    related = (
        Product.query.filter(
            Product.category == product.category,
            Product.id != product.id,
        )
        .order_by(Product.is_best_seller.desc(), Product.created_at.desc())
        .limit(4)
        .all()
    )
    fbt_items, fbt_configured = _get_frequently_bought_products(product)
    reviews = (
        Review.query.filter_by(product_id=product.id, is_approved=True)
        .order_by(Review.created_at.desc())
        .all()
    )

    return jsonify(
        {
            "product": product.to_dict(),
            "related_products": [item.to_dict() for item in related],
            "frequently_bought": [item.to_dict() for item in fbt_items],
            "fbt_configured": fbt_configured,
            "reviews": [r.to_dict() for r in reviews],
        }
    ), 200


@products_bp.route("/api/products/<int:product_id>/bundle-quote", methods=["POST"])
def api_bundle_quote(product_id: int):
    """Server-side combined price & stock calculation for Frequently Bought Together selection."""
    anchor = db.session.get(Product, product_id)
    if not anchor:
        return jsonify({"error": "Product not found."}), 404

    data = request.get_json(silent=True) or {}
    raw_ids = data.get("product_ids") or [product_id]
    variant_map = data.get("variant_map") or {}
    coupon_code = (data.get("coupon_code") or "").strip().upper() or None

    if not isinstance(raw_ids, list) or not raw_ids:
        return jsonify({"error": "Select at least one product for bundle pricing."}), 400

    clean_ids = []
    for x in raw_ids:
        try:
            pid = int(x)
            if pid not in clean_ids:
                clean_ids.append(pid)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid product ID in bundle."}), 400

    items_out = []
    subtotal = Decimal("0.00")
    out_of_stock_names = []

    for pid in clean_ids:
        prod = db.session.get(Product, pid)
        if not prod:
            return jsonify({"error": f"Product #{pid} not found."}), 404

        vid_raw = variant_map.get(str(pid)) if isinstance(variant_map, dict) else None
        v_obj = db.session.get(ProductVariant, int(vid_raw)) if vid_raw not in (None, "") else None
        if v_obj and v_obj.product_id != pid:
            return jsonify({"error": f"Invalid variant selected for '{prod.name}'."}), 400

        eff_stock = min(prod.stock, v_obj.stock) if v_obj else prod.stock
        if eff_stock <= 0:
            out_of_stock_names.append(prod.name)

        unit_price = Decimal(f"{prod.effective_price:.2f}")
        if v_obj and v_obj.price_delta:
            unit_price = max(Decimal("0.00"), unit_price + Decimal(f"{float(v_obj.price_delta):.2f}"))
        subtotal += unit_price
        items_out.append(
            {
                "product_id": prod.id,
                "name": prod.name,
                "variant_id": v_obj.id if v_obj else None,
                "unit_price": float(unit_price),
                "stock": eff_stock,
                "in_stock": eff_stock > 0,
            }
        )

    if out_of_stock_names:
        return (
            jsonify(
                {
                    "error": f"Insufficient stock for selected bundle item(s): {', '.join(out_of_stock_names)}.",
                    "items": items_out,
                }
            ),
            400,
        )

    discount_amount = Decimal("0.00")
    coupon_msg = ""
    if coupon_code:
        cp = Coupon.query.filter_by(code=coupon_code).first()
        if not cp:
            return jsonify({"error": f"Coupon '{coupon_code}' is invalid."}), 400
        ok, msg = cp.is_currently_valid(float(subtotal))
        if not ok:
            return jsonify({"error": msg}), 400
        discount_amount = Decimal(f"{cp.compute_discount(float(subtotal)):.2f}")
        coupon_msg = msg

    final_total = max(Decimal("0.00"), subtotal - discount_amount)
    return (
        jsonify(
            {
                "items": items_out,
                "item_count": len(items_out),
                "subtotal": float(subtotal),
                "discount_amount": float(discount_amount),
                "coupon_code": coupon_code or "",
                "coupon_message": coupon_msg,
                "total": float(final_total),
            }
        ),
        200,
    )


@products_bp.route("/api/products/<int:product_id>/reviews/upload-image", methods=["POST"])
@login_required
def api_upload_review_image(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404
    file_obj = request.files.get("image")
    if not file_obj:
        return jsonify({"error": "Review image file is required."}), 400
    ok, err, raw_bytes = validate_image_upload(file_obj)
    if not ok:
        return jsonify({"error": err}), 400
    ext = (file_obj.filename.rsplit(".", 1)[-1].lower() if "." in (file_obj.filename or "") else "jpg")
    if ext not in ("png", "jpg", "jpeg", "webp", "gif"):
        ext = "jpg"
    fname = f"review_{product_id}_{uuid.uuid4().hex[:10]}.{ext}"
    out_path = os.path.join(current_app.config["UPLOAD_FOLDER"], fname)
    with open(out_path, "wb") as fp:
        fp.write(raw_bytes)
    return jsonify({"image_url": f"/static/uploads/{fname}"}), 201


@products_bp.route("/api/products/<int:product_id>/reviews", methods=["GET", "POST"])
def api_product_reviews(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    if request.method == "GET":
        reviews = (
            Review.query.filter_by(product_id=product_id, is_approved=True)
            .order_by(Review.created_at.desc())
            .all()
        )
        dist = {str(s): 0 for s in range(5, 0, -1)}
        for r in reviews:
            dist[str(max(1, min(5, int(r.rating))))] += 1
        return jsonify(
            {
                "reviews": [r.to_dict() for r in reviews],
                "rating": float(product.rating) if product.rating is not None else None,
                "review_count": int(product.review_count or 0),
                "rating_distribution": dist,
            }
        ), 200

    user = get_current_user()
    if not user:
        return jsonify({"error": "Please sign in to post a review."}), 401

    existing = Review.query.filter_by(product_id=product.id, user_id=user.id).first()
    if existing:
        return jsonify({"error": "You have already submitted a review for this product."}), 409

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    comment = (data.get("comment") or "").strip()
    raw_img = (data.get("image_url") or "").strip()[:500]
    if raw_img and not (raw_img.startswith("/static/") or raw_img.startswith("https://")):
        return jsonify({"error": "Review image URL must be a valid uploaded path or https:// URL."}), 400

    try:
        rating = int(data.get("rating", 5))
    except (TypeError, ValueError):
        return jsonify({"error": "Rating must be between 1 and 5."}), 400

    if not (1 <= rating <= 5):
        return jsonify({"error": "Rating must be between 1 and 5."}), 400
    if len(title) < 3 or len(comment) < 8:
        return jsonify({"error": "Please write a review title and at least 8 characters of feedback."}), 400

    has_completed_order = (
        OrderItem.query.join(Order, Order.id == OrderItem.order_id)
        .filter(
            Order.user_id == user.id,
            OrderItem.product_id == product.id,
            Order.status == "Delivered",
            Order.payment_status.in_(("Paid", "Demo Paid")),
        )
        .first()
        is not None
    )

    review = Review(
        product_id=product.id,
        user_id=user.id,
        reviewer_name=user.name,
        rating=rating,
        title=title[:160],
        comment=comment,
        image_url=raw_img or None,
        is_approved=True,
        is_verified_purchase=has_completed_order,
    )
    db.session.add(review)
    db.session.flush()

    dist = recompute_product_rating(product)
    db.session.commit()

    return jsonify(
        {
            "message": "Review published.",
            "review": review.to_dict(),
            "rating": float(product.rating) if product.rating is not None else None,
            "review_count": product.review_count,
            "rating_distribution": dist,
        }
    ), 201


@products_bp.route("/api/recommendations", methods=["GET"])
def api_recommendations():
    recs = _get_personalized_recommendations(limit=4)
    return jsonify({"products": [p.to_dict() for p in recs]}), 200


@products_bp.route("/api/recently-viewed", methods=["GET"])
def api_recently_viewed():
    items = _get_recent_products(limit=6)
    return jsonify({"products": [p.to_dict() for p in items]}), 200


@products_bp.route("/api/products", methods=["POST"])
@admin_required
def api_create_product():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    brand = (data.get("brand") or "").strip() or "VELORA"
    manufacturer = (data.get("manufacturer") or "").strip() or brand
    sku = (data.get("sku") or "").strip() or None
    description = (data.get("description") or "").strip()
    category = (data.get("category") or "").strip()
    subcategory = (data.get("subcategory") or "").strip() or category
    image = (data.get("image") or "").strip() or "/static/images/prod-headphones.jpg"

    if len(name) < 2:
        return jsonify({"error": "Product name must be at least 2 characters."}), 400
    if len(description) < 10:
        return jsonify({"error": "Product description must be at least 10 characters."}), 400
    if not category:
        return jsonify({"error": "Product category is required."}), 400

    try:
        price = _parse_decimal(data.get("price"), "Price")
        original_price = _parse_decimal(
            data.get("original_price"), "Original price", allow_none=True
        )
        flash_price = _parse_decimal(
            data.get("flash_sale_price"), "Flash sale price", allow_none=True
        )
        stock = _parse_int(data.get("stock"), "Stock", default=0)
        raw_rating = data.get("rating")
        rating_val = _parse_decimal(raw_rating, "Rating", allow_none=True)
        if rating_val is not None and rating_val > Decimal("5.0"):
            raise ValueError("Rating cannot exceed 5.0.")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    if original_price is not None and original_price <= price:
        original_price = None

    existing_cat = Category.query.filter(
        db.func.lower(Category.name) == category.lower()
    ).first()
    if not existing_cat:
        slug = "-".join(category.lower().split())
        db.session.add(Category(name=category, slug=slug, image=image))
    else:
        category = existing_cat.name

    brand_row = Brand.query.filter(db.func.lower(Brand.name) == brand.lower()).first()
    if not brand_row:
        b_slug = "-".join("".join(ch if ch.isalnum() else " " for ch in brand.lower()).split()) or "brand"
        if Brand.query.filter_by(slug=b_slug).first():
            b_slug = f"{b_slug}-{Brand.query.count() + 1}"
        brand_row = Brand(name=brand, slug=b_slug, manufacturer=manufacturer, logo_url=image)
        db.session.add(brand_row)
        db.session.flush()

    gallery = data.get("gallery_images")
    if isinstance(gallery, list):
        gallery_list = [g for g in gallery if g]
    elif isinstance(gallery, str) and gallery.strip():
        gallery_list = [g.strip() for g in gallery.split(",") if g.strip()]
    else:
        gallery_list = [image]
    if image and image not in gallery_list:
        gallery_list.insert(0, image)
    gallery_json = json.dumps(gallery_list)

    specs_raw = data.get("specifications")
    specs_json = json.dumps(specs_raw) if isinstance(specs_raw, dict) else (specs_raw if isinstance(specs_raw, str) else None)

    variants = data.get("variants")
    variants_json = json.dumps(variants) if isinstance(variants, dict) else json.dumps(
        {"colors": ["Signature", "Warm Ivory"], "sizes": ["Standard"]}
    )

    flash_end = None
    if data.get("flash_sale_ends_at"):
        try:
            flash_end = datetime.fromisoformat(str(data["flash_sale_ends_at"]).replace("Z", "+00:00"))
        except ValueError:
            flash_end = None

    rev_count = _parse_int(data.get("review_count"), "Review count", default=0)
    product = Product(
        name=name,
        brand=brand_row.name,
        brand_id=brand_row.id,
        manufacturer=manufacturer,
        sku=sku,
        description=description,
        specifications=specs_json,
        data_source="Admin Dashboard",
        price=price,
        original_price=original_price,
        image=image,
        gallery_images=gallery_json,
        category=category,
        subcategory=subcategory,
        variants=variants_json,
        stock=stock,
        rating=rating_val,
        review_count=rev_count,
        is_rating_verified=bool(rating_val is not None and rev_count > 0),
        is_featured=bool(data.get("is_featured", False)),
        is_new_arrival=bool(data.get("is_new_arrival", True)),
        is_best_seller=bool(data.get("is_best_seller", False)),
        is_flash_sale=bool(data.get("is_flash_sale", False)),
        flash_sale_price=flash_price,
        flash_sale_ends_at=flash_end,
    )
    db.session.add(product)
    db.session.flush()
    for idx_img, g_url in enumerate(gallery_list):
        db.session.add(
            ProductImage(product_id=product.id, image_url=g_url, alt_text=name[:160], sort_order=idx_img, is_primary=(idx_img == 0))
        )
    db.session.commit()

    return jsonify(
        {
            "message": "Product created successfully.",
            "product": product.to_dict(),
        }
    ), 201


@products_bp.route("/api/products/<int:product_id>", methods=["PUT"])
@admin_required
def api_update_product(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = (data.get("name") or "").strip()
        if len(name) < 2:
            return jsonify({"error": "Product name must be at least 2 characters."}), 400
        product.name = name

    if "brand" in data:
        bname = (data.get("brand") or "").strip()
        if bname:
            product.brand = bname
    if "manufacturer" in data:
        product.manufacturer = (data.get("manufacturer") or "").strip() or product.manufacturer
    if "sku" in data:
        product.sku = (data.get("sku") or "").strip() or product.sku
    if "specifications" in data:
        sp = data.get("specifications")
        product.specifications = json.dumps(sp) if isinstance(sp, dict) else (sp if isinstance(sp, str) else product.specifications)

    if "description" in data:
        description = (data.get("description") or "").strip()
        if len(description) < 10:
            return jsonify({"error": "Description must be at least 10 characters."}), 400
        product.description = description

    if "category" in data:
        category = (data.get("category") or "").strip()
        if not category:
            return jsonify({"error": "Category cannot be empty."}), 400
        existing_cat = Category.query.filter(
            db.func.lower(Category.name) == category.lower()
        ).first()
        if not existing_cat:
            slug = "-".join(category.lower().split())
            db.session.add(Category(name=category, slug=slug, image=product.image))
        else:
            category = existing_cat.name
        product.category = category

    if "subcategory" in data:
        product.subcategory = (data.get("subcategory") or "").strip() or product.category

    if "image" in data:
        image = (data.get("image") or "").strip()
        if image:
            product.image = image
            if "image_needs_review" not in data:
                product.image_needs_review = False

    if "gallery_images" in data:
        gallery = data.get("gallery_images")
        if isinstance(gallery, list):
            product.gallery_images = json.dumps([g for g in gallery if g])
        elif isinstance(gallery, str):
            product.gallery_images = json.dumps(
                [g.strip() for g in gallery.split(",") if g.strip()]
            )

    if "variants" in data and isinstance(data["variants"], dict):
        product.variants = json.dumps(data["variants"])

    try:
        if "price" in data:
            product.price = _parse_decimal(data.get("price"), "Price")
        if "original_price" in data:
            orig = _parse_decimal(
                data.get("original_price"), "Original price", allow_none=True
            )
            product.original_price = orig if (orig and orig > product.price) else None
        if "flash_sale_price" in data:
            product.flash_sale_price = _parse_decimal(
                data.get("flash_sale_price"), "Flash sale price", allow_none=True
            )
        if "stock" in data:
            product.stock = _parse_int(data.get("stock"), "Stock")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    if "flash_sale_ends_at" in data:
        val = data.get("flash_sale_ends_at")
        if not val:
            product.flash_sale_ends_at = None
        else:
            try:
                product.flash_sale_ends_at = datetime.fromisoformat(
                    str(val).replace("Z", "+00:00")
                )
            except ValueError:
                pass

    for bool_field in (
        "is_featured",
        "is_new_arrival",
        "is_best_seller",
        "is_flash_sale",
        "image_needs_review",
    ):
        if bool_field in data:
            setattr(product, bool_field, bool(data[bool_field]))

    db.session.commit()
    return jsonify(
        {
            "message": "Product updated successfully.",
            "product": product.to_dict(),
        }
    ), 200


@products_bp.route("/api/products/<int:product_id>", methods=["DELETE"])
@admin_required
def api_delete_product(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    pname = product.name
    db.session.delete(product)
    db.session.commit()
    record_audit_log(
        action="product_deleted",
        target_type="product",
        target_id=product_id,
        details=f"name={pname[:120]}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Product deleted successfully."}), 200


@products_bp.route("/api/admin/products/audit", methods=["GET"])
@admin_required
def api_admin_products_audit():
    """Audit catalog records for incomplete real-world fields without mutating any records."""
    all_prods = Product.query.order_by(Product.id.asc()).all()
    missing_specs = []
    missing_mrp = 0
    missing_gtin = 0
    missing_origin = 0
    flagged_images = 0
    unverified_count = 0

    for p in all_prods:
        has_specs = bool((p.specifications or "").strip())
        if not has_specs:
            missing_specs.append({"id": p.id, "name": p.name, "category": p.category, "data_source": p.data_source or ""})
        if p.mrp is None:
            missing_mrp += 1
        if not (p.gtin_barcode or "").strip():
            missing_gtin += 1
        if not (p.country_of_origin or "").strip():
            missing_origin += 1
        if p.image_needs_review:
            flagged_images += 1
        if (p.verification_status or "unverified") != "verified":
            unverified_count += 1

    return jsonify(
        {
            "total_products": len(all_prods),
            "missing_specifications_count": len(missing_specs),
            "missing_mrp_count": missing_mrp,
            "missing_gtin_count": missing_gtin,
            "missing_origin_count": missing_origin,
            "flagged_images_count": flagged_images,
            "unverified_count": unverified_count,
            "sample_missing_specifications": missing_specs[:20],
        }
    ), 200


@products_bp.route("/api/admin/products/import", methods=["POST"])
@admin_required
def api_admin_import_products_csv():
    """Bulk-import validated products from CSV with SKU/GTIN/name duplicate detection."""
    csv_text = ""
    if "file" in request.files and request.files["file"]:
        raw = request.files["file"].read()
        csv_text = raw.decode("utf-8-sig", errors="replace")
    elif request.is_json:
        csv_text = str((request.get_json(silent=True) or {}).get("csv_text") or "")

    if not csv_text.strip():
        return jsonify({"error": "CSV file or csv_text content is required."}), 400

    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return jsonify({"error": "CSV header row is missing."}), 400

    headers_lower = {h.strip().lower() for h in reader.fieldnames if h}
    for req_col in ("name", "category", "price"):
        if req_col not in headers_lower:
            return jsonify({"error": f"CSV missing required column: '{req_col}'."}), 400

    existing_skus = {s[0].lower() for s in db.session.query(Product.sku).filter(Product.sku.isnot(None)).all() if s[0]}
    existing_gtins = {g[0].lower() for g in db.session.query(Product.gtin_barcode).filter(Product.gtin_barcode.isnot(None)).all() if g[0]}
    existing_pairs = {(n.lower(), c.lower()) for n, c in db.session.query(Product.name, Product.category).all()}

    created = 0
    skipped_duplicates = []
    errors = []
    actor = get_current_user()

    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
        name = row.get("name", "")
        category = row.get("category", "")
        brand = row.get("brand", "") or "VELORA"
        sku = row.get("sku", "") or None
        gtin = row.get("gtin_barcode", "") or row.get("gtin", "") or None
        desc = row.get("description", "") or f"{name} supplied under {category}."
        if len(name) < 2 or not category:
            errors.append({"row": idx, "error": "Name (>=2 chars) and category are required."})
            continue
        if len(desc) < 10:
            desc = f"{desc} — Verified catalog entry."

        try:
            price = _parse_decimal(row.get("price"), "Price")
            mrp = _parse_decimal(row.get("mrp"), "MRP", allow_none=True)
            stock = _parse_int(row.get("stock"), "Stock", default=0)
        except ValueError as err:
            errors.append({"row": idx, "error": str(err)})
            continue

        is_dup = (
            (sku and sku.lower() in existing_skus)
            or (gtin and gtin.lower() in existing_gtins)
            or ((name.lower(), category.lower()) in existing_pairs)
        )
        if is_dup:
            skipped_duplicates.append({"row": idx, "name": name, "sku": sku or ""})
            continue

        cat_obj = Category.query.filter(db.func.lower(Category.name) == category.lower()).first()
        if not cat_obj:
            c_slug = "-".join("".join(ch if ch.isalnum() else " " for ch in category.lower()).split()) or f"cat-{idx}"
            cat_obj = Category(name=category, slug=c_slug, image="/static/images/prod-headphones.jpg")
            db.session.add(cat_obj)
            db.session.flush()
        else:
            category = cat_obj.name

        brand_obj = Brand.query.filter(db.func.lower(Brand.name) == brand.lower()).first()
        if not brand_obj:
            b_slug = "-".join("".join(ch if ch.isalnum() else " " for ch in brand.lower()).split()) or f"brand-{idx}"
            if Brand.query.filter_by(slug=b_slug).first():
                b_slug = f"{b_slug}-{Brand.query.count() + 1}"
            brand_obj = Brand(name=brand, slug=b_slug, manufacturer=row.get("manufacturer") or brand)
            db.session.add(brand_obj)
            db.session.flush()

        image_url = row.get("image", "") or "/static/images/prod-headphones.jpg"
        prod = Product(
            name=name[:180],
            brand=brand_obj.name,
            brand_id=brand_obj.id,
            manufacturer=(row.get("manufacturer") or brand_obj.name)[:140],
            sku=sku[:60] if sku else None,
            gtin_barcode=gtin[:64] if gtin else None,
            country_of_origin=(row.get("country_of_origin") or "")[:80] or None,
            verification_status="supplier_csv" if row.get("supplier_id") else "unverified",
            description=desc,
            specifications=row.get("specifications") or None,
            data_source="Admin CSV Import",
            price=price,
            mrp=mrp if (mrp and mrp >= price) else None,
            original_price=mrp if (mrp and mrp > price) else None,
            image=image_url[:500],
            category=category,
            subcategory=row.get("subcategory") or category,
            stock=stock,
            is_new_arrival=True,
        )
        db.session.add(prod)
        db.session.flush()
        db.session.add(ProductImage(product_id=prod.id, image_url=prod.image, alt_text=prod.name[:160], sort_order=0, is_primary=True))
        if stock > 0:
            db.session.add(
                StockMovement(
                    product_id=prod.id,
                    change_amount=stock,
                    balance_after=stock,
                    movement_type="csv_import",
                    reference_type="csv_batch",
                    notes=f"Imported via Admin CSV row {idx}",
                    created_by_user_id=actor.id if actor else None,
                )
            )
        if sku:
            existing_skus.add(sku.lower())
        if gtin:
            existing_gtins.add(gtin.lower())
        existing_pairs.add((name.lower(), category.lower()))
        created += 1

    db.session.commit()
    record_audit_log(
        action="csv_product_import",
        target_type="product_catalog",
        details=f"created={created}, skipped={len(skipped_duplicates)}, errors={len(errors)}",
        actor_user=actor,
    )
    return jsonify(
        {
            "message": f"CSV import finished: {created} created, {len(skipped_duplicates)} skipped duplicates.",
            "created": created,
            "skipped_duplicates": skipped_duplicates,
            "errors": errors,
        }
    ), 201 if created > 0 else 200
