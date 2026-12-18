import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import Blueprint, current_app, jsonify, render_template, request
from werkzeug.utils import secure_filename
from database import db
from models.extras import Coupon, Notification, ReturnRequest, Review
from models.order import ORDER_STATUSES, Order, OrderItem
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


@admin_bp.route("/admin/promotions")
@admin_required
def promotions_page():
    return render_template("admin/promotions.html", active_tab="promotions")


@admin_bp.route("/admin/reviews")
@admin_required
def reviews_page():
    return render_template("admin/reviews.html", active_tab="reviews")


@admin_bp.route("/admin/returns")
@admin_required
def returns_page():
    return render_template("admin/returns.html", active_tab="returns")


@admin_bp.route("/api/admin/stats", methods=["GET"])
@admin_required
def api_admin_stats():
    total_products = Product.query.count()
    total_customers = User.query.filter_by(role="customer").count()
    total_orders = Order.query.count()

    valid_orders = Order.query.filter(Order.status != "Cancelled").all()
    total_revenue = round(sum(float(o.total_amount) for o in valid_orders), 2)

    now = datetime.now(timezone.utc)
    daily_sales = round(
        sum(
            float(o.total_amount)
            for o in valid_orders
            if o.created_at
            and (
                o.created_at.replace(tzinfo=timezone.utc)
                if o.created_at.tzinfo is None
                else o.created_at
            )
            >= now - timedelta(days=1)
        ),
        2,
    )
    weekly_sales = round(
        sum(
            float(o.total_amount)
            for o in valid_orders
            if o.created_at
            and (
                o.created_at.replace(tzinfo=timezone.utc)
                if o.created_at.tzinfo is None
                else o.created_at
            )
            >= now - timedelta(days=7)
        ),
        2,
    )
    monthly_sales = round(
        sum(
            float(o.total_amount)
            for o in valid_orders
            if o.created_at
            and (
                o.created_at.replace(tzinfo=timezone.utc)
                if o.created_at.tzinfo is None
                else o.created_at
            )
            >= now - timedelta(days=30)
        ),
        2,
    )

    # Last 7 days daily revenue series for chart
    daily_series = []
    for offset in range(6, -1, -1):
        day_dt = (now - timedelta(days=offset)).date()
        day_rev = round(
            sum(
                float(o.total_amount)
                for o in valid_orders
                if o.created_at and o.created_at.date() == day_dt
            ),
            2,
        )
        daily_series.append(
            {"label": day_dt.strftime("%b %d"), "revenue": day_rev}
        )

    # Top-selling products
    top_rows = (
        db.session.query(
            OrderItem.product_name,
            db.func.sum(OrderItem.quantity).label("units_sold"),
            db.func.sum(OrderItem.quantity * OrderItem.price).label("revenue"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status != "Cancelled")
        .group_by(OrderItem.product_name)
        .order_by(db.desc("units_sold"))
        .limit(5)
        .all()
    )
    top_selling = [
        {
            "name": row[0],
            "units_sold": int(row[1] or 0),
            "revenue": round(float(row[2] or 0), 2),
        }
        for row in top_rows
    ]

    low_stock_products = (
        Product.query.filter(Product.stock <= 5).order_by(Product.stock.asc()).all()
    )
    pending_orders_count = Order.query.filter(
        Order.status.in_(["Pending", "Confirmed", "Processing"])
    ).count()
    pending_returns_count = ReturnRequest.query.filter_by(status="Requested").count()
    active_coupons_count = Coupon.query.filter_by(is_active=True).count()

    recent_orders = Order.query.order_by(Order.created_at.desc()).limit(6).all()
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
                "daily_sales": daily_sales,
                "weekly_sales": weekly_sales,
                "monthly_sales": monthly_sales,
                "low_stock_count": len(low_stock_products),
                "pending_orders_count": pending_orders_count,
                "pending_returns_count": pending_returns_count,
                "active_coupons_count": active_coupons_count,
            },
            "daily_series": daily_series,
            "top_selling": top_selling,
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
    subcats = data.get("subcategories") or []
    if isinstance(subcats, str):
        subcats = [s.strip() for s in subcats.split(",") if s.strip()]

    if len(name) < 2:
        return jsonify({"error": "Category name must be at least 2 characters."}), 400

    existing = Category.query.filter(
        db.func.lower(Category.name) == name.lower()
    ).first()
    if existing:
        return jsonify({"error": "Category already exists."}), 409

    slug = "-".join(name.lower().replace("&", "and").split())
    category = Category(
        name=name,
        slug=slug,
        description=description,
        image=image,
        subcategories=json.dumps(subcats),
    )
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


# ----------------- Admin Coupon Management -----------------
@admin_bp.route("/api/admin/coupons", methods=["GET", "POST"])
@admin_required
def api_admin_coupons():
    if request.method == "GET":
        coupons = Coupon.query.order_by(Coupon.id.desc()).all()
        return jsonify({"coupons": [c.to_dict() for c in coupons]}), 200

    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    description = (data.get("description") or "").strip()
    discount_type = (data.get("discount_type") or "percent").strip()
    try:
        discount_value = Decimal(str(data.get("discount_value", 0)))
        min_order = Decimal(str(data.get("min_order_amount", 0) or 0))
        max_disc = (
            Decimal(str(data.get("max_discount")))
            if data.get("max_discount") not in (None, "")
            else None
        )
    except Exception:
        return jsonify({"error": "Invalid numeric values for coupon."}), 400

    if len(code) < 3 or discount_value <= 0:
        return jsonify({"error": "Valid coupon code and positive discount are required."}), 400
    if Coupon.query.filter_by(code=code).first():
        return jsonify({"error": f"Coupon '{code}' already exists."}), 409

    coupon = Coupon(
        code=code,
        description=description or f"{code} promotional discount",
        discount_type=discount_type if discount_type in ("percent", "fixed") else "percent",
        discount_value=discount_value,
        min_order_amount=min_order,
        max_discount=max_disc,
        is_active=bool(data.get("is_active", True)),
        expires_at=datetime.now(timezone.utc) + timedelta(days=int(data.get("valid_days", 60))),
    )
    db.session.add(coupon)
    db.session.commit()
    return jsonify({"message": "Coupon created.", "coupon": coupon.to_dict()}), 201


@admin_bp.route("/api/admin/coupons/<int:coupon_id>/toggle", methods=["PUT"])
@admin_required
def api_admin_toggle_coupon(coupon_id: int):
    coupon = db.session.get(Coupon, coupon_id)
    if not coupon:
        return jsonify({"error": "Coupon not found."}), 404
    coupon.is_active = not coupon.is_active
    db.session.commit()
    return jsonify({"coupon": coupon.to_dict()}), 200


@admin_bp.route("/api/admin/coupons/<int:coupon_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_coupon(coupon_id: int):
    coupon = db.session.get(Coupon, coupon_id)
    if not coupon:
        return jsonify({"error": "Coupon not found."}), 404
    db.session.delete(coupon)
    db.session.commit()
    return jsonify({"message": "Coupon deleted."}), 200


# ----------------- Admin Review Moderation -----------------
@admin_bp.route("/api/admin/reviews", methods=["GET"])
@admin_required
def api_admin_reviews():
    reviews = Review.query.order_by(Review.created_at.desc()).all()
    return jsonify({"reviews": [r.to_dict() for r in reviews]}), 200


@admin_bp.route("/api/admin/reviews/<int:review_id>/toggle", methods=["PUT"])
@admin_required
def api_admin_toggle_review(review_id: int):
    review = db.session.get(Review, review_id)
    if not review:
        return jsonify({"error": "Review not found."}), 404
    review.is_approved = not review.is_approved
    db.session.commit()
    return jsonify({"review": review.to_dict()}), 200


@admin_bp.route("/api/admin/reviews/<int:review_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_review(review_id: int):
    review = db.session.get(Review, review_id)
    if not review:
        return jsonify({"error": "Review not found."}), 404
    db.session.delete(review)
    db.session.commit()
    return jsonify({"message": "Review deleted."}), 200


# ----------------- Admin Return & Refund Management -----------------
@admin_bp.route("/api/admin/returns", methods=["GET"])
@admin_required
def api_admin_returns():
    rows = ReturnRequest.query.order_by(ReturnRequest.created_at.desc()).all()
    return jsonify({"returns": [r.to_dict() for r in rows]}), 200


@admin_bp.route("/api/admin/returns/<int:return_id>", methods=["PUT"])
@admin_required
def api_admin_update_return(return_id: int):
    rr = db.session.get(ReturnRequest, return_id)
    if not rr:
        return jsonify({"error": "Return request not found."}), 404
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    if new_status not in ("Requested", "Approved", "Refunded", "Rejected"):
        return jsonify({"error": "Invalid return status."}), 400
    rr.status = new_status
    rr.admin_notes = (data.get("admin_notes") or rr.admin_notes or "").strip()[:255]
    db.session.add(
        Notification(
            user_id=rr.user_id,
            title=f"{rr.request_type} Update ({rr.order.order_number if rr.order else ''})",
            message=f"Your {rr.request_type.lower()} request status is now {new_status}.",
            link="/orders",
        )
    )
    db.session.commit()
    return jsonify({"message": "Return request updated.", "return_request": rr.to_dict()}), 200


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
