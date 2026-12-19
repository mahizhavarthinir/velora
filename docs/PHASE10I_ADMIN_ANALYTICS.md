# VELORA — Phase 10I: Advanced Admin Analytics & Business Intelligence

## 1. Analytics Architecture & Performance
Phase 10I upgrades the `/admin` overview on branch `phase-10i-admin-analytics` with a SQL-aggregate Business Intelligence engine in [analytics_service.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/services/analytics_service.py) and interactive dashboard UI in [dashboard.html](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/templates/admin/dashboard.html) and [admin_analytics.js](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/static/js/admin_analytics.js).

- **Aggregate SQL & Memory Efficiency**: Core financial, product, customer, inventory, payment, refund, and delivery KPIs are computed via SQL `SUM`, `COUNT`, `CASE`, `GROUP BY`, and outer-joined subqueries without loading full product/order tables into Python memory.
- **Justified Schema Indexes** ([database.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/database.py)): Added non-destructive `created_at` / `status` indexes on `orders`, `payment_transactions`, `refund_transactions`, `return_requests`, and `users` so all date-range analytics and reports filter over indexed columns.
- **Paginated Ledgers**: Detailed inventory (`/api/admin/analytics/inventory`) and privacy-safe customer value tables (`/api/admin/analytics/customers`) use SQL `LIMIT` / `OFFSET` pagination.

---

## 2. Revenue Calculation Rules & Definitions
- **Commercial Active Orders Filter**: Excludes `Order.status == 'Cancelled'` and abandoned payment states (`Awaiting Payment`, `Failed`, `Cancelled`, `Expired`) so uncaptured or failed checkout attempts never inflate sales.
- **Gross Sales (`gross_sales`)**: `SUM(Order.subtotal_amount)` across active orders.
- **Discounts (`discounts`)**: `SUM(Order.discount_amount + Order.loyalty_discount + Order.gift_card_amount)` across active orders (itemized into coupon, loyalty, and gift card totals).
- **Net Sales (`net_sales`)**: `MAX(0, gross_sales - discounts)`.
- **Tax Collected (`tax_collected`)**: `SUM(Order.total_tax_amount)` with CGST / SGST / IGST breakdown across active orders.
- **Delivery Charges (`delivery_charges`)**: `SUM(Order.shipping_cost)` across active orders.
- **Captured Payments (`captured_payments`)**: `SUM(PaymentTransaction.amount)` where `status IN ('captured', 'demo_paid', 'partially_refunded', 'refunded')`.
- **Refund Amounts (`refund_amounts`)**: `SUM(RefundTransaction.amount)` where `status == 'processed'`.
- **Net Collected Revenue (`net_collected_revenue`)**: `MAX(0, captured_payments - refund_amounts)` — strictly separated from gross order subtotals and uncaptured/cancelled orders.
- **Delivery Metrics Truthfulness**: `avg_delivery_hours` is calculated strictly from orders having both genuine `delivered_at` and `assigned_at` / `created_at` timestamps; otherwise `null` ("Insufficient timestamps").

---

## 3. Timezone & Date Filtering
- Business day boundaries and trend buckets use **IST (`Asia/Kolkata`, UTC+05:30)** converted to UTC SQL bounds `[start_utc, end_utc)`.
- Supported presets: `today`, `yesterday`, `last_7_days`, `last_30_days`, `this_month`, `previous_month`, `this_year`, `custom` (`YYYY-MM-DD` validated `date_from <= date_to`, max span `1096` days), and `all`. Invalid presets or malformed/inverted ranges return `400`.

---

## 4. API Endpoints & CSV Export Formats
All endpoints are in [admin.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/routes/admin.py) protected by `@admin_required` (`401` unauthenticated, `403` for `customer` and `delivery_partner`):
- `GET /api/admin/stats` — Existing overview stats preserved cleanly.
- `GET /api/admin/analytics/overview` — Complete financial, sales cadence, period delta comparison, chart series, product/category/brand, customer, payment/refund, and delivery metrics.
- `GET /api/admin/analytics/inventory` — Paginated stock breakdown (`filter=all|low|out`, `page`, `per_page`).
- `GET /api/admin/analytics/customers` — Paginated customer purchase value summary (`user_id`, `name`, masked email, `order_count`, `total_spend`).
- `GET /api/admin/analytics/export` — Formula-safe CSV downloads (`type=sales|orders|products|inventory|refunds|customers`) with audit logging (`AuditLog` `action='analytics_csv_exported'`).

---

## 5. Security Controls
- Strictly restricted to `role == 'admin'` (`@admin_required`).
- **CSV Formula Injection Prevention**: `sanitize_csv_cell()` prefixes leading `' '` single quote (`'`) on any cell value starting (or after spaces) with `=`, `+`, `-`, `@`, `\t`, or `\r`.
- **Customer Data Minimization**: Exports and customer summaries mask emails (`a***@domain`) and omit passwords, OTP hashes, payment tokens, phone numbers, and street addresses.

---

## 6. Verified Test & Live Check Results
- **Full Pytest Suite** (`.\.venv\Scripts\python.exe -m pytest -v`): **`32 passed in 91.17s`**, `0` failed, `0` skipped.
  - Covers `test_01`–`test_41` (Phases 9–10H regression) plus `test_42_phase10i_analytics_rbac_empty_state_financials_and_dates` and `test_43_phase10i_products_inventory_delivery_csv_exports_and_pagination`.
- **Live Waitress HTTP Smoke Checks** (`http://127.0.0.1:5000`): `/api/health -> 200`, `/admin -> 200`, `/static/js/admin_analytics.js -> 200`, unauthenticated `/api/admin/analytics/overview -> 401`, `/api/admin/analytics/inventory -> 401`, `/api/admin/analytics/customers -> 401`, `/api/admin/analytics/export?type=sales -> 401`.
- **MySQL 8.4.9 `velora_db` Verification**: `ix_orders_created_at` verified present; intact counts (`25` categories, `968` products, `2` orders, `6` users); live overview computes honestly (`total_orders=2`, `active_orders=1`, `cancelled_orders=1`, `gross_sales=297.0`, `net_collected_revenue=0.0`).

---

## 7. Known Limitations
1. Lightweight in-dashboard SVG charts visualize daily buckets cleanly for up to medium query spans; custom date ranges are capped at `1096` days and CSV downloads at `5000` rows per request for predictable Waitress memory usage.
2. Separate multi-currency reporting is out of scope; financial analytics report consistently in base currency **INR (`₹`)**.
3. Live Chrome DevTools screenshot verification remained blocked by tool permission policy; live verification covers Waitress HTTP endpoints and full pytest coverage.
