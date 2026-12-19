import json
import os
import unicodedata
from datetime import datetime, timedelta, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from sqlalchemy import inspect, text

db = SQLAlchemy()
bcrypt = Bcrypt()


def _apply_incremental_migrations() -> None:
    """Safely add new columns to existing MySQL/SQL tables without losing existing data."""
    inspector = inspect(db.engine)
    dialect = db.engine.dialect.name
    bool_default_false = "TINYINT(1) NOT NULL DEFAULT 0" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT 0"
    bool_default_true = "TINYINT(1) NOT NULL DEFAULT 1" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT 1"
    numeric_zero = "DECIMAL(10, 2) NOT NULL DEFAULT 0.00" if dialect == "mysql" else "NUMERIC(10, 2) NOT NULL DEFAULT 0.00"

    column_migrations = {
        "users": [
            ("phone", "VARCHAR(40) NULL"),
            ("mobile_number", "VARCHAR(20) NULL"),
            ("is_mobile_verified", bool_default_false),
            ("sms_opt_in", bool_default_false),
            ("delivery_pincode", "VARCHAR(10) NULL"),
            ("is_active", bool_default_true),
            ("session_version", "INT NOT NULL DEFAULT 1"),
            ("loyalty_points", "INT NOT NULL DEFAULT 100"),
        ],
        "categories": [
            ("subcategories", "TEXT NULL"),
        ],
        "products": [
            ("brand", "VARCHAR(80) NULL"),
            ("brand_id", "INT NULL"),
            ("manufacturer", "VARCHAR(140) NULL"),
            ("sku", "VARCHAR(60) NULL"),
            ("gtin_barcode", "VARCHAR(64) NULL"),
            ("country_of_origin", "VARCHAR(80) NULL"),
            ("hsn_code", "VARCHAR(20) NULL"),
            ("gst_rate", "DECIMAL(5, 2) NULL" if dialect == "mysql" else "NUMERIC(5, 2) NULL"),
            ("tax_inclusive", bool_default_true),
            ("reserved_stock", "INT NOT NULL DEFAULT 0"),
            ("damaged_quarantine_stock", "INT NOT NULL DEFAULT 0"),
            ("verification_status", "VARCHAR(30) NOT NULL DEFAULT 'unverified'"),
            ("supplier_id", "INT NULL"),
            ("specifications", "TEXT NULL"),
            ("ingredients", "TEXT NULL"),
            ("benefits", "TEXT NULL"),
            ("how_to_use", "TEXT NULL"),
            ("skin_type", "VARCHAR(120) NULL"),
            ("hair_type", "VARCHAR(120) NULL"),
            ("data_source", "VARCHAR(60) NULL"),
            ("is_rating_verified", bool_default_false),
            ("image_needs_review", bool_default_false),
            ("subcategory", "VARCHAR(80) NULL"),
            ("gallery_images", "TEXT NULL"),
            ("variants", "TEXT NULL"),
            ("mrp", "DECIMAL(10, 2) NULL" if dialect == "mysql" else "NUMERIC(10, 2) NULL"),
            ("is_flash_sale", bool_default_false),
            ("flash_sale_price", "DECIMAL(10, 2) NULL" if dialect == "mysql" else "NUMERIC(10, 2) NULL"),
            ("flash_sale_ends_at", "DATETIME NULL"),
        ],
        "brands": [
            ("banner_url", "VARCHAR(500) NULL"),
            ("is_active", bool_default_true),
            ("sort_order", "INT NOT NULL DEFAULT 0"),
        ],
        "product_variants": [
            ("shade", "VARCHAR(80) NULL"),
            ("volume", "VARCHAR(60) NULL"),
        ],
        "reviews": [
            ("is_verified_purchase", bool_default_false),
            ("image_url", "VARCHAR(500) NULL"),
        ],
        "cart_items": [
            ("selected_variant", "VARCHAR(120) NULL"),
            ("variant_id", "INT NULL"),
        ],
        "orders": [
            ("discount_amount", numeric_zero),
            ("coupon_code", "VARCHAR(40) NULL"),
            ("gift_card_code", "VARCHAR(40) NULL"),
            ("gift_card_amount", numeric_zero),
            ("loyalty_points_used", "INT NOT NULL DEFAULT 0"),
            ("loyalty_discount", numeric_zero),
            ("loyalty_points_earned", "INT NOT NULL DEFAULT 0"),
            ("delivery_date", "VARCHAR(40) NULL"),
            ("delivery_slot", "VARCHAR(80) NULL"),
            ("estimated_delivery", "VARCHAR(60) NULL"),
            ("payment_method", "VARCHAR(40) NOT NULL DEFAULT 'Demo Checkout'"),
            ("payment_status", "VARCHAR(40) NOT NULL DEFAULT 'Demo Paid'"),
            ("payment_gateway", "VARCHAR(30) NOT NULL DEFAULT 'demo'"),
            ("razorpay_order_id", "VARCHAR(80) NULL"),
            ("razorpay_payment_id", "VARCHAR(80) NULL"),
            ("paid_at", "DATETIME NULL"),
            ("cancellation_reason", "VARCHAR(255) NULL"),
            ("fulfillment_center_id", "INT NULL"),
            ("delivery_zone_id", "INT NULL"),
            ("delivery_partner_id", "INT NULL"),
            ("is_quick_commerce", bool_default_false),
            ("delivery_status", "VARCHAR(40) NULL"),
            ("assigned_at", "DATETIME NULL"),
            ("delivered_at", "DATETIME NULL"),
            ("shipping_state", "VARCHAR(80) NULL"),
            ("seller_state", "VARCHAR(80) NULL"),
            ("taxable_amount", numeric_zero),
            ("cgst_amount", numeric_zero),
            ("sgst_amount", numeric_zero),
            ("igst_amount", numeric_zero),
            ("total_tax_amount", numeric_zero),
            ("delivery_proof_note", "VARCHAR(255) NULL"),
            ("inventory_finalized", bool_default_false),
            ("inventory_reservation_status", "VARCHAR(30) NOT NULL DEFAULT 'none'"),
            ("reservation_expires_at", "DATETIME NULL"),
            ("total_refunded_amount", numeric_zero),
            ("idempotency_key", "VARCHAR(120) NULL"),
        ],
        "fulfillment_centers": [
            ("address", "TEXT NULL"),
            ("contact_phone", "VARCHAR(40) NULL"),
            ("contact_email", "VARCHAR(180) NULL"),
            ("operating_hours", "VARCHAR(120) NOT NULL DEFAULT '07:00 - 22:00'"),
            ("capacity_units", "INT NULL"),
        ],
        "suppliers": [
            ("contact_person", "VARCHAR(120) NULL"),
            ("address", "TEXT NULL"),
            ("notes", "VARCHAR(300) NULL"),
        ],
        "purchase_orders": [
            ("received_quantity", "INT NOT NULL DEFAULT 0"),
            ("expected_delivery_date", "DATE NULL"),
            ("approved_by_user_id", "INT NULL"),
            ("approved_at", "DATETIME NULL"),
        ],
        "stock_movements": [
            ("previous_quantity", "INT NULL"),
            ("new_quantity", "INT NULL"),
            ("reason", "VARCHAR(255) NULL"),
        ],
        "delivery_zones": [
            ("serviceability_notes", "VARCHAR(255) NULL"),
            ("cut_off_hour", "INT NOT NULL DEFAULT 21"),
            ("updated_at", "DATETIME NULL"),
        ],
        "center_inventory": [
            ("allocated_quantity", "INT NOT NULL DEFAULT 0"),
            ("damaged_quantity", "INT NOT NULL DEFAULT 0"),
            ("quarantined_quantity", "INT NOT NULL DEFAULT 0"),
            ("in_transit_quantity", "INT NOT NULL DEFAULT 0"),
        ],
        "delivery_partners": [
            ("user_id", "INT NULL"),
            ("vehicle_number", "VARCHAR(40) NULL"),
            ("updated_at", "DATETIME NULL"),
        ],
        "order_items": [
            ("selected_variant", "VARCHAR(120) NULL"),
            ("variant_id", "INT NULL"),
            ("variant_sku", "VARCHAR(80) NULL"),
            ("hsn_code", "VARCHAR(20) NULL"),
            ("gst_rate", numeric_zero),
            ("tax_inclusive", bool_default_true),
            ("taxable_value", numeric_zero),
            ("cgst_amount", numeric_zero),
            ("sgst_amount", numeric_zero),
            ("igst_amount", numeric_zero),
            ("tax_amount", numeric_zero),
            ("cancelled_quantity", "INT NOT NULL DEFAULT 0"),
            ("returned_quantity", "INT NOT NULL DEFAULT 0"),
            ("item_status", "VARCHAR(30) NOT NULL DEFAULT 'Active'"),
            ("cancellation_reason", "VARCHAR(255) NULL"),
        ],
        "return_requests": [
            ("order_item_id", "INT NULL"),
            ("return_quantity", "INT NULL"),
            ("reason_code", "VARCHAR(40) NOT NULL DEFAULT 'other'"),
            ("evidence_image_url", "VARCHAR(500) NULL"),
            ("pickup_status", "VARCHAR(60) NOT NULL DEFAULT 'Pending Manual Arrangement'"),
            ("inspection_status", "VARCHAR(40) NULL"),
            ("inspection_notes", "VARCHAR(300) NULL"),
            ("inventory_disposition", "VARCHAR(40) NOT NULL DEFAULT 'Pending Inspection'"),
            ("requested_refund_amount", "DECIMAL(10, 2) NULL" if dialect == "mysql" else "NUMERIC(10, 2) NULL"),
            ("approved_refund_amount", "DECIMAL(10, 2) NULL" if dialect == "mysql" else "NUMERIC(10, 2) NULL"),
            ("updated_at", "DATETIME NULL"),
        ],
        "notifications": [
            ("category", "VARCHAR(40) NOT NULL DEFAULT 'general'"),
            ("event_type", "VARCHAR(60) NULL"),
            ("idempotency_key", "VARCHAR(160) NULL"),
            ("related_order_id", "INT NULL"),
            ("related_return_id", "INT NULL"),
            ("read_at", "DATETIME NULL"),
        ],
        "sms_logs": [
            ("dlt_pe_id", "VARCHAR(60) NULL"),
            ("idempotency_key", "VARCHAR(120) NULL"),
            ("retry_count", "INT NOT NULL DEFAULT 0"),
            ("gateway_status_code", "VARCHAR(40) NULL"),
            ("delivery_status_detail", "VARCHAR(255) NULL"),
            ("dlr_payload", "TEXT NULL"),
            ("delivered_at", "DATETIME NULL"),
            ("updated_at", "DATETIME NULL"),
        ],
    }

    existing_tables = set(inspector.get_table_names())
    with db.engine.begin() as conn:
        for table_name, cols in column_migrations.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_ddl in cols:
                if col_name not in existing_cols:
                    conn.execute(
                        text(f"ALTER TABLE `{table_name}` ADD COLUMN `{col_name}` {col_ddl}")
                    )
        if dialect == "mysql" and "products" in existing_tables:
            conn.execute(text("ALTER TABLE `products` MODIFY COLUMN `rating` DECIMAL(3, 2) NULL"))
            existing_indexes = {
                idx.get("name") for idx in inspector.get_indexes("products") if idx.get("name")
            }
            for idx_name, col_name in (
                ("ix_products_brand", "brand"),
                ("ix_products_sku", "sku"),
                ("ix_products_gtin_barcode", "gtin_barcode"),
                ("ix_products_supplier_id", "supplier_id"),
            ):
                if idx_name not in existing_indexes:
                    conn.execute(
                        text(f"CREATE INDEX `{idx_name}` ON `products` (`{col_name}`)")
                    )
            if "suppliers" in existing_tables:
                fk_exists = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE "
                        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'products' "
                        "AND COLUMN_NAME = 'supplier_id' AND REFERENCED_TABLE_NAME = 'suppliers'"
                    )
                ).scalar()
                if not fk_exists:
                    conn.execute(
                        text(
                            "ALTER TABLE `products` ADD CONSTRAINT `fk_products_supplier_id` "
                            "FOREIGN KEY (`supplier_id`) REFERENCES `suppliers`(`id`) ON DELETE SET NULL"
                        )
                    )
        if dialect == "mysql" and "users" in existing_tables:
            chk_row = conn.execute(
                text(
                    "SELECT CHECK_CLAUSE FROM information_schema.CHECK_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE() AND CONSTRAINT_NAME = 'ck_users_role'"
                )
            ).fetchone()
            if chk_row and "delivery_partner" not in (chk_row[0] or ""):
                conn.execute(text("ALTER TABLE `users` DROP CHECK `ck_users_role`"))
                conn.execute(
                    text(
                        "ALTER TABLE `users` ADD CONSTRAINT `ck_users_role` "
                        "CHECK (`role` IN ('customer', 'admin', 'delivery_partner'))"
                    )
                )
        if dialect == "mysql" and "orders" in existing_tables:
            ord_indexes = {
                idx.get("name") for idx in inspector.get_indexes("orders") if idx.get("name")
            }
            if "uq_orders_idempotency_key" not in ord_indexes and "ix_orders_idempotency_key" not in ord_indexes:
                conn.execute(
                    text("CREATE UNIQUE INDEX `uq_orders_idempotency_key` ON `orders` (`idempotency_key`)")
                )
        if dialect == "mysql" and "notifications" in existing_tables:
            n_indexes = {
                idx.get("name") for idx in inspector.get_indexes("notifications") if idx.get("name")
            }
            for idx_name, col_name, uniq in (
                ("ix_notifications_category", "category", False),
                ("ix_notifications_event_type", "event_type", False),
                ("uq_notifications_idempotency_key", "idempotency_key", True),
            ):
                if idx_name not in n_indexes:
                    kind = "UNIQUE INDEX" if uniq else "INDEX"
                    conn.execute(
                        text(f"CREATE {kind} `{idx_name}` ON `notifications` (`{col_name}`)")
                    )
        if dialect == "mysql":
            for tbl, idx_name, col_name in (
                ("orders", "ix_orders_created_at", "created_at"),
                ("payment_transactions", "ix_payment_transactions_created_at", "created_at"),
                ("refund_transactions", "ix_refund_transactions_created_at", "created_at"),
                ("return_requests", "ix_return_requests_created_at", "created_at"),
                ("return_requests", "ix_return_requests_status", "status"),
                ("users", "ix_users_created_at", "created_at"),
            ):
                if tbl in existing_tables:
                    cur_idxs = {
                        idx.get("name") for idx in inspector.get_indexes(tbl) if idx.get("name")
                    }
                    if idx_name not in cur_idxs:
                        conn.execute(
                            text(f"CREATE INDEX `{idx_name}` ON `{tbl}` (`{col_name}`)")
                        )


def init_db_and_seed() -> None:
    """Create/upgrade all database tables and seed 25 categories & real multi-brand products idempotently."""
    from models.operations import (  # noqa: F401
        Banner,
        CenterInventory,
        DeliveryAttempt,
        DeliveryPartner,
        DeliveryZone,
        FulfillmentCenter,
        InventoryReservation,
        NewsletterSubscriber,
        OrderStatusHistory,
        PurchaseOrder,
        StockMovement,
        StoreTaxSetting,
        Supplier,
    )
    from models.user import User
    from models.product import (  # noqa: F401
        BeautyCollection,
        Brand,
        Category,
        FrequentlyBoughtAssociation,
        Product,
        ProductImage,
        ProductVariant,
    )
    from models.order import Order, OrderItem, PaymentTransaction, PaymentWebhookEvent, RefundTransaction  # noqa: F401
    from models.supply_chain import GoodsReceipt, StockTransfer  # noqa: F401
    from models.notifications import (  # noqa: F401
        NotificationOutbox,
        NotificationPreference,
        NotificationTemplate,
    )
    from models.cart import CartItem  # noqa: F401
    from models.extras import (
        Address,
        AuditLog,  # noqa: F401
        CancellationRequest,  # noqa: F401
        Coupon,
        GiftCard,
        Notification,
        OtpVerification,  # noqa: F401
        ReturnPolicy,  # noqa: F401
        ReturnRequest,
        Review,
        SmsLog,  # noqa: F401
    )
    from services.catalog_seed import (
        CATEGORY_ALIASES,
        CATEGORY_SPECS,
        build_full_catalog_products,
        load_verified_catalog_records,
    )

    db.create_all()
    _apply_incremental_migrations()

    raw_catalog = load_verified_catalog_records()
    first_img_by_cat: dict[str, str] = {}
    for rec in raw_catalog:
        c = rec.get("category")
        if c and c not in first_img_by_cat and rec.get("image"):
            first_img_by_cat[c] = rec["image"]

    # Upgrade legacy category rows cleanly to the 25 canonical categories without breaking products
    canonical_names = {s["name"] for s in CATEGORY_SPECS}
    existing_cats = {c.name: c for c in Category.query.all()}
    for old_name, new_name in CATEGORY_ALIASES.items():
        for existing_key, cat_obj in list(existing_cats.items()):
            if existing_key.lower() == old_name.lower() and new_name not in existing_cats:
                cat_obj.name = new_name
                existing_cats[new_name] = existing_cats.pop(existing_key)

    # Remove stale legacy categories that were consolidated (only Category metadata rows, never products)
    for cname, cat_obj in list(existing_cats.items()):
        if cname not in canonical_names:
            db.session.delete(cat_obj)
            existing_cats.pop(cname, None)
    db.session.flush()

    for spec in CATEGORY_SPECS:
        sub_json = json.dumps(spec["subcategories"])
        real_cat_img = first_img_by_cat.get(spec["name"]) or spec["fallback_image"]
        if spec["name"] not in existing_cats:
            db.session.add(
                Category(
                    name=spec["name"],
                    slug=spec["slug"],
                    description=spec["description"],
                    image=real_cat_img,
                    subcategories=sub_json,
                )
            )
        else:
            cat_obj = existing_cats[spec["name"]]
            cat_obj.slug = spec["slug"]
            cat_obj.description = spec["description"]
            cat_obj.image = real_cat_img
            cat_obj.subcategories = sub_json
    db.session.commit()

    # Seed default admin and demo customer if no users exist (preserving all existing users)
    if User.query.count() == 0:
        admin_name = os.getenv("ADMIN_NAME", "Velora Admin")
        admin_email = os.getenv("ADMIN_EMAIL", "admin@velora.com").lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "Admin@Velora2026")

        admin = User(
            name=admin_name,
            email=admin_email,
            role="admin",
            phone="+919876500000",
            mobile_number="+919876500000",
            is_mobile_verified=True,
            is_active=True,
            loyalty_points=500,
        )
        admin.set_password(admin_password)
        db.session.add(admin)

        demo_customer = User(
            name="Aarav Mehta",
            email="customer@velora.com",
            role="customer",
            phone="+919876500001",
            mobile_number="+919876500001",
            is_mobile_verified=True,
            sms_opt_in=True,
            is_active=True,
            loyalty_points=250,
        )
        demo_customer.set_password("Customer@2026")
        db.session.add(demo_customer)
        db.session.commit()
    else:
        # Ensure existing seeded demo accounts keep valid Indian mobile numbers if unset
        adm = User.query.filter_by(role="admin").first()
        if adm and not adm.mobile_number:
            adm.mobile_number = "+919876500000"
            adm.phone = adm.phone or "+919876500000"
            adm.is_mobile_verified = True
            adm.is_active = True
        cust = User.query.filter_by(email="customer@velora.com").first()
        if cust and not cust.mobile_number:
            cust.mobile_number = "+919876500001"
            cust.phone = "+919876500001"
            cust.is_mobile_verified = True
            cust.is_active = True
        db.session.commit()

    flash_end = datetime.now(timezone.utc) + timedelta(hours=48)

    # Pull two dedicated real photos from Home & Kitchen so flagship #6 & #7 have genuine photos
    hk_photos = [r["image"] for r in raw_catalog if r.get("category") == "Home & Kitchen"]
    lamp_real_img = hk_photos[0] if len(hk_photos) > 0 else "/static/images/prod-throw.jpg"
    vase_real_img = hk_photos[1] if len(hk_photos) > 1 else "/static/images/prod-candle.jpg"

    # Seed original flagship products in base INR pricing (preserving IDs 1..12) + full 25-category catalog
    flagship_products = [
        {
            "name": "Velora Studio ANC Wireless Headphones",
            "description": (
                "Custom 40mm dynamic drivers, adaptive hybrid active noise cancellation, "
                "38-hour battery life, and anodized aluminum earcups wrapped in breathable lambskin."
            ),
            "price": 19999.00,
            "original_price": 24999.00,
            "image": "/static/images/prod-headphones.jpg",
            "gallery_images": json.dumps([
                "/static/images/prod-headphones.jpg",
                "/static/images/prod-speaker.jpg",
                "/static/images/prod-smartwatch.jpg",
            ]),
            "category": "Electronics",
            "subcategory": "Headphones & Audio",
            "variants": json.dumps({"colors": ["Midnight Navy", "Warm Silver", "Matte Charcoal"], "sizes": ["Standard"]}),
            "stock": 24,
            "rating": 4.9,
            "review_count": 142,
            "is_featured": True,
            "is_new_arrival": False,
            "is_best_seller": True,
            "is_flash_sale": True,
            "flash_sale_price": 15999.00,
            "flash_sale_ends_at": flash_end,
        },
        {
            "name": "Chrono Titanium Smartwatch",
            "description": (
                "Grade-5 brushed titanium bezel, sapphire crystal OLED display, continuous biometric "
                "telemetry, and a midnight navy fluoroelastomer strap built for effortless all-day wear."
            ),
            "price": 24999.00,
            "original_price": 28999.00,
            "image": "/static/images/prod-smartwatch.jpg",
            "gallery_images": json.dumps([
                "/static/images/prod-smartwatch.jpg",
                "/static/images/prod-headphones.jpg",
            ]),
            "category": "Watches",
            "subcategory": "Smart Wearables",
            "variants": json.dumps({"colors": ["Midnight Navy", "Titanium"], "sizes": ["41mm", "45mm"]}),
            "stock": 18,
            "rating": 4.8,
            "review_count": 96,
            "is_featured": True,
            "is_new_arrival": True,
            "is_best_seller": True,
            "is_flash_sale": False,
        },
        {
            "name": "Aura 360 Acoustic Smart Speaker",
            "description": (
                "Room-calibrating omnidirectional sound wrapped in acoustic merino weave and "
                "precision-milled aluminum. Supports lossless AirPlay and multi-room sync."
            ),
            "price": 14499.00,
            "original_price": None,
            "image": "/static/images/prod-speaker.jpg",
            "gallery_images": json.dumps(["/static/images/prod-speaker.jpg", "/static/images/prod-headphones.jpg"]),
            "category": "Electronics",
            "subcategory": "Smart Speakers",
            "variants": json.dumps({"colors": ["Charcoal Weave", "Warm Stone"], "sizes": ["Compact"]}),
            "stock": 30,
            "rating": 4.7,
            "review_count": 64,
            "is_featured": False,
            "is_new_arrival": True,
            "is_best_seller": False,
            "is_flash_sale": True,
            "flash_sale_price": 11999.00,
            "flash_sale_ends_at": flash_end,
        },
        {
            "name": "Tailored Midnight Wool-Blend Blazer",
            "description": (
                "Single-breasted architectural cut crafted from Italian virgin wool blend with "
                "breathable cupro lining, horn buttons, and wrinkle-resistant drape."
            ),
            "price": 11999.00,
            "original_price": 14999.00,
            "image": "/static/images/prod-blazer.jpg",
            "gallery_images": json.dumps(["/static/images/prod-blazer.jpg", "/static/images/prod-tote.jpg"]),
            "category": "Men's Fashion",
            "subcategory": "Blazers",
            "variants": json.dumps({"colors": ["Midnight Navy", "Espresso"], "sizes": ["S", "M", "L", "XL"]}),
            "stock": 15,
            "rating": 4.9,
            "review_count": 83,
            "is_featured": True,
            "is_new_arrival": False,
            "is_best_seller": True,
            "is_flash_sale": False,
        },
        {
            "name": "Atelier Full-Grain Leather Sneakers",
            "description": (
                "Hand-stitched Italian calfskin uppers paired with a cushioned OrthoLite footbed "
                "and minimal tonal Margom rubber cupsole in warm ivory."
            ),
            "price": 8999.00,
            "original_price": None,
            "image": "/static/images/prod-sneakers.jpg",
            "gallery_images": json.dumps(["/static/images/prod-sneakers.jpg", "/static/images/prod-blazer.jpg"]),
            "category": "Shoes & Footwear",
            "subcategory": "Sneakers",
            "variants": json.dumps({"colors": ["Warm Ivory", "Sandstone"], "sizes": ["UK 7", "UK 8", "UK 9", "UK 10"]}),
            "stock": 28,
            "rating": 4.8,
            "review_count": 119,
            "is_featured": True,
            "is_new_arrival": True,
            "is_best_seller": True,
            "is_flash_sale": True,
            "flash_sale_price": 7499.00,
            "flash_sale_ends_at": flash_end,
        },
        {
            "name": "Lumiere Cordless Alabaster Table Lamp",
            "description": (
                "Three-stage touch dimming, 2700K warm architectural glow, matte-black spun aluminum "
                "base, and up to 48 hours of portable ambient illumination."
            ),
            "price": 7499.00,
            "original_price": 8999.00,
            "image": lamp_real_img,
            "gallery_images": json.dumps([lamp_real_img, vase_real_img]),
            "category": "Home & Kitchen",
            "subcategory": "Decor & Lighting",
            "variants": json.dumps({"colors": ["Warm Alabaster", "Smoked Bronze"], "sizes": ["Tabletop"]}),
            "stock": 22,
            "rating": 4.9,
            "review_count": 71,
            "is_featured": True,
            "is_new_arrival": True,
            "is_best_seller": False,
            "is_flash_sale": False,
        },
        {
            "name": "Kyoto Fluted Ceramic Vase Duo",
            "description": (
                "Kiln-fired matte stoneware vessels with subtle vertical fluting. Designed to elevate "
                "dried botanicals or stand alone as minimalist sculptural accents."
            ),
            "price": 3999.00,
            "original_price": None,
            "image": vase_real_img,
            "gallery_images": json.dumps([vase_real_img, "/static/images/prod-candle.jpg"]),
            "category": "Home & Kitchen",
            "subcategory": "Tableware",
            "variants": json.dumps({"colors": ["Matte Ivory", "Clay Peach"], "sizes": ["Set of 2"]}),
            "stock": 40,
            "rating": 4.7,
            "review_count": 52,
            "is_featured": False,
            "is_new_arrival": True,
            "is_best_seller": False,
            "is_flash_sale": False,
        },
        {
            "name": "Nordic Organic Waffle Throw Blanket",
            "description": (
                "GOTS-certified long-staple organic cotton loomed in a deep honeycomb weave. "
                "Pre-washed for cloud-soft texture in deep navy and cream."
            ),
            "price": 4999.00,
            "original_price": 6499.00,
            "image": "/static/images/prod-throw.jpg",
            "gallery_images": json.dumps(["/static/images/prod-throw.jpg", lamp_real_img]),
            "category": "Home & Kitchen",
            "subcategory": "Home Linens",
            "variants": json.dumps({"colors": ["Navy & Cream", "Warm Coral"], "sizes": ["Throw (50x70 in)"]}),
            "stock": 35,
            "rating": 4.8,
            "review_count": 88,
            "is_featured": False,
            "is_new_arrival": False,
            "is_best_seller": True,
            "is_flash_sale": False,
        },
        {
            "name": "Solstice Pebble-Leather Everyday Tote",
            "description": (
                "Vegetable-tanned full-grain pebble leather structured tote featuring a padded 14-inch "
                "laptop sleeve, magnetic brass closure, and detachable crossbody strap."
            ),
            "price": 9999.00,
            "original_price": 12499.00,
            "image": "/static/images/prod-tote.jpg",
            "gallery_images": json.dumps(["/static/images/prod-tote.jpg", "/static/images/prod-sunglasses.jpg"]),
            "category": "Travel Accessories",
            "subcategory": "Totes & Duffels",
            "variants": json.dumps({"colors": ["Cognac", "Espresso"], "sizes": ["14-inch"]}),
            "stock": 19,
            "rating": 4.9,
            "review_count": 107,
            "is_featured": True,
            "is_new_arrival": False,
            "is_best_seller": True,
            "is_flash_sale": True,
            "flash_sale_price": 8499.00,
            "flash_sale_ends_at": flash_end,
        },
        {
            "name": "Riviera Acetate & Titanium Sunglasses",
            "description": (
                "Hand-polished Mazzucchelli tortoiseshell frames with polarized UV400 CR-39 lenses "
                "and lightweight brushed-gold titanium nose bridge."
            ),
            "price": 6499.00,
            "original_price": None,
            "image": "/static/images/prod-sunglasses.jpg",
            "gallery_images": json.dumps(["/static/images/prod-sunglasses.jpg", "/static/images/prod-tote.jpg"]),
            "category": "Fashion",
            "subcategory": "Sunglasses",
            "variants": json.dumps({"colors": ["Tortoiseshell Gold", "Classic Amber"], "sizes": ["Medium"]}),
            "stock": 26,
            "rating": 4.7,
            "review_count": 49,
            "is_featured": False,
            "is_new_arrival": True,
            "is_best_seller": False,
            "is_flash_sale": False,
        },
        {
            "name": "Botanical Renewal Hyaluronic Serum",
            "description": (
                "Multi-molecular hyaluronic acid infused with cold-pressed squalane and niacinamide "
                "in UV-shielded frosted glass for visibly luminous, hydrated skin."
            ),
            "price": 2499.00,
            "original_price": 2999.00,
            "image": "/static/images/prod-serum.jpg",
            "gallery_images": json.dumps(["/static/images/prod-serum.jpg", "/static/images/prod-candle.jpg"]),
            "category": "Beauty & Personal Care",
            "subcategory": "Skincare",
            "variants": json.dumps({"colors": ["Botanical Gold"], "sizes": ["30 ml", "50 ml"]}),
            "stock": 45,
            "rating": 4.9,
            "review_count": 134,
            "is_featured": True,
            "is_new_arrival": True,
            "is_best_seller": True,
            "is_flash_sale": False,
        },
        {
            "name": "Cedar & Bergamot Atelier Candle",
            "description": (
                "Small-batch coconut-soy wax blend hand-poured into smoked amber glass with notes of "
                "Atlas cedarwood, Sicilian bergamot, and white vetiver. 60-hour clean burn."
            ),
            "price": 1799.00,
            "original_price": None,
            "image": "/static/images/prod-candle.jpg",
            "gallery_images": json.dumps(["/static/images/prod-candle.jpg", "/static/images/prod-serum.jpg"]),
            "category": "Beauty & Personal Care",
            "subcategory": "Fragrances",
            "variants": json.dumps({"colors": ["Smoked Amber"], "sizes": ["220g", "380g"]}),
            "stock": 50,
            "rating": 4.8,
            "review_count": 61,
            "is_featured": True,
            "is_new_arrival": False,
            "is_best_seller": False,
            "is_flash_sale": False,
        },
    ]

    used_images: set[str] = {lamp_real_img, vase_real_img}
    existing_by_name = {p.name: p for p in Product.query.all()}
    to_insert: list[Product] = []

    # 1. Upsert flagship 1..12 products cleanly in-place (with honest ratings & brand metadata)
    for idx_f, item in enumerate(flagship_products):
        used_images.add(item["image"])
        item_copy = dict(item)
        item_copy.setdefault("brand", "VELORA Studio")
        item_copy.setdefault("manufacturer", "VELORA Design House")
        item_copy.setdefault("sku", f"VLR-FLG-{idx_f + 1:02d}")
        item_copy.setdefault("data_source", "VELORA Studio")
        # Only flagship #1 starts with genuine DB customer reviews; others start unrated until reviewed
        if idx_f > 0:
            item_copy["rating"] = None
            item_copy["review_count"] = 0
            item_copy["is_rating_verified"] = False
        else:
            item_copy["rating"] = 5.0
            item_copy["review_count"] = 2
            item_copy["is_rating_verified"] = True

        existing = existing_by_name.get(item_copy["name"])
        if existing:
            if not existing.data_source or not existing.brand or float(existing.price) < 500 or existing.image.endswith(".svg") or existing.category not in canonical_names:
                for k, v in item_copy.items():
                    setattr(existing, k, v)
        else:
            to_insert.append(Product(**item_copy))

    # 2. Load genuine API-verified real-brand products & replace any legacy non-verified rows in-place
    catalog_records = [
        rec for rec in build_full_catalog_products(existing_names=set())
        if rec["image"] not in used_images and rec["name"] not in {f["name"] for f in flagship_products}
    ]

    flagship_names = {f["name"] for f in flagship_products}
    legacy_rows = [
        p for p in Product.query.order_by(Product.id.asc()).all()
        if p.name not in flagship_names and (
            not p.data_source
            or not p.brand
            or p.image.startswith("/static/images/")
            or "staticflickr.com" in p.image
        )
    ]

    pending_reviews_by_name: dict[str, list[dict]] = {}
    rec_idx = 0
    for row in legacy_rows:
        if rec_idx >= len(catalog_records):
            break
        rec = dict(catalog_records[rec_idx])
        rec_idx += 1
        revs = rec.pop("_reviews", [])
        while rec["name"] in existing_by_name and existing_by_name[rec["name"]].id != row.id and rec_idx < len(catalog_records):
            rec = dict(catalog_records[rec_idx])
            rec_idx += 1
            revs = rec.pop("_reviews", [])
        for k, v in rec.items():
            setattr(row, k, v)
        existing_by_name[row.name] = row
        if revs:
            pending_reviews_by_name[row.name] = revs

    current_names = {f["name"] for f in flagship_products} | {p.name for p in Product.query.all()}
    for raw_rec in catalog_records[rec_idx:]:
        rec = dict(raw_rec)
        revs = rec.pop("_reviews", [])
        if rec["name"] not in current_names:
            current_names.add(rec["name"])
            to_insert.append(Product(**rec))
            if revs:
                pending_reviews_by_name[rec["name"]] = revs

    if to_insert:
        db.session.add_all(to_insert)
    db.session.commit()

    # 3. Synchronize Brand, ProductImage, and ProductVariant tables cleanly
    all_prods = Product.query.all()
    brand_counts: dict[str, int] = {}
    brand_sample_img: dict[str, str] = {}
    brand_mfg: dict[str, str] = {}
    for p in all_prods:
        b = (p.brand or "VELORA").strip()
        brand_counts[b] = brand_counts.get(b, 0) + 1
        brand_sample_img.setdefault(b, p.image)
        brand_mfg.setdefault(b, p.manufacturer or b)

    def _brand_norm(val: str) -> str:
        folded = unicodedata.normalize("NFKD", val or "VELORA").encode("ascii", "ignore").decode("ascii")
        return " ".join(folded.strip().lower().split()) or "velora"

    top_brands = {b for b, _ in sorted(brand_counts.items(), key=lambda x: (-x[1], x[0]))[:12]}
    existing_brands = {_brand_norm(br.name): br for br in Brand.query.all()}
    used_slugs = {br.slug for br in existing_brands.values()}

    for b_name in brand_counts:
        low = _brand_norm(b_name)
        if low not in existing_brands:
            base_slug = "-".join("".join(ch if ch.isalnum() else " " for ch in low).split()) or "brand"
            slug = base_slug
            suffix = 2
            while slug in used_slugs:
                slug = f"{base_slug}-{suffix}"
                suffix += 1
            used_slugs.add(slug)
            br = Brand(
                name=b_name,
                slug=slug,
                logo_url=brand_sample_img.get(b_name),
                manufacturer=brand_mfg.get(b_name),
                is_featured=(b_name in top_brands),
            )
            db.session.add(br)
            existing_brands[low] = br
        else:
            existing_brands[low].is_featured = b_name in top_brands
    db.session.flush()

    for p in all_prods:
        b_key = _brand_norm(p.brand or "VELORA")
        if b_key in existing_brands:
            p.brand_id = existing_brands[b_key].id
    db.session.commit()

    existing_img_pids = {row[0] for row in db.session.query(ProductImage.product_id).distinct().all()}
    img_rows = []
    for p in all_prods:
        if p.id in existing_img_pids:
            continue
        for idx_g, g_url in enumerate(p.get_gallery()):
            img_rows.append(
                ProductImage(
                    product_id=p.id,
                    image_url=g_url,
                    alt_text=p.name[:160],
                    sort_order=idx_g,
                    is_primary=(idx_g == 0),
                )
            )
    if img_rows:
        db.session.add_all(img_rows)
        db.session.commit()

    existing_var_pids = {row[0] for row in db.session.query(ProductVariant.product_id).distinct().all()}
    var_rows = []
    for p in all_prods:
        if p.id in existing_var_pids:
            continue
        v_dict = p.get_variants()
        first_color = (v_dict.get("colors") or ["Signature"])[0]
        first_size = (v_dict.get("sizes") or ["Standard"])[0]
        first_model = (v_dict.get("models") or [""])[0]
        var_rows.append(
            ProductVariant(
                product_id=p.id,
                sku=p.sku or f"VLR-{p.id:05d}",
                variant_name=f"{first_color} / {first_size}".strip(" /"),
                color=first_color,
                size=first_size,
                model=first_model,
                price_delta=0,
                stock=p.stock,
                image_url=p.image,
            )
        )
    if var_rows:
        db.session.add_all(var_rows)
        db.session.commit()

    if pending_reviews_by_name:
        prod_map = {p.name: p for p in all_prods}
        existing_rev_pids = {row[0] for row in db.session.query(Review.product_id).distinct().all()}
        new_revs = []
        for pname, rlist in pending_reviews_by_name.items():
            pobj = prod_map.get(pname)
            if not pobj or pobj.id in existing_rev_pids:
                continue
            for rv in rlist:
                if rv.get("comment"):
                    new_revs.append(
                        Review(
                            product_id=pobj.id,
                            reviewer_name=rv["reviewer_name"][:120],
                            rating=min(5, max(1, int(rv["rating"]))),
                            title=rv["title"][:160],
                            comment=rv["comment"],
                            is_approved=True,
                        )
                    )
        if new_revs:
            db.session.add_all(new_revs)
            db.session.commit()

    # Ensure promo coupons & demo gift card exist with Indian Rupee thresholds
    default_coupons = [
        {
            "code": "VELORA10",
            "description": "10% off your order (up to ₹1,500 savings)",
            "discount_type": "percent",
            "discount_value": 10,
            "min_order_amount": 499,
            "max_discount": 1500,
        },
        {
            "code": "WELCOME20",
            "description": "₹200 instant discount on orders over ₹999",
            "discount_type": "fixed",
            "discount_value": 200,
            "min_order_amount": 999,
            "max_discount": 200,
        },
        {
            "code": "FLASH15",
            "description": "15% extra savings on orders ₹1,499+",
            "discount_type": "percent",
            "discount_value": 15,
            "min_order_amount": 1499,
            "max_discount": 2500,
        },
    ]
    existing_coupons = {c.code: c for c in Coupon.query.all()}
    for cdata in default_coupons:
        cobj = existing_coupons.get(cdata["code"])
        if not cobj:
            db.session.add(
                Coupon(
                    code=cdata["code"],
                    description=cdata["description"],
                    discount_type=cdata["discount_type"],
                    discount_value=cdata["discount_value"],
                    min_order_amount=cdata["min_order_amount"],
                    max_discount=cdata["max_discount"],
                    is_active=True,
                    expires_at=datetime.now(timezone.utc) + timedelta(days=90),
                )
            )
        elif float(cobj.min_order_amount or 0) <= 200:
            cobj.description = cdata["description"]
            cobj.discount_value = cdata["discount_value"]
            cobj.min_order_amount = cdata["min_order_amount"]
            cobj.max_discount = cdata["max_discount"]
    db.session.commit()

    # Seed Demo Gift Card (₹2,500 INR)
    demo_gc = GiftCard.query.filter_by(code="VLR-GIFT-50").first()
    if not demo_gc and GiftCard.query.count() == 0:
        db.session.add(
            GiftCard(
                code="VLR-GIFT-50",
                initial_balance=2500.00,
                balance=2500.00,
                recipient_email="customer@velora.com",
                message="Welcome gift from VELORA — enjoy ₹2,500 toward your next order!",
                is_active=True,
            )
        )
        db.session.commit()
    elif demo_gc and float(demo_gc.balance) <= 100:
        demo_gc.initial_balance = 2500.00
        demo_gc.balance = 2500.00
        demo_gc.message = "Welcome gift from VELORA — enjoy ₹2,500 toward your next order!"
        db.session.commit()

    # Seed initial reviews, saved address & welcome notification for demo customer
    demo_cust = User.query.filter_by(email="customer@velora.com").first()
    first_prod = Product.query.first()
    if demo_cust and Address.query.filter_by(user_id=demo_cust.id).count() == 0:
        db.session.add(
            Address(
                user_id=demo_cust.id,
                label="Home",
                full_name=demo_cust.name,
                phone="+1 555 234 5678",
                street_address="420 Mercer Street, Apt 5B",
                city="New York",
                postal_code="10013",
                is_default=True,
            )
        )
        db.session.add(
            Notification(
                user_id=demo_cust.id,
                title="Welcome to VELORA Rewards!",
                message="You have 250 loyalty points and demo gift card VLR-GIFT-50 ready to use.",
                link="/gift-cards",
                is_read=False,
            )
        )
        db.session.commit()

    if first_prod and Review.query.count() == 0:
        sample_reviews = [
            Review(
                product_id=first_prod.id,
                user_id=demo_cust.id if demo_cust else None,
                reviewer_name="Aarav Mehta",
                rating=5,
                title="Studio-grade clarity and all-day comfort",
                comment="The noise cancellation is remarkably crisp during travel, and the lambskin earcups feel weightless.",
                is_approved=True,
            ),
            Review(
                product_id=first_prod.id,
                reviewer_name="Nandini Rao",
                rating=5,
                title="Worth every rupee",
                comment="Battery easily lasts my entire work week. Packaging also felt genuinely gift-ready.",
                is_approved=True,
            ),
        ]
        for rev in sample_reviews:
            db.session.add(rev)
        db.session.commit()

    from services.notification_service import seed_default_notification_templates

    seed_default_notification_templates()
