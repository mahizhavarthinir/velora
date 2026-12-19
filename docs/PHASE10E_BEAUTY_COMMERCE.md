# VELORA — Phase 10E: Beauty & Personal Care & Brand Commerce

**Branch:** `phase-10e-beauty-commerce`  
**Base Commit (Phase 10D):** `11c48018c5424402ba385e77774c709c056a3e51` (`phase-10d-quick-commerce`)  
**Pre-Phase 10E Backup:** `backups/velora_db_backup_20261219_154226.json`

---

## 1. Schema Extensions & Models (Non-Destructive)

Applied via `db.create_all()` and `_apply_incremental_migrations()` (`flask --app app init-db`):

- **New Tables (`models/product.py`):**
  - `beauty_collections` (`BeautyCollection`): `id`, `name`, `slug`, `subtitle`, `description`, `banner_url`, `target_subcategory`, `product_ids`, `is_active`, `sort_order`, `created_at`.
  - `frequently_bought_associations` (`FrequentlyBoughtAssociation`): `id`, `product_id`, `associated_product_id`, `sort_order`, `created_by_user_id`, `created_at` (with unique constraint `uq_fbt_product_assoc`).
- **Extended Tables:**
  - `brands` (`Brand`): added `banner_url`, `is_active`, `sort_order`.
  - `product_variants` (`ProductVariant`): added `shade`, `volume`.
  - `products` (`Product`): added `ingredients`, `benefits`, `how_to_use`, `skin_type`, `hair_type` (left `NULL` on existing records with zero fabricated claims).
  - `reviews` (`Review`, `models/extras.py`): added `image_url`.
  - `cart_items` (`CartItem`) & `order_items` (`OrderItem`): added `variant_id` (and `variant_sku` on `order_items`).

---

## 2. Routes & Features Added

### Public Storefront (`routes/beauty.py`, `routes/products.py`, `routes/cart.py`)
- **`GET /beauty`:** Dedicated Beauty & Personal Care studio hub supporting Makeup, Skincare, Haircare, Fragrance, Bath & Body, Personal Care, and Men's Grooming sub-hubs, Beauty Offers/Discounts, Trending, New Arrivals, Best Sellers, Featured Brands (`/brands/<slug>`), Beauty Banners (`placement='beauty'`), and `BeautyCollection` showcases.
- **`GET /brands/<slug>` & `GET /api/brands/<slug>/products`:** Brand showcase with logo, banner, manufacturer metadata, category filter, min/max price filter, discount filter (`min_discount`), search, sorting, and pagination. Returns `404` when inactive or missing.
- **Product Details (`templates/product_details.html`, `static/js/products.js`):**
  - Displays `ingredients`, `benefits`, `how_to_use`, `skin_type`, `hair_type`, `country_of_origin`, and `manufacturer` only when populated.
  - Interactive shade/volume/size/colour variant chips (`#structuredVariantGroup`) displaying live variant SKU, variant stock, and price delta, requiring a valid selection before Add to Cart / Buy Now when multiple structured variants exist.
  - Verified Purchase badge awarded exclusively when the user has a completed `Delivered` paid (`Paid` / `Demo Paid`) order containing that `product_id`; duplicate reviews by the same user on the same product are rejected (`409`); live rating distribution (`5★..1★`) and moderation recalculation (`recompute_product_rating`).
  - Selectable Frequently Bought Together panel calling `POST /api/products/<id>/bundle-quote` for server-side combined pricing, stock verification, and coupon discount calculation before `POST /api/cart/bundle`.

### Admin Beauty Console (`routes/beauty.py`, `routes/admin.py`, `templates/admin/beauty.html`, `static/js/beauty_admin.js`)
- **`GET /admin/beauty`:** Protected by `@admin_required` with full audit logging (`AuditLog`) across:
  - `GET/POST /api/admin/brands`, `PUT /api/admin/brands/<id>`
  - `PUT /api/admin/beauty-categories`
  - `GET/POST /api/admin/beauty-collections`, `PUT/DELETE /api/admin/beauty-collections/<id>`
  - `GET/POST /api/admin/banners`, `PUT/DELETE /api/admin/banners/<id>`
  - `PUT /api/admin/products/<id>/beauty-details`
  - `GET/POST /api/admin/products/<id>/variants`, `PUT/DELETE /api/admin/variants/<id>`
  - `GET/POST /api/admin/products/<id>/fbt`, `DELETE /api/admin/fbt/<id>`
  - Updated review moderation (`PUT /api/admin/reviews/<id>/toggle`, `DELETE /api/admin/reviews/<id>`) to recalculate live product averages and log audits.

---

## 3. Database Verification & Regression Suite

- **Pre-Phase 10E Backup:** `backups/velora_db_backup_20261219_154226.json` (`25` categories, `968` products, `2` orders, `6` users).
- **Post-Phase 10E Live MySQL Counts:** `25` categories, `968` products (`137` under `Beauty & Personal Care`), `2` orders, `6` users.
- **Pytest (`.\.venv\Scripts\python.exe -m pytest -v`):** All **24** tests (`test_01` through `test_35`) executed after the final edit.
