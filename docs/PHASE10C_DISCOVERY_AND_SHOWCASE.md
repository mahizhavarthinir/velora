# VELORA — Phase 10C: Discovery, Search, Showcases & Strict PIN Persistence

**Branch:** `phase-10c-discovery-search-showcase`  
**Base Commit (Phase 10B):** `c765d40351e1807f28e20cba8da4e8910ded67ca` (`phase-10b-schema-foundations`)  
**Pre-Phase 10C Backup:** `backups/velora_db_backup_20261219_150206.json`

---

## 1. Schema Extension

- **`users.delivery_pincode`** (`VARCHAR(10) NULL`) added to `User` (`models/user.py`) and included in `User.to_dict()`.
- Idempotent additive migration added in `database.py` (`_apply_incremental_migrations()`) so `flask --app app init-db` can be run repeatedly without altering or dropping existing tables.

---

## 2. Strict 6-Digit Indian PIN Persistence & Honest Zone Lookup

- **Endpoints:** `GET /api/location/pincode`, `POST /api/location/pincode`, `GET/POST /api/delivery/check` (`routes/features.py`)
- **Validation rule:** Regex `^[1-9]\d{5}$` (enforced on both frontend in `templates/base.html` / `static/js/main.js` and backend in `routes/features.py`). Rejects leading `0`, non-numeric characters, and lengths other than 6 with HTTP `400`. Submitting an empty string clears the PIN (`200`).
- **Persistence:** Updates `session["delivery_pincode"]`. When a customer is logged in, persists to `users.delivery_pincode` in MySQL and reloads it into session on login (`_establish_user_session` in `routes/auth.py`).
- **Zone lookup:** Queries active `DeliveryZone` records and returns `zone` + `zone_configured` honestly without fabricating delivery availability or ETAs.

---

## 3. Search, Autocomplete, Filters & Layout Switcher

- **Endpoints:**
  - `GET /api/products/autocomplete` (`routes/products.py`)
  - `GET /api/products` (`routes/products.py`)
- **Capabilities:**
  - Matches across product name, brand, description, specifications, `Product.sku`, and `Product.gtin_barcode`.
  - Computes typo-tolerant fallback suggestions (`did_you_mean`) via `difflib.get_close_matches` when an exact search returns zero results.
  - Exposes `popular_searches` in autocomplete responses when focused with no query.
  - Adds server-side `min_discount` filter (`10`, `25`, `40`, etc.) and Shop sidebar `#discountFilterList` (`templates/shop.html`, `static/js/products.js`).
  - Adds Shop `#viewGridBtn` / `#viewListBtn` toggle switching `.product-grid` to `.product-grid--list`.
  - Product detail pages (`templates/product_details.html`) display `mrp`, `gtin_barcode`, `country_of_origin`, and a Verified badge only when `verification_status == 'verified'`.

---

## 4. Homepage Showcases & Newsletter Subscription

- **`home_page()` (`routes/products.py`, `templates/index.html`):**
  - Renders dedicated category showcase sections (`Grocery & Pantry`, `Beauty & Personal Care`, `Electronics Showcase`, `Fashion Picks`, `Household Essentials`), `Available Coupon Codes` strip (`active_coupons`), active `hero_banners`, and `#newsletterForm`.
- **Newsletter endpoint:** `POST /api/newsletter/subscribe` (`routes/features.py`) validates email format, enforces CSRF protection, and persists active subscriptions into `NewsletterSubscriber` (`newsletter_subscribers`).

---

## 5. Admin Catalogue Audit & CSV Bulk Import

- **Endpoints (`routes/products.py`, protected by `@admin_required` + CSRF):**
  - `GET /api/admin/products/audit`: Reports counts of unverified products, missing MRP, missing GTIN/barcode, missing country of origin, and `image_needs_review`.
  - `POST /api/admin/products/import`: Imports products from uploaded CSV (`multipart/form-data`, file field `file`).
    - Required columns: `name`, `category` (or `category_id`), `price`.
    - Optional columns: `sku`, `gtin_barcode`, `brand`, `description`, `mrp`, `original_price`, `stock`, `country_of_origin`, `image_url`, `verification_status`, `is_featured`, `is_new_arrival`, `is_best_seller`, `is_flash_sale`.
    - Detects duplicates against existing `sku`, `gtin_barcode`, or `(name, category_id)` (including intra-CSV duplicates) without overwriting existing records.
    - Writes `StockMovement` (for initial stock > 0) and `AuditLog` entries for traceability.
- **UI:** `#openCatalogAuditBtn`, `#openCsvImportBtn`, `#catalogAuditModal`, and `#csvImportModal` in `templates/admin/products.html` and `static/js/admin.js`.
