import os
import uuid
from flask import Blueprint, current_app, jsonify, render_template, request
from werkzeug.utils import secure_filename
from database import db
from models.order import ORDER_STATUSES, Order
from models.product import Category, Product
from models.user import User
from services.auth_service import admin_required

admin_bp = Blueprint("admin", __name__)


def _allowed_image(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get(
        "ALLOWED_IMAGE_EXTENSIONS", {"png", "jpg", "jpeg", "webp", "gif"}
    )
    return ext in allowed


@admin_bp.route("/admin")
@admin_required
def dashboard_page():
    return render_template("admin/dashboard.html", active_tab="overview")


@admin_bp.route("/admin/products")
@admin_required
def products_page():
    return render_template("admin/products.html", active_tab="products")


@admin_bp.route("/admin/orders")
@admin_required
def orders_page():
    return render_template(
        "admin/orders.html",
        active_tab="orders",
        order_statuses=ORDER_STATUSES,
    )


@admin_bp.route("/admin/customers")
@admin_required
def customers_page():
    return render_template("admin/customers.html", active_tab="customers")


@admin_bp.route("/api/admin/stats", methods=["GET"])
@admin_required
def api_admin_stats():
    total_products = Product.query.count()
    total_customers = User.query.filter_by(role="customer").count()
    total_orders = Order.query.count()

    revenue_sum = (
        db.session.query(db.func.coalesce(db.func.sum(Order.total_amount), 0))
        .filter(Order.status != "Cancelled")
        .scalar()
    )
    total_revenue = round(float(revenue_sum or 0), 2)

    low_stock_products = (
        Product.query.filter(Product.stock <= 5).order_by(Product.stock.asc()).all()
    )
    pending_orders_count = Order.query.filter(
        Order.status.in_(["Pending", "Confirmed", "Processing"])
    ).count()

    recent_orders = (
        Order.query.order_by(Order.created_at.desc()).limit(6).all()
    )

    category_rows = (
        db.session.query(Product.category, db.func.count(Product.id))
        .group_by(Product.category)
        .all()
    )
    category_breakdown = [
        {"category": cat, "count": count} for cat, count in category_rows
    ]

    return jsonify(
        {
            "stats": {
                "total_products": total_products,
                "total_customers": total_customers,
                "total_orders": total_orders,
                "total_revenue": total_revenue,
                "low_stock_count": len(low_stock_products),
                "pending_orders_count": pending_orders_count,
            },
            "low_stock_products": [p.to_dict() for p in low_stock_products],
            "recent_orders": [o.to_dict() for o in recent_orders],
            "category_breakdown": category_breakdown,
        }
    ), 200


@admin_bp.route("/api/admin/orders", methods=["GET"])
@admin_required
def api_admin_orders():
    status = (request.args.get("status") or "").strip()
    search = (request.args.get("search") or "").strip()

    query = Order.query
    if status and status != "All":
        query = query.filter(Order.status == status)
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            db.or_(
                Order.order_number.ilike(pattern),
                Order.customer_name.ilike(pattern),
                Order.customer_email.ilike(pattern),
            )
        )

    orders = query.order_by(Order.created_at.desc()).all()
    return jsonify({"orders": [o.to_dict() for o in orders]}), 200


@admin_bp.route("/api/admin/customers", methods=["GET"])
@admin_required
def api_admin_customers():
    customers = (
        User.query.filter_by(role="customer")
        .order_by(User.created_at.desc())
        .all()
    )
    return jsonify(
        {"customers": [c.to_dict(include_stats=True) for c in customers]}
    ), 200


@admin_bp.route("/api/admin/customers/<int:user_id>", methods=["GET"])
@admin_required
def api_admin_customer_detail(user_id: int):
    customer = db.session.get(User, user_id)
    if not customer:
        return jsonify({"error": "Customer not found."}), 404
    return jsonify(
        {
            "customer": customer.to_dict(include_stats=True),
            "orders": [o.to_dict() for o in customer.orders],
        }
    ), 200


@admin_bp.route("/api/admin/categories", methods=["POST"])
@admin_required
def api_admin_create_category():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    description = (data.get("description") or "").strip()
    image = (data.get("image") or "").strip() or "/static/images/prod-headphones.jpg"

    if len(name) < 2:
        return jsonify({"error": "Category name must be at least 2 characters."}), 400

    existing = Category.query.filter(
        db.func.lower(Category.name) == name.lower()
    ).first()
    if existing:
        return jsonify({"error": "Category already exists."}), 409

    slug = "-".join(name.lower().replace("&", "and").split())
    category = Category(name=name, slug=slug, description=description, image=image)
    db.session.add(category)
    db.session.commit()
    return jsonify(
        {"message": "Category created.", "category": category.to_dict(0)}
    ), 201


@admin_bp.route("/api/admin/categories/<int:cat_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_category(cat_id: int):
    category = db.session.get(Category, cat_id)
    if not category:
        return jsonify({"error": "Category not found."}), 404
    linked_count = Product.query.filter(
        db.func.lower(Product.category) == category.name.lower()
    ).count()
    if linked_count > 0:
        return (
            jsonify(
                {
                    "error": f"Cannot delete '{category.name}' while {linked_count} product(s) use it."
                }
            ),
            400,
        )
    db.session.delete(category)
    db.session.commit()
    return jsonify({"message": "Category deleted."}), 200


@admin_bp.route("/api/admin/upload", methods=["POST"])
@admin_required
def api_admin_upload_image():
    if "image" not in request.files:
        return jsonify({"error": "No image file provided."}), 400

    file = request.files["image"]
    if not file or file.filename == "":
        return jsonify({"error": "No file selected."}), 400

    if not _allowed_image(file.filename):
        return (
            jsonify(
                {"error": "Invalid file type. Allowed: png, jpg, jpeg, webp, gif."}
            ),
            400,
        )

    safe_name = secure_filename(file.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"prod-{uuid.uuid4().hex[:10]}.{ext}"

    upload_dir = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    save_path = os.path.join(upload_dir, unique_name)
    file.save(save_path)

    return jsonify({"image_url": f"/static/images/uploads/{unique_name}"}), 201
