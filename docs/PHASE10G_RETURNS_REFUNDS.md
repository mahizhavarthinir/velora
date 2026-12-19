# VELORA — Phase 10G: Returns, Cancellations & Refund Management

## Overview
Phase 10G implements a post-purchase management architecture for customer cancellations, configurable category return policies, evidence uploads, warehouse inspection disposition, Razorpay Test Mode full/partial refunds, manual COD payout tracking, and strict role-based isolation on branch `phase-10g-returns-refunds`.

---

## 1. Database Schema Changes (Additive & Non-Destructive)

### New Tables
1. **`return_policies`** (`ReturnPolicy` in `models/extras.py`)
   - Category-level policies (`category_name`, `is_returnable`, `return_window_days`, `requires_proof_image`, `notes`).
2. **`cancellation_requests`** (`CancellationRequest` in `models/extras.py`)
   - Tracks full-order (`scope='full_order'`) and item-level (`scope='item'`, `order_item_id`, `cancelled_quantity`) cancellations.
   - Records `reason_code`, `reason_text`, `status` (`Requested`, `Completed`, `Approved`, `Rejected`), `stock_released`, `reviewed_by_user_id`, `admin_notes`.
3. **`refund_transactions`** (`RefundTransaction` in `models/order.py`)
   - Decimal-backed ledger (`amount` `Numeric(10, 2)`) linked to `order_id`, `payment_transaction_id`, and `return_request_id`.
   - Tracks `refund_mode` (`razorpay` / `manual_cod` / `demo`), `refund_type` (`full` / `partial`), `provider_refund_id`, `manual_reference`, `status` (`pending`, `processed`, `failed`), `idempotency_key` (unique), `reason`, `admin_notes`, `failure_reason`, `processed_by_user_id`, and `processed_at`.

### Additive Columns on Existing Tables
- `products.damaged_quarantine_stock` (`Integer`, default `0`) — quarantines defective/damaged returned stock separately from sellable inventory.
- `orders.total_refunded_amount` (`Numeric(10, 2)`, default `0.00`).
- `order_items.cancelled_quantity`, `returned_quantity`, `item_status`, `cancellation_reason`.
- `return_requests.order_item_id`, `return_quantity`, `reason_code`, `evidence_image_url`, `pickup_status`, `inspection_status`, `inspection_notes`, `inventory_disposition`, `requested_refund_amount`, `approved_refund_amount`, `updated_at`.

All migrations are idempotent via `database.init_db_and_seed()`.

---

## 2. Workflows & Lifecycle States

### Cancellation Rules (`services/refund_return_service.py`)
- **Immediate self-service cancellation**: Allowed on `Pending`, `Payment Processing`, and `Confirmed` orders (full or item-level, recorded with `status='Completed'`). Automatically releases allocated/reserved stock once and writes `StockMovement` (`movement_type='order_cancel_release'`, `reference_type='order'`).
- **Admin review required**: Orders in `Processing` create a `Requested` cancellation record without prematurely releasing stock until admin approves via `PUT /api/admin/cancellations/<id>` (`Approved` / `Rejected`).
- **Blocked**: Orders already `Packed`, `Ready for Dispatch`, `Shipped`, `Out for Delivery`, `Delivered`, `Cancelled`, `Returned`, or `Refunded`. Duplicate pending `Requested` cancellations return `409` and double stock releases are blocked.

### Return Lifecycle (`RETURN_STATUSES`)
`Requested` -> `Approved` -> `Pickup Scheduled` -> `Picked Up` -> `Received` -> `Inspected` -> `Refund Approved` -> `Refunded` (plus `Rejected`, `Cancelled`, `Failed`).

- **Pickup truthfulness**: Since no third-party reverse-logistics courier API is configured, return requests initialize `pickup_status` to `"Pending Manual Arrangement"` without fabricating courier tracking numbers or schedules.
- **Category & window enforcement**: Evaluated dynamically against `ReturnPolicy` (`category_name`, fallback `"*"`) and `order.delivered_at or order.created_at`.
- **Inspection & Inventory Disposition**: `POST /api/admin/returns/<id>/inspect` blocks pre-receipt statuses (`Requested`, `Approved`, `Pickup Scheduled`, `Rejected`, `Cancelled`, `Failed` with `400`) and duplicate inspections (`409`).
  - `restockable`: increments sellable `Product.stock` once (`movement_type='return_restock'`).
  - `damaged_non_restockable`: increments `Product.damaged_quarantine_stock` (`movement_type='return_damaged_quarantine'`) without polluting sellable stock.

---

## 3. API Endpoints

### Customer Endpoints (`routes/orders.py`)
- `POST /api/orders/<id>/cancel` — Full or item-level cancellation (`order_item_id`, `quantity`, `reason_code`, `reason`).
- `GET /api/cancellations` — Authenticated customer's own cancellation history.
- `GET /api/refunds/mine` — Authenticated customer's own refund transactions.
- `GET / POST /api/returns` — List or submit return requests with policy & remaining-quantity checks (`return_quantity` or `quantity`).
- `POST /api/returns/upload-evidence` — Authenticated image proof upload (multipart field `image`, Pillow + magic-byte validated).

### Admin Endpoints (`routes/admin.py`, `@admin_required` + audit logged)
- `GET /api/admin/returns` (filterable by `status`, `order_id`, `search`, `date_from`, `date_to`) & `PUT /api/admin/returns/<id>`
- `POST /api/admin/returns/<id>/inspect`
- `GET /api/admin/cancellations` & `PUT /api/admin/cancellations/<id>`
- `GET / POST /api/admin/refunds` — Full/partial Razorpay Test Mode refunds (`idempotency_key` deduplicated, capped strictly at captured minus already refunded) and COD manual pending refunds (`mark_manual_pending`).
- `POST /api/admin/refunds/<id>/confirm-cod` — Settle a pending COD refund with payout reference (`manual_reference`).
- `GET / PUT /api/admin/return-policies` — Manage category return policies (`category_name`/`category`, `requires_proof_image`/`requires_evidence_for_damage`).

### Razorpay Webhook Synchronization (`services/razorpay_service.py`)
- `POST /api/webhooks/razorpay` reconciles `refund.created`, `refund.processed`, and `refund.failed` events using HMAC signature verification and `PaymentWebhookEvent` / `provider_refund_id` deduplication.

---

## 4. Security, RBAC, Monetary & GST Safeguards
- **Customer isolation**: Ownership checks (`order.user_id == current_user.id`) enforced across cancellations, returns, refunds, and PDF invoices (`404`/`403` on unauthorized access).
- **Delivery Partner isolation**: Accounts with `role == 'delivery_partner'` receive `403` on `/api/orders/<id>/cancel`, `/api/returns`, `/api/returns/upload-evidence`, `/api/cancellations`, `/api/refunds/mine`, and all `/api/admin/*` endpoints.
- **Decimal precision & GST integrity**: Refund caps use `Decimal` arithmetic (`0.01` rounding). Original `Order` and `OrderItem` GST breakdowns (`taxable_amount`, `cgst_amount`, `sgst_amount`, `igst_amount`) are preserved intact as historical tax invoices (credit notes should reflect partial refunds separately without mutating historical invoice tax lines).
- **Test Mode lock**: Razorpay Live Mode remains disabled; `PAYMENT_MODE` is `development` locally.

---

## 5. Known Operational Limitations
1. Reverse-logistics courier scheduling is handled manually (`Pending Manual Arrangement`) until a courier webhook API is integrated.
2. Separate GST Credit Note PDF generation for partial returns is not yet automated; existing invoices remain downloadable for `Paid`, `Partially Refunded`, and `Refunded` orders while preserving original GST figures.
3. Live Chrome DevTools automated screenshot inspection was blocked in this environment (`execute_url` permission policy); manual browser verification at `http://127.0.0.1:5000` is recommended.
