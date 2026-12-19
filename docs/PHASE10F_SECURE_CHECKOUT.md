# VELORA — Phase 10F: Secure Checkout, GST Engine, Concurrency Locking & Payment Integrity

**Branch:** `phase-10f-secure-checkout`  
**Base Commit (Phase 10E):** `4df14de4e43a295014766a6236c1963baf29043a` (`phase-10e-beauty-commerce`)  
**Pre-Phase 10F Backup:** `backups/velora_db_backup_20261219_155853.json`

---

## 1. Secure Checkout Workflow & Idempotency

1. Server reads cart items (`CartItem`) directly from MySQL (`POST /api/checkout/quote`, `POST /api/orders`, `POST /api/payments/razorpay/create-order`). Client prices or discount amounts are ignored.
2. Enforces 6-digit Indian PIN validation and Phase 10D zone/centre checks when `delivery_mode == "quick"`.
3. Checks product + variant availability (`Product.available_stock`, `ProductVariant.stock`, `CenterInventory.available_quantity`).
4. Applies coupons, Decimal GST calculations, configured shipping charges, loyalty point blocks, and gift cards strictly server-side.
5. `idempotency_key` (`orders.idempotency_key` unique index and `payment_transactions.idempotency_key`) prevents duplicate order or payment creation on retries.

---

## 2. GST Engine (`services/tax_service.py`)

- Uses pure `decimal.Decimal` (`ROUND_HALF_UP`) arithmetic across all tax calculations.
- Supports per-product Admin configuration (`hsn_code`, `gst_rate`, `tax_inclusive`) via `PUT /api/admin/products/<id>/tax` and store tax defaults via `GET/PUT /api/admin/tax-settings` (`StoreTaxSetting`: `seller_state`, `seller_gstin`, `default_gst_rate`, `prices_tax_inclusive`, `reservation_ttl_minutes`).
- **Inclusive GST:** `taxable_value = net * 100 / (100 + rate)`; `tax = net - taxable_value`.
- **Exclusive GST:** `taxable_value = net`; `tax = taxable_value * rate / 100` (added to final payable total).
- **Intra-state vs. Inter-state:** Compares `seller_state` vs. customer `shipping_state` (with PIN prefix fallback when omitted):
  - Same state: splits tax into equal `cgst_amount` + `sgst_amount`.
  - Different state / unknown customer state: assigns full tax to `igst_amount`.
- **Honesty rule:** Existing unconfigured products remain `gst_rate = NULL` (`0.00%` unverified rate without fabricated classification guesses).

---

## 3. Concurrent Inventory Locking & Reservation Lifecycle

- Added `Product.reserved_stock`, `Order.inventory_reservation_status`, `Order.reservation_expires_at`, and `InventoryReservation` (`inventory_reservations` table).
- Checkouts acquire both `_INVENTORY_LOCK` and sorted SQL `SELECT ... FOR UPDATE` row locks (`with_for_update()` on MySQL) before reserving or allocating global, variant, or centre stock.
- Pending Razorpay checkouts reserve inventory with a configurable TTL (`reservation_ttl_minutes`, default 15 min) and release expired reservations automatically on subsequent checkouts or manually via `POST /api/admin/inventory/release-expired`.
- Idempotent guards (`inventory_reservation_status` & `PaymentTransaction.status`) prevent double stock deduction when payment verification, webhooks, or reconciliation run on the same order.

---

## 4. Invoice PDF & Admin Financial Visibility

- Upgraded [services/invoice_service.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/services/invoice_service.py) PDF invoices with Origin State, Place of Supply, per-item HSN / GST% / Taxable Value / Tax columns, CGST+SGST / IGST breakdown, and payment reference.
- Extended `/api/admin/payments` and Admin Order/Payments modals (`static/js/admin.js`, `templates/admin/payments.html`) to expose subtotal, discounts, taxable value, CGST/SGST/IGST, delivery fee, `inventory_reservation_status`, refund status, and manual gateway reconciliation (`POST /api/admin/payments/<id>/reconcile`).

---

## 5. Verification

- **Pre-10F Backup:** `backups/velora_db_backup_20261219_155853.json` (`25` categories, `968` products, `2` orders, `6` users).
- **Pytest:** Full regression + Phase 10F suite (`test_01` through `test_37`) executed after final edits.
