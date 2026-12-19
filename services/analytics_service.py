"""Phase 10I Advanced Admin Analytics, Business Intelligence & Formula-Safe CSV Export Engine."""
import csv
import io
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import case, func
from database import db
from models.extras import ReturnRequest
from models.operations import DeliveryAttempt, DeliveryPartner
from models.order import Order, OrderItem, PaymentTransaction, RefundTransaction
from models.product import Product
from models.user import User

IST_OFFSET = timedelta(hours=5, minutes=30)
IST_TZ = timezone(IST_OFFSET, name="IST")
ABANDONED_PAYMENT_STATUSES = ("Awaiting Payment", "Failed", "Cancelled", "Expired")
ALLOWED_PRESETS = (
    "today",
    "yesterday",
    "last_7_days",
    "last_30_days",
    "this_month",
    "previous_month",
    "this_year",
    "custom",
    "all",
)


class AnalyticsValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _q2(val) -> float:
    return float(Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _mask_email(email: str | None) -> str:
    raw = str(email or "").strip()
    if "@" not in raw:
        return ""
    local, dom = raw.split("@", 1)
    return f"{local[0] if local else '*'}***@{dom}"


def sanitize_csv_cell(val) -> str:
    """Prevent CSV formula injection (Excel/Sheets DDE/formula execution)."""
    if val is None:
        return ""
    text = str(val)
    stripped = text.lstrip(" ")
    if stripped and stripped[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    if text and text[0] in ("\t", "\r", "="):
        return "'" + text
    return text


def resolve_date_range(
    *, preset: str | None = None, date_from: str | None = None, date_to: str | None = None
) -> dict:
    """Resolve date filter preset or custom YYYY-MM-DD range in IST, converted to naive UTC SQL bounds."""
    clean_preset = (preset or "").strip().lower()
    if not clean_preset:
        clean_preset = "custom" if (date_from or date_to) else "all"
    if clean_preset not in ALLOWED_PRESETS:
        raise AnalyticsValidationError(
            f"Invalid date preset '{clean_preset}'. Allowed: {', '.join(ALLOWED_PRESETS)}.",
            400,
        )

    now_ist = datetime.now(timezone.utc).astimezone(IST_TZ)
    today_ist = now_ist.date()
    start_ist = None
    end_ist = None  # exclusive upper bound in IST

    if clean_preset == "today":
        start_ist = datetime.combine(today_ist, time.min, tzinfo=IST_TZ)
        end_ist = start_ist + timedelta(days=1)
    elif clean_preset == "yesterday":
        yest = today_ist - timedelta(days=1)
        start_ist = datetime.combine(yest, time.min, tzinfo=IST_TZ)
        end_ist = start_ist + timedelta(days=1)
    elif clean_preset == "last_7_days":
        start_ist = datetime.combine(today_ist - timedelta(days=6), time.min, tzinfo=IST_TZ)
        end_ist = datetime.combine(today_ist + timedelta(days=1), time.min, tzinfo=IST_TZ)
    elif clean_preset == "last_30_days":
        start_ist = datetime.combine(today_ist - timedelta(days=29), time.min, tzinfo=IST_TZ)
        end_ist = datetime.combine(today_ist + timedelta(days=1), time.min, tzinfo=IST_TZ)
    elif clean_preset == "this_month":
        first = today_ist.replace(day=1)
        start_ist = datetime.combine(first, time.min, tzinfo=IST_TZ)
        end_ist = datetime.combine(today_ist + timedelta(days=1), time.min, tzinfo=IST_TZ)
    elif clean_preset == "previous_month":
        first_this = today_ist.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        start_ist = datetime.combine(first_prev, time.min, tzinfo=IST_TZ)
        end_ist = datetime.combine(first_this, time.min, tzinfo=IST_TZ)
    elif clean_preset == "this_year":
        jan1 = today_ist.replace(month=1, day=1)
        start_ist = datetime.combine(jan1, time.min, tzinfo=IST_TZ)
        end_ist = datetime.combine(today_ist + timedelta(days=1), time.min, tzinfo=IST_TZ)
    elif clean_preset == "custom":
        if not (date_from or date_to):
            raise AnalyticsValidationError("Provide date_from and/or date_to for custom range.", 400)
        try:
            d1 = datetime.strptime(date_from, "%Y-%m-%d").date() if date_from else None
            d2 = datetime.strptime(date_to, "%Y-%m-%d").date() if date_to else None
        except ValueError:
            raise AnalyticsValidationError("Dates must use YYYY-MM-DD format.", 400)
        if d1 and d2 and d1 > d2:
            raise AnalyticsValidationError("Start date (date_from) cannot be after end date (date_to).", 400)
        if d1 and d2 and (d2 - d1).days > 1096:
            raise AnalyticsValidationError("Custom date range cannot exceed 3 years.", 400)
        if d1:
            start_ist = datetime.combine(d1, time.min, tzinfo=IST_TZ)
        if d2:
            end_ist = datetime.combine(d2 + timedelta(days=1), time.min, tzinfo=IST_TZ)

    start_utc = start_ist.astimezone(timezone.utc).replace(tzinfo=None) if start_ist else None
    end_utc = end_ist.astimezone(timezone.utc).replace(tzinfo=None) if end_ist else None

    prev_start_utc = None
    prev_end_utc = None
    if start_utc and end_utc:
        span = end_utc - start_utc
        prev_end_utc = start_utc
        prev_start_utc = start_utc - span

    return {
        "preset": clean_preset,
        "timezone": "Asia/Kolkata (IST, UTC+05:30)",
        "date_from": start_ist.date().isoformat() if start_ist else None,
        "date_to": (end_ist - timedelta(days=1)).date().isoformat() if end_ist else None,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "prev_start_utc": prev_start_utc,
        "prev_end_utc": prev_end_utc,
    }


def _apply_dt_bounds(q, col, start_utc, end_utc):
    if start_utc is not None:
        q = q.filter(col >= start_utc)
    if end_utc is not None:
        q = q.filter(col < end_utc)
    return q


def _active_order_filter(q):
    return q.filter(
        Order.status != "Cancelled",
        Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES),
    )


def _compute_order_metrics(start_utc, end_utc) -> dict:
    q_all = _apply_dt_bounds(db.session.query(func.count(Order.id)), Order.created_at, start_utc, end_utc)
    total_orders = int(q_all.scalar() or 0)

    q_canc = _apply_dt_bounds(
        db.session.query(func.count(Order.id)).filter(Order.status == "Cancelled"),
        Order.created_at,
        start_utc,
        end_utc,
    )
    cancelled_orders = int(q_canc.scalar() or 0)

    agg_q = _active_order_filter(
        db.session.query(
            func.count(Order.id),
            func.coalesce(func.sum(Order.subtotal_amount), 0),
            func.coalesce(func.sum(Order.discount_amount), 0),
            func.coalesce(func.sum(Order.loyalty_discount), 0),
            func.coalesce(func.sum(Order.gift_card_amount), 0),
            func.coalesce(func.sum(Order.total_tax_amount), 0),
            func.coalesce(func.sum(Order.cgst_amount), 0),
            func.coalesce(func.sum(Order.sgst_amount), 0),
            func.coalesce(func.sum(Order.igst_amount), 0),
            func.coalesce(func.sum(Order.shipping_cost), 0),
            func.coalesce(func.sum(Order.total_amount), 0),
        )
    )
    agg_q = _apply_dt_bounds(agg_q, Order.created_at, start_utc, end_utc)
    row = agg_q.first()

    active_orders = int(row[0] or 0)
    gross_sales = _q2(row[1])
    coupon_discount = _q2(row[2])
    loyalty_discount = _q2(row[3])
    gift_card_discount = _q2(row[4])
    discounts = _q2(coupon_discount + loyalty_discount + gift_card_discount)
    net_sales = _q2(max(0.0, gross_sales - discounts))
    tax_collected = _q2(row[5])
    cgst_total = _q2(row[6])
    sgst_total = _q2(row[7])
    igst_total = _q2(row[8])
    delivery_charges = _q2(row[9])
    order_payable_total = _q2(row[10])
    aov = _q2(net_sales / active_orders) if active_orders > 0 else 0.0

    # Captured payments via PaymentTransaction
    cap_q = db.session.query(func.coalesce(func.sum(PaymentTransaction.amount), 0)).filter(
        PaymentTransaction.status.in_(("captured", "demo_paid", "partially_refunded", "refunded"))
    )
    cap_q = _apply_dt_bounds(cap_q, PaymentTransaction.created_at, start_utc, end_utc)
    captured_payments = _q2(cap_q.scalar() or 0)

    # Processed refunds via RefundTransaction
    rf_q = db.session.query(
        func.count(RefundTransaction.id),
        func.coalesce(func.sum(RefundTransaction.amount), 0),
    ).filter(RefundTransaction.status == "processed")
    rf_q = _apply_dt_bounds(rf_q, RefundTransaction.created_at, start_utc, end_utc)
    rf_row = rf_q.first()
    refund_count = int(rf_row[0] or 0)
    refund_amounts = _q2(rf_row[1])

    net_collected_revenue = _q2(max(0.0, captured_payments - refund_amounts))

    return {
        "total_orders": total_orders,
        "active_orders": active_orders,
        "cancelled_orders": cancelled_orders,
        "gross_sales": gross_sales,
        "discounts": discounts,
        "coupon_discount": coupon_discount,
        "loyalty_discount": loyalty_discount,
        "gift_card_amount": gift_card_discount,
        "net_sales": net_sales,
        "tax_collected": tax_collected,
        "cgst_total": cgst_total,
        "sgst_total": sgst_total,
        "igst_total": igst_total,
        "delivery_charges": delivery_charges,
        "order_payable_total": order_payable_total,
        "captured_payments": captured_payments,
        "refund_count": refund_count,
        "refund_amounts": refund_amounts,
        "net_collected_revenue": net_collected_revenue,
        "average_order_value": aov,
    }


def _pct_delta(cur: float, prev: float) -> float | None:
    if prev <= 0:
        return None
    return _q2(((cur - prev) / prev) * 100.0)


def get_full_admin_analytics(
    *, preset: str | None = None, date_from: str | None = None, date_to: str | None = None
) -> dict:
    """Compute complete database-backed Phase 10I Business Intelligence payload."""
    rng = resolve_date_range(preset=preset, date_from=date_from, date_to=date_to)
    s_utc, e_utc = rng["start_utc"], rng["end_utc"]

    overview = _compute_order_metrics(s_utc, e_utc)

    # Period comparison
    comparison = {"has_baseline": False, "previous_period": None}
    if rng["prev_start_utc"] and rng["prev_end_utc"]:
        prev = _compute_order_metrics(rng["prev_start_utc"], rng["prev_end_utc"])
        comparison = {
            "has_baseline": prev["gross_sales"] > 0 or prev["active_orders"] > 0,
            "previous_gross_sales": prev["gross_sales"],
            "previous_net_sales": prev["net_sales"],
            "previous_active_orders": prev["active_orders"],
            "gross_sales_delta_pct": _pct_delta(overview["gross_sales"], prev["gross_sales"]),
            "net_sales_delta_pct": _pct_delta(overview["net_sales"], prev["net_sales"]),
            "orders_delta_pct": _pct_delta(float(overview["active_orders"]), float(prev["active_orders"])),
        }

    # Sales cadence windows (always IST-aligned today / 7d / this month / this year)
    cadence = {}
    for key in ("today", "last_7_days", "this_month", "this_year"):
        w = resolve_date_range(preset=key)
        wm = _compute_order_metrics(w["start_utc"], w["end_utc"])
        cadence[key] = {
            "orders": wm["active_orders"],
            "gross_sales": wm["gross_sales"],
            "net_sales": wm["net_sales"],
        }

    # Sales trend + Refund trend time-series (projected numeric columns only)
    trend_q = _active_order_filter(
        db.session.query(
            Order.created_at,
            Order.subtotal_amount,
            Order.discount_amount,
            Order.loyalty_discount,
            Order.gift_card_amount,
            Order.total_amount,
        )
    )
    trend_q = _apply_dt_bounds(trend_q, Order.created_at, s_utc, e_utc).order_by(Order.created_at.asc())
    daily_buckets: dict[str, dict] = {}
    for dt_val, sub, disc, loy, gc, tot in trend_q.all():
        if not dt_val:
            continue
        ist_dt = (dt_val.replace(tzinfo=timezone.utc) if dt_val.tzinfo is None else dt_val).astimezone(IST_TZ)
        day_key = ist_dt.date().isoformat()
        b = daily_buckets.setdefault(
            day_key,
            {"date": day_key, "label": ist_dt.strftime("%d %b"), "orders": 0, "gross_sales": 0.0, "net_sales": 0.0},
        )
        b["orders"] += 1
        g_val = float(sub or 0)
        d_val = float(disc or 0) + float(loy or 0) + float(gc or 0)
        b["gross_sales"] = _q2(b["gross_sales"] + g_val)
        b["net_sales"] = _q2(b["net_sales"] + max(0.0, g_val - d_val))
    sales_trend = list(daily_buckets.values())

    rf_trend_q = _apply_dt_bounds(
        db.session.query(RefundTransaction.created_at, RefundTransaction.amount).filter(
            RefundTransaction.status == "processed"
        ),
        RefundTransaction.created_at,
        s_utc,
        e_utc,
    ).order_by(RefundTransaction.created_at.asc())
    rf_buckets: dict[str, dict] = {}
    for dt_val, amt in rf_trend_q.all():
        if not dt_val:
            continue
        ist_dt = (dt_val.replace(tzinfo=timezone.utc) if dt_val.tzinfo is None else dt_val).astimezone(IST_TZ)
        day_key = ist_dt.date().isoformat()
        b = rf_buckets.setdefault(
            day_key, {"date": day_key, "label": ist_dt.strftime("%d %b"), "refund_count": 0, "refund_amount": 0.0}
        )
        b["refund_count"] += 1
        b["refund_amount"] = _q2(b["refund_amount"] + float(amt or 0))
    refund_trend = list(rf_buckets.values())

    # Order status distribution + Returns summary
    status_q = _apply_dt_bounds(
        db.session.query(Order.status, func.count(Order.id)), Order.created_at, s_utc, e_utc
    ).group_by(Order.status)
    status_map = {st: int(cnt or 0) for st, cnt in status_q.all()}
    ret_q = _apply_dt_bounds(
        db.session.query(ReturnRequest.status, func.count(ReturnRequest.id)),
        ReturnRequest.created_at,
        s_utc,
        e_utc,
    ).group_by(ReturnRequest.status)
    ret_map = {st: int(cnt or 0) for st, cnt in ret_q.all()}

    order_analytics = {
        "status_distribution": [{"status": st, "count": cnt} for st, cnt in status_map.items()],
        "pending": status_map.get("Pending", 0) + status_map.get("Confirmed", 0),
        "processing": status_map.get("Processing", 0),
        "shipped": status_map.get("Shipped", 0),
        "out_for_delivery": status_map.get("Out for Delivery", 0),
        "delivered": status_map.get("Delivered", 0),
        "cancelled": status_map.get("Cancelled", 0),
        "return_requests": sum(ret_map.values()),
        "completed_returns": ret_map.get("Refunded", 0),
        "open_returns": sum(cnt for st, cnt in ret_map.items() if st not in ("Refunded", "Rejected", "Cancelled")),
    }

    # Product, Category & Brand performance (Aggregate SQL)
    top_q = (
        db.session.query(
            OrderItem.product_id,
            OrderItem.product_name,
            func.coalesce(Product.category, "Uncategorized"),
            func.coalesce(Product.brand, "VELORA"),
            func.sum(OrderItem.quantity).label("units"),
            func.sum(OrderItem.quantity * OrderItem.price).label("rev"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Product, Product.id == OrderItem.product_id)
        .filter(Order.status != "Cancelled", Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES))
    )
    top_q = _apply_dt_bounds(top_q, Order.created_at, s_utc, e_utc)
    best_rows = (
        top_q.group_by(OrderItem.product_id, OrderItem.product_name, Product.category, Product.brand)
        .order_by(func.sum(OrderItem.quantity).desc(), func.sum(OrderItem.quantity * OrderItem.price).desc())
        .limit(10)
        .all()
    )
    best_selling = [
        {
            "product_id": r[0],
            "name": r[1],
            "category": r[2],
            "brand": r[3],
            "units_sold": int(r[4] or 0),
            "gross_revenue": _q2(r[5]),
        }
        for r in best_rows
    ]

    # Lowest-selling products (SQL left join without loading entire catalogue!)
    subq = (
        db.session.query(
            OrderItem.product_id.label("pid"),
            func.coalesce(func.sum(OrderItem.quantity), 0).label("units"),
            func.coalesce(func.sum(OrderItem.quantity * OrderItem.price), 0).label("rev"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .filter(Order.status != "Cancelled", Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES))
    )
    subq = _apply_dt_bounds(subq, Order.created_at, s_utc, e_utc).group_by(OrderItem.product_id).subquery()

    low_sell_rows = (
        db.session.query(
            Product.id,
            Product.name,
            Product.category,
            Product.stock,
            func.coalesce(subq.c.units, 0).label("units"),
            func.coalesce(subq.c.rev, 0).label("rev"),
        )
        .outerjoin(subq, Product.id == subq.c.pid)
        .order_by(func.coalesce(subq.c.units, 0).asc(), Product.id.asc())
        .limit(10)
        .all()
    )
    lowest_selling = [
        {
            "product_id": r[0],
            "name": r[1],
            "category": r[2],
            "stock": int(r[3] or 0),
            "units_sold": int(r[4] or 0),
            "gross_revenue": _q2(r[5]),
        }
        for r in low_sell_rows
    ]

    cat_rows = (
        db.session.query(
            func.coalesce(Product.category, "Uncategorized"),
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.quantity * OrderItem.price),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Product, Product.id == OrderItem.product_id)
        .filter(Order.status != "Cancelled", Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES))
    )
    cat_rows = (
        _apply_dt_bounds(cat_rows, Order.created_at, s_utc, e_utc)
        .group_by(Product.category)
        .order_by(func.sum(OrderItem.quantity * OrderItem.price).desc())
        .limit(15)
        .all()
    )
    category_sales = [
        {"category": r[0], "units_sold": int(r[1] or 0), "revenue": _q2(r[2])}
        for r in cat_rows
    ]

    brand_rows = (
        db.session.query(
            func.coalesce(Product.brand, "Unbranded"),
            func.sum(OrderItem.quantity),
            func.sum(OrderItem.quantity * OrderItem.price),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Product, Product.id == OrderItem.product_id)
        .filter(Order.status != "Cancelled", Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES))
    )
    brand_rows = (
        _apply_dt_bounds(brand_rows, Order.created_at, s_utc, e_utc)
        .group_by(Product.brand)
        .order_by(func.sum(OrderItem.quantity * OrderItem.price).desc())
        .limit(15)
        .all()
    )
    brand_sales = [
        {"brand": r[0], "units_sold": int(r[1] or 0), "revenue": _q2(r[2])}
        for r in brand_rows
    ]

    # Inventory SQL aggregate summary (single SQL query)
    inv_row = db.session.query(
        func.count(Product.id),
        func.coalesce(func.sum(case((Product.stock > 5, 1), else_=0)), 0),
        func.coalesce(func.sum(case((Product.stock.between(1, 5), 1), else_=0)), 0),
        func.coalesce(func.sum(case((Product.stock <= 0, 1), else_=0)), 0),
        func.coalesce(func.sum(Product.stock), 0),
        func.coalesce(func.sum(Product.reserved_stock), 0),
        func.coalesce(func.sum(Product.damaged_quarantine_stock), 0),
    ).first()
    inventory_summary = {
        "total_products": int(inv_row[0] or 0),
        "healthy_stock_count": int(inv_row[1] or 0),
        "low_stock_count": int(inv_row[2] or 0),
        "out_of_stock_count": int(inv_row[3] or 0),
        "total_sellable_units": int(inv_row[4] or 0),
        "total_reserved_units": int(inv_row[5] or 0),
        "total_quarantined_units": int(inv_row[6] or 0),
    }

    # Customer Analytics (privacy-safe)
    total_customers = int(db.session.query(func.count(User.id)).filter(User.role == "customer").scalar() or 0)
    new_cust_q = _apply_dt_bounds(
        db.session.query(func.count(User.id)).filter(User.role == "customer"), User.created_at, s_utc, e_utc
    )
    new_customers = int(new_cust_q.scalar() or 0)

    cust_ord_counts_sq = (
        _active_order_filter(
            db.session.query(Order.user_id.label("uid"), func.count(Order.id).label("cnt"))
        )
        .group_by(Order.user_id)
        .subquery()
    )
    repeat_customers = int(
        db.session.query(func.count(cust_ord_counts_sq.c.uid))
        .filter(cust_ord_counts_sq.c.cnt >= 2)
        .scalar()
        or 0
    )
    buying_customers = int(db.session.query(func.count(cust_ord_counts_sq.c.uid)).scalar() or 0)
    total_active_all_time = int(_active_order_filter(db.session.query(func.count(Order.id))).scalar() or 0)
    avg_order_freq = _q2(total_active_all_time / buying_customers) if buying_customers > 0 else 0.0

    growth_q = _apply_dt_bounds(
        db.session.query(User.created_at).filter(User.role == "customer"), User.created_at, s_utc, e_utc
    ).order_by(User.created_at.asc())
    g_buckets: dict[str, dict] = {}
    for (dt_val,) in growth_q.all():
        if not dt_val:
            continue
        ist_dt = (dt_val.replace(tzinfo=timezone.utc) if dt_val.tzinfo is None else dt_val).astimezone(IST_TZ)
        dk = ist_dt.date().isoformat()
        b = g_buckets.setdefault(dk, {"date": dk, "label": ist_dt.strftime("%d %b"), "new_customers": 0})
        b["new_customers"] += 1
    customer_growth = list(g_buckets.values())

    # Payment & Refund Analytics
    pay_status_rows = _apply_dt_bounds(
        db.session.query(
            PaymentTransaction.status,
            func.count(PaymentTransaction.id),
            func.coalesce(func.sum(PaymentTransaction.amount), 0),
        ),
        PaymentTransaction.created_at,
        s_utc,
        e_utc,
    ).group_by(PaymentTransaction.status).all()
    pay_st_dist = [
        {"status": r[0], "count": int(r[1] or 0), "amount": _q2(r[2])} for r in pay_status_rows
    ]

    pay_method_rows = _apply_dt_bounds(
        db.session.query(
            func.coalesce(PaymentTransaction.method, PaymentTransaction.gateway),
            func.count(PaymentTransaction.id),
            func.coalesce(func.sum(PaymentTransaction.amount), 0),
        ),
        PaymentTransaction.created_at,
        s_utc,
        e_utc,
    ).group_by(func.coalesce(PaymentTransaction.method, PaymentTransaction.gateway)).all()
    pay_method_dist = [
        {"method": str(r[0] or "unknown").upper(), "count": int(r[1] or 0), "amount": _q2(r[2])}
        for r in pay_method_rows
    ]

    rf_status_rows = _apply_dt_bounds(
        db.session.query(
            RefundTransaction.status,
            func.count(RefundTransaction.id),
            func.coalesce(func.sum(RefundTransaction.amount), 0),
        ),
        RefundTransaction.created_at,
        s_utc,
        e_utc,
    ).group_by(RefundTransaction.status).all()
    rf_dist = {r[0]: {"count": int(r[1] or 0), "amount": _q2(r[2])} for r in rf_status_rows}

    payment_refund_analytics = {
        "successful_payments": sum(
            x["count"] for x in pay_st_dist if x["status"] in ("captured", "demo_paid", "partially_refunded", "refunded")
        ),
        "failed_payments": sum(x["count"] for x in pay_st_dist if x["status"] in ("failed", "cancelled")),
        "pending_payments": sum(x["count"] for x in pay_st_dist if x["status"] in ("created", "pending")),
        "payment_status_distribution": pay_st_dist,
        "payment_methods": pay_method_dist,
        "refund_processed_count": rf_dist.get("processed", {}).get("count", 0),
        "refund_processed_amount": rf_dist.get("processed", {}).get("amount", 0.0),
        "refund_pending_count": rf_dist.get("pending", {}).get("count", 0),
        "refund_pending_amount": rf_dist.get("pending", {}).get("amount", 0.0),
        "refund_failed_count": rf_dist.get("failed", {}).get("count", 0),
        "refund_failed_amount": rf_dist.get("failed", {}).get("amount", 0.0),
    }

    # Delivery Analytics (Honest timestamps only — never invented!)
    deliv_orders_q = _apply_dt_bounds(
        db.session.query(Order.status, Order.assigned_at, Order.created_at, Order.delivered_at).filter(
            Order.status.in_(("Shipped", "Out for Delivery", "Delivered"))
        ),
        Order.created_at,
        s_utc,
        e_utc,
    )
    shipped_or_deliv_rows = deliv_orders_q.all()
    deliv_done = sum(1 for r in shipped_or_deliv_rows if r[0] == "Delivered")
    total_shipped_plus = len(shipped_or_deliv_rows)
    completion_rate = _q2((deliv_done / total_shipped_plus) * 100.0) if total_shipped_plus > 0 else None

    durations_hrs = []
    for st, ass_at, cr_at, del_at in shipped_or_deliv_rows:
        if del_at is None:
            continue
        ref_start = ass_at or cr_at
        if ref_start is None:
            continue
        diff_sec = (del_at - ref_start).total_seconds()
        if diff_sec >= 0:
            durations_hrs.append(diff_sec / 3600.0)
    avg_delivery_hours = _q2(sum(durations_hrs) / len(durations_hrs)) if durations_hrs else None

    failed_attempts_q = _apply_dt_bounds(
        db.session.query(func.count(DeliveryAttempt.id)).filter(
            DeliveryAttempt.outcome.in_(("Failed", "Attempted"))
        ),
        DeliveryAttempt.attempted_at,
        s_utc,
        e_utc,
    )
    failed_attempts = int(failed_attempts_q.scalar() or 0)

    partner_rows = (
        db.session.query(
            DeliveryPartner.id,
            DeliveryPartner.name,
            func.count(Order.id),
            func.coalesce(func.sum(case((Order.status == "Delivered", 1), else_=0)), 0),
        )
        .join(Order, Order.delivery_partner_id == DeliveryPartner.id)
    )
    partner_rows = _apply_dt_bounds(partner_rows, Order.created_at, s_utc, e_utc).group_by(
        DeliveryPartner.id, DeliveryPartner.name
    ).all()
    partner_perf = [
        {
            "partner_id": r[0],
            "name": r[1],
            "assigned_orders": int(r[2] or 0),
            "delivered_orders": int(r[3] or 0),
        }
        for r in partner_rows
    ]

    delivery_analytics = {
        "delivered_orders": deliv_done,
        "tracked_dispatches": total_shipped_plus,
        "completion_rate_pct": completion_rate,
        "failed_attempts": failed_attempts,
        "timestamped_deliveries": len(durations_hrs),
        "avg_delivery_hours": avg_delivery_hours,
        "partner_performance": partner_perf,
    }

    return {
        "date_filter": {
            "preset": rng["preset"],
            "timezone": rng["timezone"],
            "date_from": rng["date_from"],
            "date_to": rng["date_to"],
        },
        "definitions": {
            "gross_sales": "Sum of merchandise subtotals on non-cancelled, non-abandoned orders.",
            "net_sales": "Gross sales minus coupon discounts, loyalty discounts, and gift card redemptions.",
            "net_collected_revenue": "Captured/verified payments minus processed refunds (never mixes uncaptured or cancelled amounts).",
        },
        "overview": overview,
        "comparison": comparison,
        "sales_cadence": cadence,
        "sales_trend": sales_trend,
        "refund_trend": refund_trend,
        "order_analytics": order_analytics,
        "product_analytics": {
            "best_selling": best_selling,
            "lowest_selling": lowest_selling,
            "category_sales": category_sales,
            "brand_sales": brand_sales,
            "inventory": inventory_summary,
        },
        "customer_analytics": {
            "total_registered": total_customers,
            "new_customers": new_customers,
            "repeat_customers": repeat_customers,
            "buying_customers": buying_customers,
            "avg_order_frequency": avg_order_freq,
            "growth_trend": customer_growth,
        },
        "payment_refund_analytics": payment_refund_analytics,
        "delivery_analytics": delivery_analytics,
    }


def get_paginated_inventory_report(*, stock_filter: str = "all", page: int = 1, per_page: int = 20) -> dict:
    """Paginated SQL inventory table avoiding full-catalogue in-memory loads."""
    page = max(1, int(page or 1))
    per_page = max(1, min(100, int(per_page or 20)))
    q = Product.query
    sf = (stock_filter or "all").strip().lower()
    if sf == "low":
        q = q.filter(Product.stock > 0, Product.stock <= 5)
    elif sf == "out":
        q = q.filter(Product.stock <= 0)
    total = q.count()
    items = (
        q.order_by(Product.stock.asc(), Product.id.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return {
        "items": [
            {
                "id": p.id,
                "name": p.name,
                "category": p.category,
                "brand": p.brand or "",
                "price": float(p.price or 0),
                "stock": int(p.stock or 0),
                "reserved_stock": int(p.reserved_stock or 0),
                "available_stock": p.available_stock,
                "damaged_quarantine_stock": int(p.damaged_quarantine_stock or 0),
            }
            for p in items
        ],
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": max(1, (total + per_page - 1) // per_page),
    }


def get_paginated_customer_summary(*, page: int = 1, per_page: int = 20) -> dict:
    """Paginated privacy-safe customer value summary using SQL GROUP BY."""
    page = max(1, int(page or 1))
    per_page = max(1, min(100, int(per_page or 20)))
    ord_sq = (
        _active_order_filter(
            db.session.query(
                Order.user_id.label("uid"),
                func.count(Order.id).label("order_count"),
                func.coalesce(func.sum(Order.total_amount), 0).label("total_spend"),
            )
        )
        .group_by(Order.user_id)
        .subquery()
    )
    q = (
        db.session.query(
            User.id,
            User.name,
            User.email,
            func.coalesce(ord_sq.c.order_count, 0).label("order_count"),
            func.coalesce(ord_sq.c.total_spend, 0).label("total_spend"),
        )
        .outerjoin(ord_sq, User.id == ord_sq.c.uid)
        .filter(User.role == "customer")
    )
    total = q.count()
    rows = (
        q.order_by(func.coalesce(ord_sq.c.total_spend, 0).desc(), User.id.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    return {
        "customers": [
            {
                "user_id": r[0],
                "name": r[1],
                "email_masked": _mask_email(r[2]),
                "order_count": int(r[3] or 0),
                "total_spend": _q2(r[4]),
            }
            for r in rows
        ],
        "page": page,
        "per_page": per_page,
        "total": total,
        "total_pages": max(1, (total + per_page - 1) // per_page),
    }


def generate_csv_export(
    *, report_type: str, preset: str | None = None, date_from: str | None = None, date_to: str | None = None
) -> tuple[str, str]:
    """Generate formula-safe, PII-minimized CSV bytes string + filename."""
    rtype = (report_type or "").strip().lower()
    if rtype not in ("sales", "orders", "products", "inventory", "refunds", "customers"):
        raise AnalyticsValidationError(
            "Invalid report type. Allowed: sales, orders, products, inventory, refunds, customers.",
            400,
        )

    rng = resolve_date_range(preset=preset, date_from=date_from, date_to=date_to)
    s_utc, e_utc = rng["start_utc"], rng["end_utc"]

    buf = io.StringIO()
    writer = csv.writer(buf)

    def write_row(cells):
        writer.writerow([sanitize_csv_cell(c) for c in cells])

    if rtype == "sales":
        data = get_full_admin_analytics(preset=preset, date_from=date_from, date_to=date_to)
        write_row(["Date (IST)", "Active Orders", "Gross Sales (INR)", "Net Sales (INR)"])
        for d in data["sales_trend"]:
            write_row([d["date"], d["orders"], f"{d['gross_sales']:.2f}", f"{d['net_sales']:.2f}"])

    elif rtype == "orders":
        write_row([
            "Order Number", "Customer Name", "Email (Masked)", "Status", "Payment Status",
            "Payment Method", "Subtotal (INR)", "Discounts (INR)", "Tax (INR)", "Shipping (INR)",
            "Total (INR)", "Refunded (INR)", "Created (IST)",
        ])
        q = _apply_dt_bounds(Order.query, Order.created_at, s_utc, e_utc).order_by(Order.created_at.desc()).limit(5000)
        for o in q.all():
            disc = float(o.discount_amount or 0) + float(o.loyalty_discount or 0) + float(o.gift_card_amount or 0)
            ist_ts = ""
            if o.created_at:
                dt_aware = o.created_at.replace(tzinfo=timezone.utc) if o.created_at.tzinfo is None else o.created_at
                ist_ts = dt_aware.astimezone(IST_TZ).strftime("%Y-%m-%d %H:%M IST")
            write_row([
                o.order_number, o.customer_name, _mask_email(o.customer_email), o.status, o.payment_status,
                o.payment_method, f"{float(o.subtotal_amount or 0):.2f}", f"{disc:.2f}",
                f"{float(o.total_tax_amount or 0):.2f}", f"{float(o.shipping_cost or 0):.2f}",
                f"{float(o.total_amount or 0):.2f}", f"{float(o.total_refunded_amount or 0):.2f}", ist_ts,
            ])

    elif rtype == "products":
        write_row(["Product ID", "Product Name", "Category", "Brand", "Units Sold", "Gross Revenue (INR)"])
        pq = (
            db.session.query(
                OrderItem.product_id,
                OrderItem.product_name,
                func.coalesce(Product.category, "Uncategorized"),
                func.coalesce(Product.brand, ""),
                func.sum(OrderItem.quantity),
                func.sum(OrderItem.quantity * OrderItem.price),
            )
            .join(Order, Order.id == OrderItem.order_id)
            .outerjoin(Product, Product.id == OrderItem.product_id)
            .filter(Order.status != "Cancelled", Order.payment_status.notin_(ABANDONED_PAYMENT_STATUSES))
        )
        pq = _apply_dt_bounds(pq, Order.created_at, s_utc, e_utc).group_by(
            OrderItem.product_id, OrderItem.product_name, Product.category, Product.brand
        ).order_by(func.sum(OrderItem.quantity).desc()).limit(5000)
        for r in pq.all():
            write_row([r[0] or "", r[1], r[2], r[3], int(r[4] or 0), f"{_q2(r[5]):.2f}"])

    elif rtype == "inventory":
        write_row(["Product ID", "Name", "Category", "Brand", "Price (INR)", "Sellable Stock", "Reserved", "Available", "Quarantined"])
        for p in Product.query.order_by(Product.stock.asc(), Product.id.asc()).limit(5000).all():
            write_row([
                p.id, p.name, p.category, p.brand or "", f"{float(p.price or 0):.2f}",
                int(p.stock or 0), int(p.reserved_stock or 0), p.available_stock, int(p.damaged_quarantine_stock or 0),
            ])

    elif rtype == "refunds":
        write_row(["Refund ID", "Order Number", "Mode", "Type", "Status", "Amount (INR)", "Reference", "Created (IST)"])
        rq = _apply_dt_bounds(RefundTransaction.query, RefundTransaction.created_at, s_utc, e_utc).order_by(RefundTransaction.created_at.desc()).limit(5000)
        for rf in rq.all():
            ist_ts = ""
            if rf.created_at:
                dt_aware = rf.created_at.replace(tzinfo=timezone.utc) if rf.created_at.tzinfo is None else rf.created_at
                ist_ts = dt_aware.astimezone(IST_TZ).strftime("%Y-%m-%d %H:%M IST")
            write_row([
                rf.id,
                rf.order.order_number if rf.order else "",
                rf.refund_mode,
                rf.refund_type,
                rf.status,
                f"{float(rf.amount or 0):.2f}",
                rf.provider_refund_id or rf.manual_reference or "",
                ist_ts,
            ])

    elif rtype == "customers":
        write_row(["Customer ID", "Name", "Email (Masked)", "Active Orders", "Total Spend (INR)"])
        page = 1
        while True:
            chunk = get_paginated_customer_summary(page=page, per_page=500)
            for c in chunk["customers"]:
                write_row([c["user_id"], c["name"], c["email_masked"], c["order_count"], f"{c['total_spend']:.2f}"])
            if page >= chunk["total_pages"] or page >= 10:
                break
            page += 1

    ts_label = datetime.now(IST_TZ).strftime("%Y%m%d_%H%M")
    return buf.getvalue(), f"velora_{rtype}_report_{ts_label}.csv"
