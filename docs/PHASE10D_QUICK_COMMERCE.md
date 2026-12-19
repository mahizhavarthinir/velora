# VELORA — Phase 10D: Grocery, Quick Commerce, Delivery Zones, Fulfilment Centres & Order Tracking

**Branch:** `phase-10d-quick-commerce`  
**Base Commit (Phase 10C):** `e7b14faccd4369a80fc0eb120c162eab318da44e` (`phase-10c-discovery-search-showcase`)  
**Pre-Phase 10D Backup:** `backups/velora_db_backup_20261219_152032.json`

---

## 1. Architecture Overview

Phase 10D extends VELORA's existing Flask + MySQL 8.4.9 + Waitress platform with operational quick-commerce and last-mile delivery infrastructure while preserving all existing global catalogue records, customer orders, Razorpay Test Mode flows, and MSG91 integration:

- **Services Layer:**
  - `services/quick_commerce_service.py`: Indian 6-digit PIN validation (`^[1-9]\d{5}$`), strict operational zone/centre resolution, cart/checkout serviceability evaluation, atomic thread + DB `FOR UPDATE` centre inventory reservation/allocation/transfer/release/delivery finalization, `OrderStatusHistory` persistence, and RBAC view checks.
  - `services/auth_service.py`: `delivery_partner_required` guard ensuring only active `role='delivery_partner'` accounts linked to an active `DeliveryPartner` row access delivery partner routes.
  - `services/order_service.py` & `services/razorpay_service.py`: Integrated `delivery_mode` (`"standard"` vs `"quick"`) validation, minimum order enforcement, zone-based delivery fees, centre stock locking during Razorpay/Demo checkout, rollback/release on cancel or failure, and status audit history recording.
- **Routes Layer:**
  - `routes/operations.py`: Quick-commerce serviceability check, Admin CRUD & operations APIs (Zones, Centres, Centre Inventory, Stock Transfers, Stock Movements, Delivery Partners, Order Assignment), and Delivery Partner portal APIs.
  - `routes/orders.py`: Authenticated HTTP fallback `GET /api/orders/<id>/tracking` and Server-Sent Events live stream `GET /api/orders/<id>/stream`.
  - `routes/features.py`: Updated `GET/POST /api/location/pincode` and `GET /api/delivery/check` to check real `DeliveryZone` and active `FulfillmentCenter` records rather than simulating serviceability.

---

## 2. Database Schema Changes (Non-Destructive Additive Migrations)

All changes were applied cleanly via `_apply_incremental_migrations()` and `db.create_all()` (`flask --app app init-db`):

- **New Table `delivery_attempts` (`DeliveryAttempt`):** Tracks per-order delivery attempts (`attempt_number`, `outcome`, `failure_reason`, `proof_note`, `proof_code`, `attempted_at`, `delivery_partner_id`).
- **`orders`:** Added `fulfillment_center_id`, `delivery_zone_id`, `delivery_partner_id`, `is_quick_commerce`, `delivery_status`, `assigned_at`, `delivered_at`, `delivery_proof_note`, `inventory_finalized`.
- **`fulfillment_centers`:** Added `address`, `contact_phone`, `contact_email`, `operating_hours`.
- **`delivery_zones`:** Added `serviceability_notes`, `cut_off_hour`, `updated_at`.
- **`center_inventory`:** Added `allocated_quantity` (`available_quantity = stock_quantity - reserved_quantity - allocated_quantity` with non-negative checks).
- **`delivery_partners`:** Added `user_id` (unique FK to `users`), `vehicle_number`, `updated_at`.
- **`users` (`ck_users_role`):** Extended allowed roles to `('customer', 'admin', 'delivery_partner')`.

---

## 3. Delivery & Inventory Rules

1. **Strict Zone Serviceability:** A valid 6-digit Indian PIN code is never automatically serviceable unless it matches an **active** `DeliveryZone` linked to an **active** `FulfillmentCenter` (and quick-commerce flags when `require_quick` is set).
2. **No Fabricated Promises:** Quick-commerce ETAs and delivery fees come strictly from the matched `DeliveryZone` configuration (`estimated_minutes`, `estimated_days`, `delivery_fee`, `free_delivery_threshold`, `min_order_amount`).
3. **Overselling & Negative Stock Prevention:** Inventory adjustments reject reductions below `reserved_quantity + allocated_quantity`. Quick-commerce checkouts acquire an application lock + MySQL row locks (`SELECT ... FOR UPDATE`) before reserving/allocating stock and recording `StockMovement` logs.
4. **Partner Centre & PII Protection:** Orders can only be assigned to active delivery partners matching the order's `fulfillment_center_id` (if assigned). Customers only view their own orders, partners only view assigned deliveries, and customer phone/address details returned to partners are masked once an order reaches `Delivered` or `Cancelled`.

---

## 4. API Reference

### Customer & Tracking APIs
- `GET/POST /api/quick-commerce/serviceability`: Checks zone, active centre, per-item `CenterInventory`, fee, min order, and ETA for the current cart or specific `product_id`.
- `GET /api/delivery/check?pincode=...`: Strict zone/centre serviceability lookup.
- `GET /api/orders/<order_id>/tracking`: Authenticated HTTP fallback returning `status_history`, `delivery_attempts`, centre, partner summary, and `last_event_id`.
- `GET /api/orders/<order_id>/stream`: SSE endpoint (`text/event-stream`) supporting `Last-Event-ID` / `last_event_id`, `retry: 3000`, `tracking_snapshot` & `status_update` events, `: heartbeat` keep-alives, and `?once=1` mode.

### Admin Operations UI & APIs (`@admin_required` + CSRF + AuditLog)
- Pages: `/admin/delivery-zones`, `/admin/fulfillment`, `/admin/delivery-partners`
- Delivery Zones: `GET/POST /api/admin/delivery-zones`, `PUT/DELETE /api/admin/delivery-zones/<id>`
- Fulfilment Centres: `GET/POST /api/admin/fulfillment-centers`, `PUT /api/admin/fulfillment-centers/<id>`
- Centre Inventory & Movements: `GET /api/admin/center-inventory`, `POST /api/admin/center-inventory/adjust`, `POST /api/admin/center-inventory/transfer`, `GET /api/admin/stock-movements`
- Delivery Partners & Assignment: `GET/POST /api/admin/delivery-partners`, `PUT /api/admin/delivery-partners/<id>`, `POST /api/admin/orders/<id>/assign-partner`

### Delivery Partner Portal UI & APIs (`@delivery_partner_required`)
- Page: `/delivery-partner`
- APIs: `GET /api/delivery-partner/orders`, `GET /api/delivery-partner/orders/<id>`, `PUT /api/delivery-partner/orders/<id>/status` (`Picked Up`, `Out for Delivery`, `Attempted`, `Failed` with required reason, `Delivered` finalizing `CenterInventory` physical stock).

---

## 5. Verification Results

- **Pytest (`.\.venv\Scripts\python.exe -m pytest -v`):** **22 passed, 0 failed, 0 skipped** (`test_01` through `test_33`, including concurrent quick-commerce overselling protection, centre transfers, partner isolation, and SSE `Last-Event-ID` replay).
- **Database Integrity (`velora_db` vs pre-10D backup):** Verified exact preservation of `25` categories, `968` products, `2` orders, and `6` users, with zero fabricated zones, centres, inventory, or partners inserted into live MySQL.
