# VELORA — Phase 10B Schema Extensions & Design System Foundations

**Git Branch**: `phase-10b-schema-foundations`  
**Scope**: Non-destructive additive database foundations, header delivery PIN-code selector, and responsive grid/list product card CSS.

---

## 1. New Database Models (`models/operations.py`)

| Table | Model | Key Columns & Relationships |
|---|---|---|
| `suppliers` | `Supplier` | `name` (unique), `code` (unique), `contact_email`, `country`, `gstin`, `is_approved`, `is_active`; relates to `Product` & `PurchaseOrder` |
| `fulfillment_centers` | `FulfillmentCenter` | `code` (unique), `name`, `city`, `postal_code`, `supports_quick_commerce`, `is_active`; relates to `DeliveryZone`, `CenterInventory`, `DeliveryPartner` |
| `delivery_zones` | `DeliveryZone` | `pincode`, `city`, `zone_name`, `fulfillment_center_id` (FK), `delivery_fee`, `min_order_amount`, `estimated_days`, `is_quick_eligible`; unique `(pincode, fulfillment_center_id)` |
| `center_inventory` | `CenterInventory` | `fulfillment_center_id` (FK), `product_id` (FK), `stock_quantity`, `reserved_quantity`, `reorder_level`; unique `(fulfillment_center_id, product_id)` |
| `delivery_partners` | `DeliveryPartner` | `name`, `phone` (unique), `vehicle_type`, `fulfillment_center_id` (FK), `status`, `is_active` |
| `purchase_orders` | `PurchaseOrder` | `po_number` (unique), `supplier_id` (FK), `fulfillment_center_id` (FK), `product_id` (FK), `quantity`, `unit_cost`, `status` |
| `stock_movements` | `StockMovement` | `product_id` (FK), `fulfillment_center_id` (FK), `change_amount`, `balance_after`, `movement_type`, `reference_type`, `reference_id` |
| `banners` | `Banner` | `title`, `subtitle`, `image_url`, `target_url`, `placement`, `sort_order`, `is_active` |
| `newsletter_subscribers` | `NewsletterSubscriber` | `email` (unique), `is_active`, `source`, `subscribed_at` |
| `order_status_history` | `OrderStatusHistory` | `order_id` (FK), `from_status`, `to_status`, `note`, `changed_by_user_id` (FK), `created_at` |

---

## 2. Additive Columns & Indexes on Existing Tables
- **`products`** (`models/product.py`): `mrp`, `gtin_barcode`, `country_of_origin`, `verification_status` (default `'unverified'`), `supplier_id` (FK -> `suppliers.id` `ON DELETE SET NULL`, `fk_products_supplier_id`). Indexes: `ix_products_brand`, `ix_products_sku`, `ix_products_gtin_barcode`, `ix_products_supplier_id`.
- **`users`** (`models/user.py`): `session_version` (`INT NOT NULL DEFAULT 1`) checked in `get_current_user()` (`services/auth_service.py`).
- **`reviews`** (`models/extras.py`): `is_verified_purchase` (`TINYINT(1) NOT NULL DEFAULT 0`).

Existing `968` products retain NULL for unknown `mrp`/`gtin_barcode`/`country_of_origin`/`supplier_id` and `'unverified'` for `verification_status` without fabricated data.

---

## 3. Repeatable Migration & Rollback Procedure
- **Run migration** (safe to execute repeatedly; skips existing tables, columns, indexes, and FKs):
  ```powershell
  .\.venv\Scripts\flask.exe --app app init-db
  ```
- **Verify backup & pre-change snapshot**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\backup_db.py --verify backups\velora_db_backup_pre_phase10b_*.json
  ```
- **Rollback**: Checkout `master` or `backup/pre-phase8` and, if reverting database schema is ever required, restore from the pre-10B backup file after stopping web traffic. No Phase 10B migration drops or modifies existing columns.

---

## 4. Header Delivery PIN-Code Selector (`templates/base.html`, `routes/features.py`)
- Located directly alongside the global search bar on desktop and stacked cleanly above search on mobile (`<= 767px`).
- Clicking **Set Delivery PIN** opens an accessible dialog (`#headerPinPopover`) that sends `POST /api/location/pincode` with CSRF token validation (`X-CSRF-Token`).
- Server validates format (`4–10` alphanumeric/hyphen characters containing digits), persists `session["delivery_pincode"]`, and updates the header pill label (`Deliver to <PIN>`). Quick-commerce / zone promises are deferred cleanly to Phase 10D.

---

## 5. Tests Executed
Command: `.\.venv\Scripts\python.exe -m pytest -v` (see Phase 10B report for exact test counts including `test_30_phase10b_models_constraints_migrations_session_version_and_header_pin`).
