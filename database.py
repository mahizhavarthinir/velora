import json
import os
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
    numeric_zero = "DECIMAL(10, 2) NOT NULL DEFAULT 0.00" if dialect == "mysql" else "NUMERIC(10, 2) NOT NULL DEFAULT 0.00"

    column_migrations = {
        "users": [
            ("phone", "VARCHAR(40) NULL"),
            ("loyalty_points", "INT NOT NULL DEFAULT 100"),
        ],
        "categories": [
            ("subcategories", "TEXT NULL"),
        ],
        "products": [
            ("subcategory", "VARCHAR(80) NULL"),
            ("gallery_images", "TEXT NULL"),
            ("variants", "TEXT NULL"),
            ("is_flash_sale", bool_default_false),
            ("flash_sale_price", "DECIMAL(10, 2) NULL" if dialect == "mysql" else "NUMERIC(10, 2) NULL"),
            ("flash_sale_ends_at", "DATETIME NULL"),
        ],
        "cart_items": [
            ("selected_variant", "VARCHAR(120) NULL"),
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
            ("cancellation_reason", "VARCHAR(255) NULL"),
        ],
        "order_items": [
            ("selected_variant", "VARCHAR(120) NULL"),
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


def init_db_and_seed() -> None:
    """Create/upgrade all database tables and seed initial VELORA data if missing."""
    from models.user import User
    from models.product import Category, Product
    from models.order import Order, OrderItem  # noqa: F401
    from models.cart import CartItem  # noqa: F401
    from models.extras import (
        Address,
        Coupon,
        GiftCard,
        Notification,
        Review,
    )

    _apply_incremental_migrations()
    db.create_all()

    # Seed / enrich categories with subcategories
    default_categories = [
        {
            "name": "Electronics",
            "slug": "electronics",
            "description": "Precision-engineered audio, wearables, and connected essentials.",
            "image": "/static/images/prod-headphones.jpg",
            "subcategories": json.dumps(["Headphones & Audio", "Smart Wearables", "Acoustic Speakers"]),
        },
        {
            "name": "Fashion",
            "slug": "fashion",
            "description": "Tailored silhouettes and refined everyday wardrobe staples.",
            "image": "/static/images/prod-blazer.jpg",
            "subcategories": json.dumps(["Outerwear & Tailoring", "Footwear", "Everyday Essentials"]),
        },
        {
            "name": "Home & Living",
            "slug": "home-living",
            "description": "Architectural lighting, ceramics, and tactile textiles for calm spaces.",
            "image": "/static/images/prod-lamp.svg",
            "subcategories": json.dumps(["Architectural Lighting", "Ceramics", "Textiles"]),
        },
        {
            "name": "Accessories",
            "slug": "accessories",
            "description": "Structured leather carryalls, eyewear, and thoughtful finishing touches.",
            "image": "/static/images/prod-tote.jpg",
            "subcategories": json.dumps(["Leather Carryalls", "Eyewear"]),
        },
        {
            "name": "Beauty",
            "slug": "beauty",
            "description": "Clean botanical formulations and elevated daily self-care rituals.",
            "image": "/static/images/prod-serum.jpg",
            "subcategories": json.dumps(["Botanical Skincare", "Home Fragrance"]),
        },
    ]

    if Category.query.count() == 0:
        for cat in default_categories:
            db.session.add(Category(**cat))
        db.session.commit()
    else:
        for cat in default_categories:
            existing_cat = Category.query.filter_by(name=cat["name"]).first()
            if existing_cat and not existing_cat.subcategories:
                existing_cat.subcategories = cat["subcategories"]
        db.session.commit()

    # Seed default admin and demo customer if no users exist
    if User.query.count() == 0:
        admin_name = os.getenv("ADMIN_NAME", "Velora Admin")
        admin_email = os.getenv("ADMIN_EMAIL", "admin@velora.com").lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "Admin@Velora2026")

        admin = User(
            name=admin_name,
            email=admin_email,
            role="admin",
            loyalty_points=500,
        )
        admin.set_password(admin_password)
        db.session.add(admin)

        demo_customer = User(
            name="Aarav Mehta",
            email="customer@velora.com",
            role="customer",
            phone="+1 555 234 5678",
            loyalty_points=250,
        )
        demo_customer.set_password("Customer@2026")
        db.session.add(demo_customer)
        db.session.commit()

    flash_end = datetime.now(timezone.utc) + timedelta(hours=36)

    # Curated catalogue products (30 products across all 5 categories — idempotent by name)
    sample_products = [
            {
                "name": "Velora Studio ANC Wireless Headphones",
                "description": (
                    "Custom 40mm dynamic drivers, adaptive hybrid active noise cancellation, "
                    "38-hour battery life, and anodized aluminum earcups wrapped in breathable lambskin."
                ),
                "price": 249.00,
                "original_price": 299.00,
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
                "flash_sale_price": 199.00,
                "flash_sale_ends_at": flash_end,
            },
            {
                "name": "Chrono Titanium Smartwatch",
                "description": (
                    "Grade-5 brushed titanium bezel, sapphire crystal OLED display, continuous biometric "
                    "telemetry, and a midnight navy fluoroelastomer strap built for effortless all-day wear."
                ),
                "price": 329.00,
                "original_price": 379.00,
                "image": "/static/images/prod-smartwatch.jpg",
                "gallery_images": json.dumps([
                    "/static/images/prod-smartwatch.jpg",
                    "/static/images/prod-headphones.jpg",
                ]),
                "category": "Electronics",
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
                "price": 179.00,
                "original_price": None,
                "image": "/static/images/prod-speaker.jpg",
                "gallery_images": json.dumps(["/static/images/prod-speaker.jpg", "/static/images/prod-lamp.svg"]),
                "category": "Electronics",
                "subcategory": "Acoustic Speakers",
                "variants": json.dumps({"colors": ["Charcoal Weave", "Warm Stone"], "sizes": ["Compact"]}),
                "stock": 30,
                "rating": 4.7,
                "review_count": 64,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": True,
                "flash_sale_price": 149.00,
                "flash_sale_ends_at": flash_end,
            },
            {
                "name": "Pulse Pro Wireless ANC Earbuds",
                "description": "Pocket-sized charging case with spatial audio, dual beamforming mics, and 30 hours of combined playback.",
                "price": 145.00,
                "original_price": 175.00,
                "image": "/static/images/prod-earbuds.svg",
                "gallery_images": json.dumps(["/static/images/prod-earbuds.svg", "/static/images/prod-headphones.jpg"]),
                "category": "Electronics",
                "subcategory": "Headphones & Audio",
                "variants": json.dumps({"colors": ["Charcoal Coral", "Warm Ivory"], "sizes": ["Standard"]}),
                "stock": 36,
                "rating": 4.8,
                "review_count": 88,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "KeyCraft Wireless Mechanical Keyboard",
                "description": "Low-profile aluminum mechanical keyboard with tactile warm-peach switches, tri-mode Bluetooth, and USB-C fast charging.",
                "price": 159.00,
                "original_price": 189.00,
                "image": "/static/images/prod-keyboard.svg",
                "gallery_images": json.dumps(["/static/images/prod-keyboard.svg"]),
                "category": "Electronics",
                "subcategory": "Smart Wearables",
                "variants": json.dumps({"colors": ["Coral Cream", "Graphite"], "sizes": ["75% Compact"]}),
                "stock": 21,
                "rating": 4.9,
                "review_count": 57,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": True,
                "is_flash_sale": False,
            },
            {
                "name": "PaperLite 7-Inch Warm E-Reader",
                "description": "Glare-free 300 PPI E-Ink display with adjustable warm-amber frontlight and weeks-long battery life.",
                "price": 189.00,
                "original_price": None,
                "image": "/static/images/prod-ereader.svg",
                "gallery_images": json.dumps(["/static/images/prod-ereader.svg"]),
                "category": "Electronics",
                "subcategory": "Smart Wearables",
                "variants": json.dumps({"colors": ["Charcoal Matte", "Sandstone"], "sizes": ["32 GB"]}),
                "stock": 17,
                "rating": 4.8,
                "review_count": 44,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Tailored Midnight Wool-Blend Blazer",
                "description": (
                    "Single-breasted architectural cut crafted from Italian virgin wool blend with "
                    "breathable cupro lining, horn buttons, and wrinkle-resistant drape."
                ),
                "price": 215.00,
                "original_price": 260.00,
                "image": "/static/images/prod-blazer.jpg",
                "gallery_images": json.dumps(["/static/images/prod-blazer.jpg", "/static/images/prod-tote.jpg"]),
                "category": "Fashion",
                "subcategory": "Outerwear & Tailoring",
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
                "price": 165.00,
                "original_price": None,
                "image": "/static/images/prod-sneakers.jpg",
                "gallery_images": json.dumps(["/static/images/prod-sneakers.jpg", "/static/images/prod-blazer.jpg"]),
                "category": "Fashion",
                "subcategory": "Footwear",
                "variants": json.dumps({"colors": ["Warm Ivory", "Sandstone"], "sizes": ["UK 7", "UK 8", "UK 9", "UK 10"]}),
                "stock": 28,
                "rating": 4.8,
                "review_count": 119,
                "is_featured": True,
                "is_new_arrival": True,
                "is_best_seller": True,
                "is_flash_sale": True,
                "flash_sale_price": 135.00,
                "flash_sale_ends_at": flash_end,
            },
            {
                "name": "Cashmere Touch Crewneck Sweater",
                "description": "Featherlight combed cotton-cashmere knit with ribbed cuffs and a relaxed modern drape in soft peach.",
                "price": 118.00,
                "original_price": 140.00,
                "image": "/static/images/prod-knitwear.svg",
                "gallery_images": json.dumps(["/static/images/prod-knitwear.svg"]),
                "category": "Fashion",
                "subcategory": "Everyday Essentials",
                "variants": json.dumps({"colors": ["Soft Peach", "Cream", "Charcoal"], "sizes": ["S", "M", "L", "XL"]}),
                "stock": 32,
                "rating": 4.8,
                "review_count": 69,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Pleated Linen-Blend Tailored Trousers",
                "description": "Breathable European flax and viscose tailored trousers with concealed waist tabs and crisp front pleats.",
                "price": 124.00,
                "original_price": None,
                "image": "/static/images/prod-trousers.svg",
                "gallery_images": json.dumps(["/static/images/prod-trousers.svg"]),
                "category": "Fashion",
                "subcategory": "Outerwear & Tailoring",
                "variants": json.dumps({"colors": ["Charcoal", "Sandstone"], "sizes": ["30", "32", "34", "36"]}),
                "stock": 25,
                "rating": 4.7,
                "review_count": 41,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Suede Minimalist Chelsea Boots",
                "description": "Water-repellent Italian suede ankle boots built on a lightweight Blake-stitched crepe sole.",
                "price": 225.00,
                "original_price": 265.00,
                "image": "/static/images/prod-sneakers.jpg",
                "gallery_images": json.dumps(["/static/images/prod-sneakers.jpg"]),
                "category": "Fashion",
                "subcategory": "Footwear",
                "variants": json.dumps({"colors": ["Espresso", "Warm Sand"], "sizes": ["UK 7", "UK 8", "UK 9", "UK 10"]}),
                "stock": 14,
                "rating": 4.9,
                "review_count": 53,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Organic Supima Oversized Tee",
                "description": "260 GSM extra-long-staple Supima cotton tee enzyme-washed for an ultra-smooth handfeel.",
                "price": 46.00,
                "original_price": None,
                "image": "/static/images/prod-knitwear.svg",
                "gallery_images": json.dumps(["/static/images/prod-knitwear.svg"]),
                "category": "Fashion",
                "subcategory": "Everyday Essentials",
                "variants": json.dumps({"colors": ["Warm Cream", "Coral", "Charcoal"], "sizes": ["S", "M", "L", "XL"]}),
                "stock": 60,
                "rating": 4.8,
                "review_count": 112,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": True,
                "is_flash_sale": False,
            },
            {
                "name": "Lumiere Cordless Alabaster Table Lamp",
                "description": (
                    "Three-stage touch dimming, 2700K warm architectural glow, matte-black spun aluminum "
                    "base, and up to 48 hours of portable ambient illumination."
                ),
                "price": 138.00,
                "original_price": 165.00,
                "image": "/static/images/prod-lamp.svg",
                "gallery_images": json.dumps(["/static/images/prod-lamp.svg", "/static/images/prod-vase.svg"]),
                "category": "Home & Living",
                "subcategory": "Architectural Lighting",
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
                "price": 78.00,
                "original_price": None,
                "image": "/static/images/prod-vase.svg",
                "gallery_images": json.dumps(["/static/images/prod-vase.svg", "/static/images/prod-candle.jpg"]),
                "category": "Home & Living",
                "subcategory": "Ceramics",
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
                "price": 94.00,
                "original_price": 115.00,
                "image": "/static/images/prod-throw.jpg",
                "gallery_images": json.dumps(["/static/images/prod-throw.jpg", "/static/images/prod-lamp.svg"]),
                "category": "Home & Living",
                "subcategory": "Textiles",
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
                "name": "Artisan Porcelain Pour-Over Mug Set",
                "description": "Double-glazed matte stoneware mugs with ergonomic coral-accent handles. Dishwasher and microwave safe.",
                "price": 54.00,
                "original_price": 68.00,
                "image": "/static/images/prod-mug.svg",
                "gallery_images": json.dumps(["/static/images/prod-mug.svg"]),
                "category": "Home & Living",
                "subcategory": "Ceramics",
                "variants": json.dumps({"colors": ["Warm Cream & Coral", "Sandstone"], "sizes": ["Set of 2", "Set of 4"]}),
                "stock": 42,
                "rating": 4.9,
                "review_count": 65,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Belgian Washed Linen Cushion Pair",
                "description": "Stonewashed Belgian flax pillow covers with concealed brass zips and plush ethically sourced inserts.",
                "price": 72.00,
                "original_price": None,
                "image": "/static/images/prod-throw.jpg",
                "gallery_images": json.dumps(["/static/images/prod-throw.jpg"]),
                "category": "Home & Living",
                "subcategory": "Textiles",
                "variants": json.dumps({"colors": ["Soft Peach", "Oatmeal"], "sizes": ["20x20 in"]}),
                "stock": 29,
                "rating": 4.7,
                "review_count": 38,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Halo Brass & Opal Wall Sconce",
                "description": "Warm 2700K diffused opal glass sphere mounted on brushed brass for serene bedside or hallway glow.",
                "price": 152.00,
                "original_price": 180.00,
                "image": "/static/images/prod-lamp.svg",
                "gallery_images": json.dumps(["/static/images/prod-lamp.svg"]),
                "category": "Home & Living",
                "subcategory": "Architectural Lighting",
                "variants": json.dumps({"colors": ["Brushed Brass", "Matte Black"], "sizes": ["Standard"]}),
                "stock": 16,
                "rating": 4.8,
                "review_count": 31,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Solstice Pebble-Leather Everyday Tote",
                "description": (
                    "Vegetable-tanned full-grain pebble leather structured tote featuring a padded 14-inch "
                    "laptop sleeve, magnetic brass closure, and detachable crossbody strap."
                ),
                "price": 195.00,
                "original_price": 230.00,
                "image": "/static/images/prod-tote.jpg",
                "gallery_images": json.dumps(["/static/images/prod-tote.jpg", "/static/images/prod-sunglasses.jpg"]),
                "category": "Accessories",
                "subcategory": "Leather Carryalls",
                "variants": json.dumps({"colors": ["Cognac", "Espresso"], "sizes": ["14-inch"]}),
                "stock": 19,
                "rating": 4.9,
                "review_count": 107,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": True,
                "is_flash_sale": True,
                "flash_sale_price": 159.00,
                "flash_sale_ends_at": flash_end,
            },
            {
                "name": "Riviera Acetate & Titanium Sunglasses",
                "description": (
                    "Hand-polished Mazzucchelli tortoiseshell frames with polarized UV400 CR-39 lenses "
                    "and lightweight brushed-gold titanium nose bridge."
                ),
                "price": 128.00,
                "original_price": None,
                "image": "/static/images/prod-sunglasses.jpg",
                "gallery_images": json.dumps(["/static/images/prod-sunglasses.jpg", "/static/images/prod-tote.jpg"]),
                "category": "Accessories",
                "subcategory": "Eyewear",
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
                "name": "Voyager Weatherproof Commuter Backpack",
                "description": "18L recycled ballistic nylon backpack with suspended 16-inch laptop vault and coral anodized hardware.",
                "price": 168.00,
                "original_price": 195.00,
                "image": "/static/images/prod-backpack.svg",
                "gallery_images": json.dumps(["/static/images/prod-backpack.svg"]),
                "category": "Accessories",
                "subcategory": "Leather Carryalls",
                "variants": json.dumps({"colors": ["Warm Coral", "Charcoal"], "sizes": ["18L"]}),
                "stock": 24,
                "rating": 4.9,
                "review_count": 76,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": True,
                "is_flash_sale": False,
            },
            {
                "name": "RFID Slim Full-Grain Cardholder",
                "description": "Hand-burnished slim leather card wallet holding up to 8 cards plus folded bills with RFID shielding.",
                "price": 58.00,
                "original_price": 70.00,
                "image": "/static/images/prod-wallet.svg",
                "gallery_images": json.dumps(["/static/images/prod-wallet.svg"]),
                "category": "Accessories",
                "subcategory": "Leather Carryalls",
                "variants": json.dumps({"colors": ["Charcoal Gold", "Espresso"], "sizes": ["Slim"]}),
                "stock": 48,
                "rating": 4.8,
                "review_count": 94,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": True,
                "is_flash_sale": False,
            },
            {
                "name": "Nordic Blue-Light Titanium Glasses",
                "description": "Featherweight 14g Japanese titanium frames fitted with anti-reflective blue-light filtering lenses.",
                "price": 112.00,
                "original_price": None,
                "image": "/static/images/prod-sunglasses.jpg",
                "gallery_images": json.dumps(["/static/images/prod-sunglasses.jpg"]),
                "category": "Accessories",
                "subcategory": "Eyewear",
                "variants": json.dumps({"colors": ["Brushed Gold", "Matte Black"], "sizes": ["Medium"]}),
                "stock": 31,
                "rating": 4.7,
                "review_count": 42,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Nomad Leather Tech Organizer Folio",
                "description": "Structured zip folio with elastic loops for chargers, cables, SSDs, and Apple Pencil.",
                "price": 84.00,
                "original_price": 98.00,
                "image": "/static/images/prod-wallet.svg",
                "gallery_images": json.dumps(["/static/images/prod-wallet.svg"]),
                "category": "Accessories",
                "subcategory": "Leather Carryalls",
                "variants": json.dumps({"colors": ["Cognac", "Charcoal"], "sizes": ["Compact"]}),
                "stock": 27,
                "rating": 4.8,
                "review_count": 51,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Botanical Renewal Hyaluronic Serum",
                "description": (
                    "Multi-molecular hyaluronic acid infused with cold-pressed squalane and niacinamide "
                    "in UV-shielded frosted glass for visibly luminous, hydrated skin."
                ),
                "price": 68.00,
                "original_price": 82.00,
                "image": "/static/images/prod-serum.jpg",
                "gallery_images": json.dumps(["/static/images/prod-serum.jpg", "/static/images/prod-candle.jpg"]),
                "category": "Beauty",
                "subcategory": "Botanical Skincare",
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
                "price": 48.00,
                "original_price": None,
                "image": "/static/images/prod-candle.jpg",
                "gallery_images": json.dumps(["/static/images/prod-candle.jpg", "/static/images/prod-serum.jpg"]),
                "category": "Beauty",
                "subcategory": "Home Fragrance",
                "variants": json.dumps({"colors": ["Smoked Amber"], "sizes": ["220g", "380g"]}),
                "stock": 50,
                "rating": 4.8,
                "review_count": 61,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Neroli & Rosewater Balancing Mist",
                "description": "Steam-distilled organic neroli blossom and Damascus rosewater facial mist to refresh skin anytime.",
                "price": 38.00,
                "original_price": 45.00,
                "image": "/static/images/prod-mist.svg",
                "gallery_images": json.dumps(["/static/images/prod-mist.svg"]),
                "category": "Beauty",
                "subcategory": "Botanical Skincare",
                "variants": json.dumps({"colors": ["Soft Peach Glass"], "sizes": ["100 ml"]}),
                "stock": 55,
                "rating": 4.8,
                "review_count": 73,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Ceramide Barrier Whipped Moisturizer",
                "description": "Rich yet weightless daily cream fortified with plant ceramides, oat extract, and vitamin E.",
                "price": 56.00,
                "original_price": None,
                "image": "/static/images/prod-cream.svg",
                "gallery_images": json.dumps(["/static/images/prod-cream.svg"]),
                "category": "Beauty",
                "subcategory": "Botanical Skincare",
                "variants": json.dumps({"colors": ["Coral Jar"], "sizes": ["50 ml", "100 ml"]}),
                "stock": 38,
                "rating": 4.9,
                "review_count": 91,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": True,
                "is_flash_sale": False,
            },
            {
                "name": "Sandalwood & Fig Reed Diffuser",
                "description": "Alcohol-free botanical room diffuser blending Mysore sandalwood, wild fig leaf, and warm amber.",
                "price": 62.00,
                "original_price": 75.00,
                "image": "/static/images/prod-candle.jpg",
                "gallery_images": json.dumps(["/static/images/prod-candle.jpg"]),
                "category": "Beauty",
                "subcategory": "Home Fragrance",
                "variants": json.dumps({"colors": ["Amber Vessel"], "sizes": ["200 ml"]}),
                "stock": 34,
                "rating": 4.8,
                "review_count": 47,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
            {
                "name": "Vitamin C Brightening Eye Elixir",
                "description": "Cooling ceramic-tip eye serum with stabilized Kakadu plum vitamin C and caffeine.",
                "price": 44.00,
                "original_price": None,
                "image": "/static/images/prod-serum.jpg",
                "gallery_images": json.dumps(["/static/images/prod-serum.jpg"]),
                "category": "Beauty",
                "subcategory": "Botanical Skincare",
                "variants": json.dumps({"colors": ["Frosted Amber"], "sizes": ["15 ml"]}),
                "stock": 41,
                "rating": 4.7,
                "review_count": 58,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
                "is_flash_sale": False,
            },
    ]

    existing_names = {row[0] for row in db.session.query(Product.name).all()}
    added_any = False
    for item in sample_products:
        if item["name"] not in existing_names:
            db.session.add(Product(**item))
            added_any = True
    if added_any:
        db.session.commit()
    else:
        # Enrich existing products in velora_db that don't yet have gallery/variants/flash-sale metadata
        flash_names = {
            "Velora Studio ANC Wireless Headphones": 199.00,
            "Aura 360 Acoustic Smart Speaker": 149.00,
            "Atelier Full-Grain Leather Sneakers": 135.00,
            "Solstice Pebble-Leather Everyday Tote": 159.00,
        }
        subcat_map = {
            "Electronics": "Headphones & Audio",
            "Fashion": "Everyday Essentials",
            "Home & Living": "Architectural Lighting",
            "Accessories": "Leather Carryalls",
            "Beauty": "Botanical Skincare",
        }
        for p in Product.query.all():
            if not p.subcategory:
                p.subcategory = subcat_map.get(p.category, p.category)
            if not p.gallery_images:
                p.gallery_images = json.dumps([p.image])
            if not p.variants:
                p.variants = json.dumps({"colors": ["Signature", "Warm Ivory"], "sizes": ["Standard"]})
            if p.name in flash_names and not p.is_flash_sale:
                p.is_flash_sale = True
                p.flash_sale_price = flash_names[p.name]
                p.flash_sale_ends_at = flash_end
        db.session.commit()

    # Seed Promo Coupons
    if Coupon.query.count() == 0:
        coupons = [
            Coupon(
                code="VELORA10",
                description="10% off your order (up to $50 savings)",
                discount_type="percent",
                discount_value=10,
                min_order_amount=40,
                max_discount=50,
                is_active=True,
                expires_at=datetime.now(timezone.utc) + timedelta(days=90),
            ),
            Coupon(
                code="WELCOME20",
                description="$20 instant discount on orders over $100",
                discount_type="fixed",
                discount_value=20,
                min_order_amount=100,
                max_discount=20,
                is_active=True,
                expires_at=datetime.now(timezone.utc) + timedelta(days=90),
            ),
            Coupon(
                code="FLASH15",
                description="15% extra savings on orders $150+",
                discount_type="percent",
                discount_value=15,
                min_order_amount=150,
                max_discount=75,
                is_active=True,
                expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            ),
        ]
        for c in coupons:
            db.session.add(c)
        db.session.commit()

    # Seed Demo Gift Card
    if GiftCard.query.count() == 0:
        db.session.add(
            GiftCard(
                code="VLR-GIFT-50",
                initial_balance=50.00,
                balance=50.00,
                recipient_email="customer@velora.com",
                message="Welcome gift from VELORA — enjoy $50 toward your next order!",
                is_active=True,
            )
        )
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
