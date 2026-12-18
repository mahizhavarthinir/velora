from decimal import Decimal, InvalidOperation
from flask import Blueprint, abort, current_app, jsonify, render_template, request
from sqlalchemy import or_
from database import db
from models.product import Category, Product
from services.auth_service import admin_required

products_bp = Blueprint("products", __name__)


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


@products_bp.route("/")
def home_page():
    categories = Category.query.order_by(Category.id.asc()).all()
    featured_products = (
        Product.query.filter_by(is_featured=True)
        .order_by(Product.created_at.desc())
        .limit(8)
        .all()
    )
    new_arrivals = (
        Product.query.filter_by(is_new_arrival=True)
        .order_by(Product.created_at.desc())
        .limit(4)
        .all()
    )
    best_sellers = (
        Product.query.filter_by(is_best_seller=True)
        .order_by(Product.review_count.desc())
        .limit(4)
        .all()
    )
    return render_template(
        "index.html",
        categories=categories,
        featured_products=featured_products,
        new_arrivals=new_arrivals,
        best_sellers=best_sellers,
    )


@products_bp.route("/shop")
def shop_page():
    categories = Category.query.order_by(Category.name.asc()).all()
    return render_template("shop.html", categories=categories)


@products_bp.route("/product/<int:product_id>")
def product_details_page(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        abort(404)
    related_products = (
        Product.query.filter(
            Product.category == product.category,
            Product.id != product.id,
        )
        .order_by(Product.is_best_seller.desc(), Product.created_at.desc())
        .limit(4)
        .all()
    )
    return render_template(
        "product_details.html",
        product=product,
        related_products=related_products,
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


@products_bp.route("/api/products", methods=["GET"])
def api_list_products():
    query = Product.query

    search = (request.args.get("search") or "").strip()
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                Product.name.ilike(pattern),
                Product.description.ilike(pattern),
                Product.category.ilike(pattern),
            )
        )

    category_param = (request.args.get("category") or "").strip()
    if category_param and category_param.lower() != "all":
        matched_cat = Category.query.filter(
            or_(
                db.func.lower(Category.name) == category_param.lower(),
                db.func.lower(Category.slug) == category_param.lower(),
            )
        ).first()
        target_name = matched_cat.name if matched_cat else category_param
        query = query.filter(db.func.lower(Product.category) == target_name.lower())

    min_price = request.args.get("min_price")
    if min_price not in (None, ""):
        try:
            query = query.filter(Product.price >= Decimal(str(min_price)))
        except (InvalidOperation, ValueError):
            return jsonify({"error": "Invalid min_price filter."}), 400

    max_price = request.args.get("max_price")
    if max_price not in (None, ""):
        try:
            query = query.filter(Product.price <= Decimal(str(max_price)))
        except (InvalidOperation, ValueError):
            return jsonify({"error": "Invalid max_price filter."}), 400

    if request.args.get("featured") == "true":
        query = query.filter(Product.is_featured.is_(True))
    if request.args.get("new_arrival") == "true":
        query = query.filter(Product.is_new_arrival.is_(True))
    if request.args.get("best_seller") == "true":
        query = query.filter(Product.is_best_seller.is_(True))
    if request.args.get("in_stock") == "true":
        query = query.filter(Product.stock > 0)

    sort = (request.args.get("sort") or "newest").strip()
    if sort == "price_asc":
        query = query.order_by(Product.price.asc(), Product.id.desc())
    elif sort == "price_desc":
        query = query.order_by(Product.price.desc(), Product.id.desc())
    elif sort == "popular":
        query = query.order_by(Product.review_count.desc(), Product.rating.desc())
    elif sort == "rating":
        query = query.order_by(Product.rating.desc(), Product.review_count.desc())
    else:
        query = query.order_by(Product.created_at.desc(), Product.id.desc())

    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    try:
        default_size = current_app.config.get("DEFAULT_PAGE_SIZE", 8)
        per_page = min(100, max(1, int(request.args.get("per_page", default_size))))
    except ValueError:
        per_page = 8

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify(
        {
            "products": [p.to_dict() for p in pagination.items],
            "pagination": {
                "page": pagination.page,
                "per_page": pagination.per_page,
                "total": pagination.total,
                "pages": pagination.pages,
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

    return jsonify(
        {
            "product": product.to_dict(),
            "related_products": [item.to_dict() for item in related],
        }
    ), 200


@products_bp.route("/api/products", methods=["POST"])
@admin_required
def api_create_product():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    description = (data.get("description") or "").strip()
    category = (data.get("category") or "").strip()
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
        stock = _parse_int(data.get("stock"), "Stock", default=0)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    if original_price is not None and original_price <= price:
        original_price = None

    # Ensure category exists in categories table
    existing_cat = Category.query.filter(
        db.func.lower(Category.name) == category.lower()
    ).first()
    if not existing_cat:
        slug = "-".join(category.lower().split())
        db.session.add(Category(name=category, slug=slug, image=image))
    else:
        category = existing_cat.name

    product = Product(
        name=name,
        description=description,
        price=price,
        original_price=original_price,
        image=image,
        category=category,
        stock=stock,
        rating=Decimal(str(data.get("rating", 4.8))),
        review_count=_parse_int(data.get("review_count"), "Review count", default=0),
        is_featured=bool(data.get("is_featured", False)),
        is_new_arrival=bool(data.get("is_new_arrival", True)),
        is_best_seller=bool(data.get("is_best_seller", False)),
    )
    db.session.add(product)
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

    if "image" in data:
        image = (data.get("image") or "").strip()
        if image:
            product.image = image

    try:
        if "price" in data:
            product.price = _parse_decimal(data.get("price"), "Price")
        if "original_price" in data:
            orig = _parse_decimal(
                data.get("original_price"), "Original price", allow_none=True
            )
            product.original_price = orig if (orig and orig > product.price) else None
        if "stock" in data:
            product.stock = _parse_int(data.get("stock"), "Stock")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    for bool_field in ("is_featured", "is_new_arrival", "is_best_seller"):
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

    db.session.delete(product)
    db.session.commit()
    return jsonify({"message": "Product deleted successfully."}), 200
