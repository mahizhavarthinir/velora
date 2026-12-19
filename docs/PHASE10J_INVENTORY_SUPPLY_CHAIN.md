# VELORA — Phase 10J: Advanced Inventory, Warehouse & Supply Chain Management

## 1. Models & Database Migrations
Phase 10J extends existing Phase 10B/10D operations models cleanly on branch `phase-10j-inventory-supply-chain` without duplicating models:
- **Extended `fulfillment_centers`** (`FulfillmentCenter` in [operations.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/models/operations.py)): Added `capacity_units`.
- **Extended `center_inventory`** (`CenterInventory`): Added `damaged_quantity`, `quarantined_quantity`, and `in_transit_quantity` with non-negative `CHECK` constraints (`available_quantity = stock_quantity - reserved_quantity - allocated_quantity`).
- **Extended `suppliers`** (`Supplier`): Added `contact_person`, `address`, `notes`, and `to_dict(include_sensitive=...)`.
- **Extended `purchase_orders`** (`PurchaseOrder`): Added `received_quantity`, `expected_delivery_date`, `approved_by_user_id`, and `approved_at`.
- **Extended `stock_movements`** (`StockMovement`): Added `previous_quantity`, `new_quantity`, and `reason`.
- **New `stock_transfers`** (`StockTransfer` in [supply_chain.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/models/supply_chain.py)): Lifecycle `Requested -> Approved -> Dispatched -> In Transit -> Partially Received / Received` (plus `Rejected` / `Cancelled`) with `idempotency_key`.
- **New `goods_receipts`** (`GoodsReceipt` in [supply_chain.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/models/supply_chain.py)): Tracks `received_quantity`, `accepted_quantity`, `damaged_quantity`, `rejected_quantity`, inspection/discrepancy notes, and unique `idempotency_key`.

All schema updates execute idempotently via [database.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/database.py).

---

## 2. Inventory Accounting Rules
1. **Sellable Physical Stock (`stock_quantity` / `Product.stock`)**: Increased ONLY on verified goods receipt (`accepted_quantity`), transfer receipt (`accepted_quantity`), positive admin adjustments, or inspected `restockable` returns.
2. **Quarantined & Damaged Stock**: Damaged receipts/transfers/returns increment `damaged_quantity` + `quarantined_quantity` (or `Product.damaged_quarantine_stock`) separately and NEVER enter sellable stock. Rejected supplier items do not enter sellable or warehouse stock.
3. **No Negative Stock**: All global & warehouse adjustments validate `target >= 0` and `target >= committed (reserved + allocated)`.
4. **Concurrency Locking**: Adjustments, transfers, PO receipts, checkout reservations, and returns share `_INVENTORY_LOCK` and `SELECT FOR UPDATE` row locks (`services/supply_chain_service.py` + `services/quick_commerce_service.py`).
5. **PO Creation/Approval Isolation**: Creating or approving a `PurchaseOrder` never mutates physical inventory; only verified `GoodsReceipt` entries update stock.

---

## 3. Transfer & Purchase Order Lifecycles
- **Stock Transfer**: `Requested -> Approved` (or `Rejected`/`Cancelled`) `-> Dispatched / In Transit` (source `stock_quantity` deducted, destination `in_transit_quantity` incremented) `-> Partially Received / Received` (`in_transit_quantity` cleared, accepted units added to destination `stock_quantity`, damaged units quarantined). Duplicate dispatches and duplicate/over-receipts return `409` / `400`.
- **Purchase Order & Goods Receipt**: `Draft -> Submitted -> Approved -> Partially Received -> Received`. Each receipt verifies `accepted + damaged + rejected == received <= outstanding_quantity` with `idempotency_key` deduplication (`409`).
- **Low-Stock Alerts**: Computed dynamically from actual `CenterInventory` `reorder_level` and global thresholds with suggested reorder quantities (never auto-orders POs).

---

## 4. API Endpoints (`routes/supply_chain.py` & `routes/operations.py`)
All supply chain routes enforce `@admin_required` (`401`/`403`) and record `AuditLog` entries:
- `GET /admin/supply-chain`
- `GET /api/admin/warehouses/summary`
- `POST /api/admin/inventory/adjust`
- `GET /api/admin/inventory/movements`
- `GET /api/admin/inventory/low-stock-alerts`
- `GET / POST /api/admin/stock-transfers`
- `POST /api/admin/stock-transfers/<id>/review` (`Approved`/`Rejected`/`Cancelled`)
- `POST /api/admin/stock-transfers/<id>/dispatch`, `/in-transit`, `/receive`
- `GET / POST /api/admin/suppliers`, `GET / PUT / DELETE /api/admin/suppliers/<id>`
- `GET / POST /api/admin/purchase-orders`, `POST /api/admin/purchase-orders/<id>/status`
- `GET / POST /api/admin/goods-receipts`

---

## 5. Security, Audit & Verified Test Results
- All endpoints enforce `@admin_required` (`401` unauthenticated, `403` for `customer` and `delivery_partner`), CSRF protection, Decimal PO unit costs, row locks, and `AuditLog` entries.
- **Full Pytest Suite** (`.\.venv\Scripts\python.exe -m pytest -v`): **`34 passed in 93.57s`**, `0` failed, `0` skipped (`test_01`–`test_43` regressions plus `test_44` and `test_45`).
- **Live Waitress HTTP Smoke Checks** (`http://127.0.0.1:5000`): `/api/health -> 200`, `/admin/supply-chain -> 200`, `/static/js/supply_chain_admin.js -> 200`, unauthenticated `/api/admin/* -> 401`.
- **MySQL 8.4.9 `velora_db` Verification**: Preserved `25` categories, `968` products (`total_product_stock = 29498`), `2` orders, `6` users, and `0` fabricated supply chain rows.

---

## 6. Known Limitations
1. Single-line `PurchaseOrder` model (reused from Phase 10B) covers one product per PO number; multi-SKU supplier shipments use multiple linked PO numbers.
2. External EDI/ERP carrier webhooks for automated ASN/GRN sync are out of scope; receipts are verified explicitly by authenticated admin users.
3. Live Chrome DevTools visual check remained blocked by tool permission policy; live verification relies on Waitress HTTP endpoints and pytest.
