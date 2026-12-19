import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from flask import Blueprint, Response, current_app, jsonify, render_template, request
from werkzeug.utils import secure_filename
from database import db
from models.extras import (
    AuditLog,
    CONVERSATION_STATUSES,
    CancellationRequest,
    Coupon,
    Notification,
    RETURN_STATUSES,
    ReturnPolicy,
    ReturnRequest,
    Review,
    SmsLog,
    SupportConversation,
    SupportMessage,
)
from models.notifications import NotificationOutbox, NotificationPreference, NotificationTemplate
from models.operations import StoreTaxSetting
from models.order import ORDER_STATUSES, Order, OrderItem, PaymentTransaction, RefundTransaction
from models.product import Brand, Category, Product, ProductImage, ProductVariant
from models.user import User
from services.auth_service import admin_required, get_current_user
from services.order_service import OrderError, release_expired_reservations
from services.otp_service import notify_order_sms_event
from services.razorpay_service import (
    get_razorpay_config,
    reconcile_razorpay_transaction,
    refund_razorpay_payment,
)
from services.refund_return_service import (
    PostPurchaseError,
    admin_inspect_return_inventory,
    admin_review_cancellation,
    admin_update_return_status,
    confirm_pending_cod_refund,
    process_refund_request,
)
from services.security_service import record_audit_log, validate_image_upload
from services.sms_service import EVENT_DLT_CONFIG_MAP, get_dlt_template_id, retry_failed_sms_log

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


@admin_bp.route("/admin/sms-logs")
@admin_required
def sms_logs_page():
    return render_template("admin/sms_logs.html", active_tab="sms_logs")


@admin_bp.route("/admin/payments")
@admin_required
def payments_page():
    return render_template("admin/payments.html", active_tab="payments")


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


@admin_bp.route("/api/admin/customers/<int:user_id>", methods=["GET", "PUT"])
@admin_required
def api_admin_customer_detail(user_id: int):
    customer = db.session.get(User, user_id)
    if not customer:
        return jsonify({"error": "Customer not found."}), 404

    if request.method == "PUT":
        current_admin = get_current_user()
        data = request.get_json(silent=True) or {}
        if current_admin and current_admin.id == customer.id:
            if data.get("is_active") is False or (data.get("role") and data.get("role") != "admin"):
                return jsonify({"error": "You cannot deactivate or demote your own admin session."}), 400
        if "is_active" in data:
            customer.is_active = bool(data.get("is_active"))
        if "role" in data:
            role_val = str(data.get("role") or "").strip().lower()
            if role_val not in ("customer", "admin"):
                return jsonify({"error": "Invalid role. Must be customer or admin."}), 400
            customer.role = role_val
        db.session.commit()
        record_audit_log(
            action="customer_updated",
            target_type="user",
            target_id=customer.id,
            details=f"is_active={customer.is_active}, role={customer.role}",
            actor_user=current_admin,
        )
        return jsonify({"message": "Customer permissions updated.", "customer": customer.to_dict(include_stats=True)}), 200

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
    from routes.products import recompute_product_rating

    review = db.session.get(Review, review_id)
    if not review:
        return jsonify({"error": "Review not found."}), 404
    review.is_approved = not review.is_approved
    db.session.flush()
    if review.product:
        recompute_product_rating(review.product)
    db.session.commit()
    record_audit_log(
        action="review_moderated",
        target_type="review",
        target_id=review.id,
        details=f"is_approved={review.is_approved} product_id={review.product_id}",
        actor_user=get_current_user(),
    )
    return jsonify({"review": review.to_dict()}), 200


@admin_bp.route("/api/admin/reviews/<int:review_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_review(review_id: int):
    from routes.products import recompute_product_rating

    review = db.session.get(Review, review_id)
    if not review:
        return jsonify({"error": "Review not found."}), 404
    prod = review.product
    pid = review.product_id
    db.session.delete(review)
    db.session.flush()
    if prod:
        recompute_product_rating(prod)
    db.session.commit()
    record_audit_log(
        action="review_deleted",
        target_type="review",
        target_id=review_id,
        details=f"product_id={pid}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Review deleted."}), 200


# ----------------- Admin Return, Cancellation & Refund Management -----------------
def _parse_date_bound(raw: str | None, end_of_day: bool = False):
    clean = (raw or "").strip()
    if not clean:
        return None
    try:
        dt = datetime.fromisoformat(clean[:10])
        if end_of_day:
            return dt + timedelta(days=1)
        return dt
    except ValueError:
        return None


@admin_bp.route("/api/admin/returns", methods=["GET"])
@admin_required
def api_admin_returns():
    status = (request.args.get("status") or "").strip()
    order_id_raw = (request.args.get("order_id") or "").strip()
    search = (request.args.get("search") or "").strip().lower()
    d_from = _parse_date_bound(request.args.get("date_from"), False)
    d_to = _parse_date_bound(request.args.get("date_to"), True)

    q = ReturnRequest.query
    if status and status != "All":
        q = q.filter(ReturnRequest.status == status)
    if order_id_raw and order_id_raw.isdigit():
        q = q.filter(ReturnRequest.order_id == int(order_id_raw))
    if d_from:
        q = q.filter(ReturnRequest.created_at >= d_from)
    if d_to:
        q = q.filter(ReturnRequest.created_at < d_to)

    rows = q.order_by(ReturnRequest.created_at.desc()).all()
    out = []
    for r in rows:
        item = r.to_dict()
        if search:
            hay = " ".join(
                [
                    item.get("order_number", ""),
                    item.get("customer_name", ""),
                    item.get("customer_email", ""),
                    item.get("reason", ""),
                ]
            ).lower()
            if search not in hay:
                continue
        item["order_total"] = float(r.order.total_amount) if r.order else 0.0
        item["order_refunded"] = float(r.order.total_refunded_amount or 0) if r.order else 0.0
        item["payment_gateway"] = r.order.payment_gateway if r.order else ""
        item["payment_method"] = r.order.payment_method if r.order else ""
        out.append(item)
    return jsonify({"returns": out, "allowed_statuses": list(RETURN_STATUSES)}), 200


@admin_bp.route("/api/admin/returns/<int:return_id>", methods=["PUT"])
@admin_required
def api_admin_update_return(return_id: int):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    try:
        rr = admin_update_return_status(
            return_id=return_id,
            new_status=new_status,
            admin_notes=data.get("admin_notes") or "",
            pickup_status=data.get("pickup_status") or "",
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="return_status_updated",
        target_type="return_request",
        target_id=rr.id,
        details=f"status={rr.status} order_id={rr.order_id}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Return request updated.", "return_request": rr.to_dict()}), 200


@admin_bp.route("/api/admin/returns/<int:return_id>/inspect", methods=["POST"])
@admin_required
def api_admin_inspect_return(return_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        rr = admin_inspect_return_inventory(
            return_id=return_id,
            disposition=data.get("disposition") or "",
            inspection_notes=data.get("inspection_notes") or "",
            admin_user=admin,
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="return_inspected",
        target_type="return_request",
        target_id=rr.id,
        details=f"disposition={rr.inventory_disposition} status={rr.status}",
        actor_user=admin,
    )
    return jsonify({"message": "Return inspected and inventory disposition recorded.", "return_request": rr.to_dict()}), 200


@admin_bp.route("/api/admin/cancellations", methods=["GET"])
@admin_required
def api_admin_cancellations():
    status = (request.args.get("status") or "").strip()
    q = CancellationRequest.query
    if status and status != "All":
        q = q.filter(CancellationRequest.status == status)
    rows = q.order_by(CancellationRequest.created_at.desc()).all()
    return jsonify({"cancellations": [c.to_dict() for c in rows]}), 200


@admin_bp.route("/api/admin/cancellations/<int:cancel_id>", methods=["PUT"])
@admin_required
def api_admin_review_cancellation(cancel_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        cr = admin_review_cancellation(
            cancellation_id=cancel_id,
            decision=data.get("decision") or "",
            admin_user=admin,
            admin_notes=data.get("admin_notes") or "",
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="cancellation_reviewed",
        target_type="cancellation_request",
        target_id=cr.id,
        details=f"decision={cr.status} order_id={cr.order_id} stock_released={cr.stock_released}",
        actor_user=admin,
    )
    return jsonify({"message": f"Cancellation request {cr.status.lower()}.", "cancellation_request": cr.to_dict()}), 200


@admin_bp.route("/api/admin/refunds", methods=["GET", "POST"])
@admin_required
def api_admin_refunds():
    if request.method == "GET":
        status = (request.args.get("status") or request.args.get("refund_status") or "").strip().lower()
        order_id_raw = (request.args.get("order_id") or "").strip()
        search = (request.args.get("search") or "").strip().lower()
        d_from = _parse_date_bound(request.args.get("date_from"), False)
        d_to = _parse_date_bound(request.args.get("date_to"), True)

        q = RefundTransaction.query
        if status and status != "all":
            q = q.filter(RefundTransaction.status == status)
        if order_id_raw and order_id_raw.isdigit():
            q = q.filter(RefundTransaction.order_id == int(order_id_raw))
        if d_from:
            q = q.filter(RefundTransaction.created_at >= d_from)
        if d_to:
            q = q.filter(RefundTransaction.created_at < d_to)
        rows = q.order_by(RefundTransaction.created_at.desc()).limit(250).all()
        out = []
        for rf in rows:
            d = rf.to_dict()
            if search:
                hay = " ".join(
                    [
                        d.get("order_number", ""),
                        d.get("customer_name", ""),
                        d.get("customer_email", ""),
                        d.get("provider_refund_id", ""),
                        d.get("manual_reference", ""),
                    ]
                ).lower()
                if search not in hay:
                    continue
            out.append(d)
        return jsonify({"refunds": out}), 200

    data = request.get_json(silent=True) or {}
    try:
        order_id = int(data.get("order_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid order_id is required."}), 400

    admin = get_current_user()
    try:
        result = process_refund_request(
            order_id=order_id,
            amount_rupees=data.get("amount"),
            reason=data.get("reason") or "",
            admin_notes=data.get("admin_notes") or "",
            return_request_id=int(data["return_request_id"]) if data.get("return_request_id") not in (None, "") else None,
            payment_transaction_id=int(data["payment_transaction_id"]) if data.get("payment_transaction_id") not in (None, "") else None,
            manual_reference=data.get("manual_reference") or "",
            mark_manual_pending=bool(data.get("mark_manual_pending", False)),
            idempotency_key=data.get("idempotency_key"),
            admin_user=admin,
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="refund_initiated",
        target_type="refund_transaction",
        target_id=result["refund"]["id"],
        details=f"order_id={order_id} mode={result['refund']['refund_mode']} amt={result['refund']['amount']} status={result['refund']['status']}",
        actor_user=admin,
    )
    return jsonify({"message": f"Refund status: {result['refund']['status']}.", **result}), 201 if not result.get("duplicate") else 200


@admin_bp.route("/api/admin/refunds/<int:refund_id>/confirm-cod", methods=["POST"])
@admin_required
def api_admin_confirm_cod_refund(refund_id: int):
    data = request.get_json(silent=True) or {}
    admin = get_current_user()
    try:
        result = confirm_pending_cod_refund(
            refund_id=refund_id,
            manual_reference=data.get("manual_reference") or "",
            admin_notes=data.get("admin_notes") or "",
            admin_user=admin,
        )
    except PostPurchaseError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="manual_cod_refund_confirmed",
        target_type="refund_transaction",
        target_id=refund_id,
        details=f"ref={result['refund']['manual_reference']} amt={result['refund']['amount']}",
        actor_user=admin,
    )
    return jsonify({"message": "Manual COD refund settled cleanly.", **result}), 200


@admin_bp.route("/api/admin/return-policies", methods=["GET", "PUT"])
@admin_required
def api_admin_return_policies():
    if request.method == "GET":
        rows = ReturnPolicy.query.order_by(ReturnPolicy.category_name.asc()).all()
        return jsonify({"policies": [p.to_dict() for p in rows]}), 200

    data = request.get_json(silent=True) or {}
    cat_name = (data.get("category_name") or data.get("category") or "*").strip()[:80]
    row = ReturnPolicy.query.filter(
        db.func.lower(ReturnPolicy.category_name) == cat_name.lower()
    ).first()
    if not row:
        row = ReturnPolicy(category_name=cat_name)
        db.session.add(row)
    if "is_returnable" in data:
        row.is_returnable = bool(data["is_returnable"])
    if "return_window_days" in data and data["return_window_days"] not in (None, ""):
        row.return_window_days = max(0, min(90, int(data["return_window_days"])))
    if "requires_proof_image" in data:
        row.requires_proof_image = bool(data["requires_proof_image"])
    elif "requires_evidence_for_damage" in data:
        row.requires_proof_image = bool(data["requires_evidence_for_damage"])
    if "notes" in data:
        row.notes = (data.get("notes") or "").strip()[:255] or None
    db.session.commit()
    record_audit_log(
        action="return_policy_updated",
        target_type="return_policy",
        target_id=row.id,
        details=f"cat={row.category_name} returnable={row.is_returnable} days={row.return_window_days}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Return policy saved.", "policy": row.to_dict()}), 200


@admin_bp.route("/api/admin/sms-logs", methods=["GET"])
@admin_required
def api_admin_sms_logs():
    event_filter = (request.args.get("event_type") or "").strip()
    status_filter = (request.args.get("status") or "").strip()
    q = SmsLog.query
    if event_filter:
        q = q.filter(SmsLog.event_type == event_filter)
    if status_filter:
        q = q.filter(SmsLog.status == status_filter)
    logs = q.order_by(SmsLog.created_at.desc()).limit(150).all()

    provider = (current_app.config.get("SMS_PROVIDER") or "development").lower()
    readiness = {
        "provider": provider,
        "auth_key_configured": bool(current_app.config.get("MSG91_AUTH_KEY")),
        "pe_id_configured": bool(current_app.config.get("MSG91_DLT_PE_ID")),
        "sender_id": current_app.config.get("MSG91_SENDER_ID", "VELORA"),
        "webhook_secret_configured": bool(current_app.config.get("MSG91_WEBHOOK_SECRET")),
        "templates_configured": {
            ev: bool(get_dlt_template_id(ev)) for ev in EVENT_DLT_CONFIG_MAP
        },
    }
    readiness["production_ready"] = (
        provider == "msg91"
        and readiness["auth_key_configured"]
        and readiness["pe_id_configured"]
        and readiness["webhook_secret_configured"]
        and all(readiness["templates_configured"].values())
    )
    return jsonify({"logs": [row.to_dict() for row in logs], "readiness": readiness}), 200


@admin_bp.route("/api/admin/sms-logs/<int:log_id>/retry", methods=["POST"])
@admin_required
def api_admin_retry_sms(log_id: int):
    try:
        updated = retry_failed_sms_log(log_id)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    return jsonify({"message": "Retry attempted.", "log": updated}), 200


@admin_bp.route("/api/admin/payments", methods=["GET"])
@admin_required
def api_admin_payments():
    status = (request.args.get("status") or "").strip().lower()
    gateway = (request.args.get("gateway") or "").strip().lower()
    search = (request.args.get("search") or "").strip().lower()

    query = PaymentTransaction.query
    if status:
        query = query.filter(PaymentTransaction.status == status)
    if gateway:
        query = query.filter(PaymentTransaction.gateway == gateway)
    txs = query.order_by(PaymentTransaction.created_at.desc()).limit(250).all()

    results = []
    for tx in txs:
        item = tx.to_dict()
        order = db.session.get(Order, tx.order_id) if tx.order_id else None
        customer = db.session.get(User, tx.user_id) if tx.user_id else None
        item["order_number"] = order.order_number if order else ""
        item["order_status"] = order.status if order else ""
        item["subtotal_amount"] = float(order.subtotal_amount) if order else 0.0
        item["discount_amount"] = float(order.discount_amount or 0) if order else 0.0
        item["taxable_amount"] = float(order.taxable_amount or 0) if order else 0.0
        item["cgst_amount"] = float(order.cgst_amount or 0) if order else 0.0
        item["sgst_amount"] = float(order.sgst_amount or 0) if order else 0.0
        item["igst_amount"] = float(order.igst_amount or 0) if order else 0.0
        item["total_tax_amount"] = float(order.total_tax_amount or 0) if order else 0.0
        item["shipping_cost"] = float(order.shipping_cost or 0) if order else 0.0
        item["inventory_reservation_status"] = order.inventory_reservation_status if order else "none"
        item["customer_name"] = customer.name if customer else ""
        item["customer_email"] = customer.email if customer else ""
        if search:
            hay = " ".join([
                item["order_number"],
                item["customer_name"],
                item["customer_email"],
                item.get("razorpay_order_id") or "",
                item.get("razorpay_payment_id") or "",
                item.get("refund_id") or "",
            ]).lower()
            if search not in hay:
                continue
        results.append(item)

    return jsonify(
        {
            "transactions": results,
            "readiness": get_razorpay_config(),
        }
    ), 200


@admin_bp.route("/api/admin/payments/<int:tx_id>/refund", methods=["POST"])
@admin_required
def api_admin_refund_payment(tx_id: int):
    data = request.get_json(silent=True) or {}
    amount_val = data.get("amount")
    amount_rupees = None
    if amount_val not in (None, ""):
        try:
            amount_rupees = float(amount_val)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid refund amount."}), 400
    reason = (data.get("reason") or "Admin initiated refund").strip()

    try:
        result = refund_razorpay_payment(tx_id, amount_rupees=amount_rupees, reason=reason)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code

    return jsonify({"message": "Refund processed.", **result}), 200


@admin_bp.route("/api/admin/payments/<int:tx_id>/reconcile", methods=["POST"])
@admin_required
def api_admin_reconcile_payment(tx_id: int):
    try:
        result = reconcile_razorpay_transaction(tx_id)
    except OrderError as err:
        return jsonify({"error": err.message}), err.status_code
    record_audit_log(
        action="payment_reconcile",
        target_type="payment_transaction",
        target_id=tx_id,
        details=f"reconciled={result.get('reconciled')} status={result.get('status')}",
        actor_user=get_current_user(),
    )
    return jsonify(result), 200


@admin_bp.route("/api/admin/audit-logs", methods=["GET"])
@admin_required
def api_admin_audit_logs():
    rows = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(200).all()
    return jsonify({"audit_logs": [r.to_dict() for r in rows]}), 200


@admin_bp.route("/api/admin/tax-settings", methods=["GET", "PUT"])
@admin_required
def api_admin_tax_settings():
    row = StoreTaxSetting.query.order_by(StoreTaxSetting.id.asc()).first()
    if request.method == "GET":
        if not row:
            row = StoreTaxSetting(
                seller_state="Karnataka",
                default_gst_rate=Decimal("0.00"),
                prices_tax_inclusive=True,
                reservation_ttl_minutes=15,
            )
        return jsonify({"tax_settings": row.to_dict()}), 200

    data = request.get_json(silent=True) or {}
    if not row:
        row = StoreTaxSetting()
        db.session.add(row)
    if "seller_state" in data and str(data["seller_state"]).strip():
        row.seller_state = str(data["seller_state"]).strip()[:80]
    if "seller_gstin" in data:
        row.seller_gstin = (data.get("seller_gstin") or "").strip()[:30] or None
    if "default_gst_rate" in data and data["default_gst_rate"] not in (None, ""):
        try:
            rate = Decimal(str(data["default_gst_rate"]))
        except Exception:
            return jsonify({"error": "Invalid default_gst_rate."}), 400
        if rate < 0 or rate > 28:
            return jsonify({"error": "GST rate must be between 0 and 28%."}), 400
        row.default_gst_rate = rate
    if "prices_tax_inclusive" in data:
        row.prices_tax_inclusive = bool(data["prices_tax_inclusive"])
    if "reservation_ttl_minutes" in data and data["reservation_ttl_minutes"] not in (None, ""):
        row.reservation_ttl_minutes = max(1, min(120, int(data["reservation_ttl_minutes"])))

    db.session.commit()
    record_audit_log(
        action="tax_settings_updated",
        target_type="tax_settings",
        target_id=row.id,
        details=f"state={row.seller_state} default_gst={row.default_gst_rate} inclusive={row.prices_tax_inclusive}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Tax settings updated.", "tax_settings": row.to_dict()}), 200


@admin_bp.route("/api/admin/products/<int:product_id>/tax", methods=["PUT"])
@admin_required
def api_admin_product_tax(product_id: int):
    product = db.session.get(Product, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404
    data = request.get_json(silent=True) or {}
    if "hsn_code" in data:
        product.hsn_code = (data.get("hsn_code") or "").strip()[:20] or None
    if "gst_rate" in data:
        raw_r = data["gst_rate"]
        if raw_r in (None, ""):
            product.gst_rate = None
        else:
            rate = Decimal(str(raw_r))
            if rate < 0 or rate > 28:
                return jsonify({"error": "Product GST rate must be between 0 and 28%."}), 400
            product.gst_rate = rate
    if "tax_inclusive" in data:
        product.tax_inclusive = bool(data["tax_inclusive"])

    db.session.commit()
    record_audit_log(
        action="product_tax_updated",
        target_type="product",
        target_id=product.id,
        details=f"hsn={product.hsn_code or ''} gst_rate={product.gst_rate} inclusive={product.tax_inclusive}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": "Product tax configuration saved.", "product": product.to_dict()}), 200


@admin_bp.route("/api/admin/inventory/release-expired", methods=["POST"])
@admin_required
def api_admin_release_expired():
    released = release_expired_reservations()
    record_audit_log(
        action="release_expired_reservations",
        target_type="inventory",
        details=f"released_orders={released}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": f"Released {released} expired reservation(s).", "released_count": released}), 200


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

    ok_img, err_msg, raw_bytes = validate_image_upload(file)
    if not ok_img:
        return jsonify({"error": err_msg}), 400

    safe_name = secure_filename(file.filename)
    ext = safe_name.rsplit(".", 1)[1].lower()
    unique_name = f"prod-{uuid.uuid4().hex[:10]}.{ext}"

    upload_dir = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(upload_dir, exist_ok=True)
    save_path = os.path.join(upload_dir, unique_name)
    with open(save_path, "wb") as out_f:
        out_f.write(raw_bytes)

    record_audit_log(
        action="upload_product_image",
        target_type="media",
        target_id=unique_name,
        details=f"size={len(raw_bytes)}",
        actor_user=get_current_user(),
    )
    return jsonify({"image_url": f"/static/images/uploads/{unique_name}"}), 201


# ----------------- Phase 10H Admin Communication Dashboard -----------------
@admin_bp.route("/admin/notifications")
@admin_required
def admin_notifications_page():
    return render_template("admin/notifications.html", active_tab="notifications")


@admin_bp.route("/api/admin/notifications", methods=["GET"])
@admin_required
def api_admin_notifications():
    from services.notification_service import get_email_readiness, mask_email
    from services.sms_service import mask_mobile

    channel = (request.args.get("channel") or "").strip().lower()
    status = (request.args.get("status") or "").strip().lower()
    event_type = (request.args.get("event_type") or request.args.get("type") or "").strip().lower()
    category = (request.args.get("category") or "").strip().lower()
    search = (request.args.get("search") or request.args.get("customer") or "").strip().lower()
    user_id_raw = (request.args.get("user_id") or "").strip()

    q = NotificationOutbox.query
    if channel and channel != "all":
        q = q.filter(NotificationOutbox.channel == channel)
    if status and status != "all":
        q = q.filter(NotificationOutbox.status == status)
    if event_type and event_type != "all":
        q = q.filter(NotificationOutbox.event_type == event_type)
    if category and category != "all":
        q = q.filter(NotificationOutbox.category == category)
    if user_id_raw and user_id_raw.isdigit():
        q = q.filter(NotificationOutbox.user_id == int(user_id_raw))

    rows = q.order_by(NotificationOutbox.created_at.desc()).limit(250).all()
    out = []
    for r in rows:
        d = r.to_dict(include_pii_summary=True)
        if search:
            hay = " ".join(
                [
                    d.get("customer_name", ""),
                    d.get("recipient_masked", ""),
                    d.get("event_type", ""),
                    d.get("subject", ""),
                    str(d.get("order_id") or ""),
                ]
            ).lower()
            if search not in hay:
                continue
        out.append(d)

    all_recent = NotificationOutbox.query.order_by(NotificationOutbox.created_at.desc()).limit(500).all()
    summary = {
        "total": len(all_recent),
        "delivered": sum(1 for x in all_recent if x.status == "delivered"),
        "sent": sum(1 for x in all_recent if x.status == "sent"),
        "gateway_accepted": sum(1 for x in all_recent if x.status == "gateway_accepted"),
        "in_app_created": sum(1 for x in all_recent if x.status == "in_app_created"),
        "failed": sum(1 for x in all_recent if x.status == "failed"),
        "provider_unavailable": sum(1 for x in all_recent if x.status == "provider_unavailable"),
        "logged_dev": sum(1 for x in all_recent if x.status == "logged_dev"),
        "skipped_opt_out": sum(1 for x in all_recent if x.status == "skipped_opt_out"),
    }

    provider = (current_app.config.get("SMS_PROVIDER") or "development").lower()
    msg91_readiness = {
        "provider": provider,
        "auth_key_configured": bool(current_app.config.get("MSG91_AUTH_KEY")),
        "pe_id_configured": bool(current_app.config.get("MSG91_DLT_PE_ID")),
        "sender_id": current_app.config.get("MSG91_SENDER_ID", "VELORA"),
        "webhook_secret_configured": bool(current_app.config.get("MSG91_WEBHOOK_SECRET")),
        "templates_configured": {ev: bool(get_dlt_template_id(ev)) for ev in EVENT_DLT_CONFIG_MAP},
    }
    msg91_readiness["production_ready"] = (
        provider == "msg91"
        and msg91_readiness["auth_key_configured"]
        and msg91_readiness["pe_id_configured"]
        and msg91_readiness["webhook_secret_configured"]
        and all(msg91_readiness["templates_configured"].values())
    )

    # Privacy-safe promotional consent overview (masked contact details)
    customers = User.query.filter_by(role="customer").order_by(User.id.desc()).limit(100).all()
    pref_map = {p.user_id: p for p in NotificationPreference.query.all()}
    consents = []
    for c in customers:
        p = pref_map.get(c.id)
        consents.append(
            {
                "user_id": c.id,
                "name": c.name,
                "email_masked": mask_email(c.email),
                "mobile_masked": mask_mobile(c.mobile_number) if c.mobile_number else "",
                "sms_transactional_opt_in": bool(p.sms_transactional_enabled) if p else bool(c.sms_opt_in),
                "promotional_messages_opt_in": bool(p.promotional_messages) if p else False,
                "promotional_sms_opt_in": bool(p.promotional_sms_opt_in) if p else False,
                "promotional_email_opt_in": bool(p.promotional_email_opt_in) if p else False,
            }
        )

    return jsonify(
        {
            "outbox": out,
            "summary": summary,
            "msg91_readiness": msg91_readiness,
            "email_readiness": get_email_readiness(),
            "consent_overview": consents,
        }
    ), 200


@admin_bp.route("/api/admin/notifications/<int:outbox_id>/retry", methods=["POST"])
@admin_required
def api_admin_retry_notification(outbox_id: int):
    from services.notification_service import retry_outbox_entry

    row = db.session.get(NotificationOutbox, outbox_id)
    if not row:
        return jsonify({"error": "Notification outbox record not found."}), 404
    if row.status in ("delivered", "in_app_created", "sent", "skipped_opt_out"):
        return jsonify({"error": f"Notification #{row.id} in status '{row.status}' cannot be retried."}), 400
    if int(row.retry_count or 0) >= int(row.max_retries or 3):
        return jsonify({"error": f"Retry limit ({row.max_retries}) exhausted for notification #{row.id}."}), 409

    try:
        updated = retry_outbox_entry(outbox_id)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    record_audit_log(
        action="notification_retried",
        target_type="notification_outbox",
        target_id=updated.id,
        details=f"channel={updated.channel} event={updated.event_type} status={updated.status} retries={updated.retry_count}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": f"Notification status after retry: {updated.status}.", "notification": updated.to_dict(include_pii_summary=True)}), 200


@admin_bp.route("/api/admin/notification-templates", methods=["GET", "PUT"])
@admin_required
def api_admin_notification_templates():
    if request.method == "GET":
        rows = NotificationTemplate.query.order_by(NotificationTemplate.category.asc(), NotificationTemplate.event_type.asc()).all()
        return jsonify({"templates": [t.to_dict() for t in rows]}), 200

    data = request.get_json(silent=True) or {}
    event_type = (data.get("event_type") or "").strip()[:60]
    if not event_type:
        return jsonify({"error": "event_type is required."}), 400
    tpl = NotificationTemplate.query.filter_by(event_type=event_type).first()
    if not tpl:
        return jsonify({"error": f"Template '{event_type}' not found."}), 404

    if "title_template" in data and (data["title_template"] or "").strip():
        tpl.title_template = data["title_template"].strip()[:160]
    if "in_app_template" in data and (data["in_app_template"] or "").strip():
        tpl.in_app_template = data["in_app_template"].strip()[:300]
    if "email_subject_template" in data and (data["email_subject_template"] or "").strip():
        tpl.email_subject_template = data["email_subject_template"].strip()[:180]
    if "email_body_template" in data and (data["email_body_template"] or "").strip():
        tpl.email_body_template = data["email_body_template"].strip()
    if "sms_template" in data:
        tpl.sms_template = (data.get("sms_template") or "").strip()[:320] or None
    if "dlt_template_id_override" in data:
        tpl.dlt_template_id_override = (data.get("dlt_template_id_override") or "").strip()[:60] or None
    if "is_active" in data:
        tpl.is_active = bool(data["is_active"])
    tpl.version = int(tpl.version or 1) + 1
    db.session.commit()

    record_audit_log(
        action="notification_template_updated",
        target_type="notification_template",
        target_id=tpl.id,
        details=f"event={tpl.event_type} v{tpl.version} active={tpl.is_active}",
        actor_user=get_current_user(),
    )
    return jsonify({"message": f"Template '{tpl.event_type}' updated (v{tpl.version}).", "template": tpl.to_dict()}), 200


# ----------------- Phase 10I Advanced Business Intelligence & Exports -----------------
@admin_bp.route("/api/admin/analytics/overview", methods=["GET"])
@admin_required
def api_admin_analytics_overview():
    from services.analytics_service import AnalyticsValidationError, get_full_admin_analytics

    preset = request.args.get("preset")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    try:
        payload = get_full_admin_analytics(preset=preset, date_from=date_from, date_to=date_to)
    except AnalyticsValidationError as err:
        return jsonify({"error": err.message}), err.status_code
    return jsonify(payload), 200


@admin_bp.route("/api/admin/analytics/inventory", methods=["GET"])
@admin_required
def api_admin_analytics_inventory():
    from services.analytics_service import get_paginated_inventory_report

    stock_filter = request.args.get("filter") or "all"
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 20))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid pagination parameter."}), 400
    return jsonify(
        get_paginated_inventory_report(stock_filter=stock_filter, page=page, per_page=per_page)
    ), 200


@admin_bp.route("/api/admin/analytics/customers", methods=["GET"])
@admin_required
def api_admin_analytics_customers():
    from services.analytics_service import get_paginated_customer_summary

    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", 20))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid pagination parameter."}), 400
    return jsonify(get_paginated_customer_summary(page=page, per_page=per_page)), 200


@admin_bp.route("/api/admin/analytics/export", methods=["GET"])
@admin_required
def api_admin_analytics_export():
    from services.analytics_service import AnalyticsValidationError, generate_csv_export

    report_type = request.args.get("type") or "sales"
    preset = request.args.get("preset")
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    try:
        csv_text, fname = generate_csv_export(
            report_type=report_type, preset=preset, date_from=date_from, date_to=date_to
        )
    except AnalyticsValidationError as err:
        return jsonify({"error": err.message}), err.status_code

    record_audit_log(
        action="analytics_csv_exported",
        target_type="analytics_report",
        target_id=report_type,
        details=f"preset={preset or 'all'} from={date_from or '-'} to={date_to or '-'}",
        actor_user=get_current_user(),
    )
    return Response(
        csv_text,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ----------------- Phase 10K Admin-Only Operational Diagnostics -----------------
@admin_bp.route("/admin/settings")
@admin_required
def admin_settings_page():
    return render_template("admin/settings.html", active_tab="settings")


@admin_bp.route("/admin/messages")
@admin_required
def admin_messages_page():
    return render_template("admin/messages.html", active_tab="messages")


@admin_bp.route("/api/admin/messages", methods=["GET"])
@admin_required
def api_admin_messages_list():
    status_filter = (request.args.get("status") or "").strip()
    unread_only = (request.args.get("unread") or "").strip().lower() == "true"
    search = (request.args.get("search") or "").strip().lower()

    q = SupportConversation.query
    if status_filter and status_filter.lower() != "all":
        q = q.filter(SupportConversation.status == status_filter)
    if unread_only:
        q = q.filter(SupportConversation.unread_by_admin.is_(True))

    rows = q.order_by(SupportConversation.last_message_at.desc()).limit(250).all()
    if search:
        rows = [
            r
            for r in rows
            if search
            in " ".join(
                [
                    r.customer_name or "",
                    r.customer_email or "",
                    r.subject or "",
                    r.order_number or "",
                    r.last_message_preview or "",
                ]
            ).lower()
        ]

    all_rows = SupportConversation.query.all()
    return jsonify(
        {
            "conversations": [r.to_dict() for r in rows],
            "unread_count": sum(1 for r in all_rows if r.unread_by_admin),
            "summary": {
                "total": len(all_rows),
                "open": sum(1 for r in all_rows if r.status == "Open"),
                "replied": sum(1 for r in all_rows if r.status == "Replied"),
                "resolved": sum(1 for r in all_rows if r.status == "Resolved"),
            },
        }
    ), 200


@admin_bp.route("/api/admin/messages/<int:conv_id>", methods=["GET"])
@admin_required
def api_admin_message_detail(conv_id: int):
    conv = db.session.get(SupportConversation, conv_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    if conv.unread_by_admin:
        conv.unread_by_admin = False
        db.session.commit()
    return jsonify({"conversation": conv.to_dict(include_messages=True)}), 200


@admin_bp.route("/api/admin/messages/<int:conv_id>/reply", methods=["POST"])
@admin_required
def api_admin_message_reply(conv_id: int):
    from services.notification_service import notify_customer_of_owner_reply

    admin = get_current_user()
    conv = db.session.get(SupportConversation, conv_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404

    data = request.get_json(silent=True) or {}
    body = (data.get("message") or data.get("body") or "").strip()
    if len(body) < 2:
        return jsonify({"error": "Reply message cannot be empty."}), 400

    msg_row = SupportMessage(
        conversation_id=conv.id,
        sender_user_id=admin.id if admin else None,
        sender_role="admin",
        sender_name=admin.name if admin else "VELORA Owner",
        body=body,
    )
    conv.status = "Replied"
    conv.resolved_at = None
    conv.unread_by_admin = False
    conv.unread_by_customer = True
    conv.last_message_preview = body[:240]
    conv.last_message_at = datetime.now(timezone.utc)
    db.session.add(msg_row)
    db.session.commit()

    notify_customer_of_owner_reply(conv, msg_row, resolved=False)
    record_audit_log(
        action="support_reply",
        target_type="support_conversation",
        target_id=conv.id,
        details=f"customer={conv.customer_email}",
        actor_user=admin,
    )
    return jsonify(
        {
            "message": "Reply sent to customer.",
            "conversation": conv.to_dict(include_messages=True),
        }
    ), 201


@admin_bp.route("/api/admin/messages/<int:conv_id>/status", methods=["PUT"])
@admin_required
def api_admin_message_status(conv_id: int):
    from services.notification_service import notify_customer_of_owner_reply

    admin = get_current_user()
    conv = db.session.get(SupportConversation, conv_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404

    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    if new_status not in CONVERSATION_STATUSES:
        return jsonify({"error": f"Invalid status. Allowed: {', '.join(CONVERSATION_STATUSES)}"}), 400

    conv.status = new_status
    conv.unread_by_admin = False
    if new_status == "Resolved":
        conv.resolved_at = datetime.now(timezone.utc)
        conv.unread_by_customer = True
        notify_customer_of_owner_reply(conv, None, resolved=True)
    else:
        conv.resolved_at = None
        db.session.commit()

    record_audit_log(
        action="support_status_updated",
        target_type="support_conversation",
        target_id=conv.id,
        details=f"status={new_status}",
        actor_user=admin,
    )
    return jsonify(
        {
            "message": f"Conversation marked as {new_status}.",
            "conversation": conv.to_dict(include_messages=True),
        }
    ), 200


@admin_bp.route("/api/admin/diagnostics", methods=["GET"])
@admin_required
def api_admin_diagnostics():
    import time as _time
    from sqlalchemy import text
    from services.notification_service import get_email_readiness, get_worker_health
    from services.supply_chain_service import get_low_stock_alerts_and_suggestions
    from services.tax_service import get_gst_readiness_report

    t0 = _time.perf_counter()
    db.session.execute(text("SELECT 1"))
    db_ping_ms = round((_time.perf_counter() - t0) * 1000.0, 2)

    provider = (current_app.config.get("SMS_PROVIDER") or "development").lower()
    msg91_ready = {
        "provider": provider,
        "auth_key_configured": bool(current_app.config.get("MSG91_AUTH_KEY")),
        "pe_id_configured": bool(current_app.config.get("MSG91_DLT_PE_ID")),
        "webhook_secret_configured": bool(current_app.config.get("MSG91_WEBHOOK_SECRET")),
    }
    msg91_ready["production_ready"] = (
        provider == "msg91"
        and msg91_ready["auth_key_configured"]
        and msg91_ready["pe_id_configured"]
        and msg91_ready["webhook_secret_configured"]
    )

    inv_alerts = get_low_stock_alerts_and_suggestions(global_threshold=5)
    return jsonify(
        {
            "environment": "testing" if current_app.config.get("TESTING") else ("development" if current_app.debug else "production"),
            "debug_enabled": bool(current_app.debug),
            "demo_checkout_enabled": bool(current_app.config.get("ALLOW_DEMO_CHECKOUT", False)),
            "session_cookie_secure": bool(current_app.config.get("SESSION_COOKIE_SECURE", False)),
            "trust_proxy_count": int(current_app.config.get("TRUST_PROXY_COUNT", 0) or 0),
            "database": {
                "connected": True,
                "dialect": db.engine.dialect.name,
                "ping_ms": db_ping_ms,
            },
            "worker_health": get_worker_health(),
            "payment_gateway": get_razorpay_config(),
            "notification_providers": {
                "sms": msg91_ready,
                "email": get_email_readiness(),
            },
            "inventory_health": inv_alerts.get("summary", {}),
            "gst_readiness": get_gst_readiness_report(),
        }
    ), 200
