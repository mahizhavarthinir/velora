import os
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt

db = SQLAlchemy()
bcrypt = Bcrypt()


def init_db_and_seed() -> None:
    """Create all database tables and seed initial categories, users, and products if empty."""
    from models.user import User
    from models.product import Category, Product
    from models.order import Order, OrderItem  # noqa: F401
    from models.cart import CartItem  # noqa: F401

    db.create_all()

    # Seed default categories if none exist
    default_categories = [
        {
            "name": "Electronics",
            "slug": "electronics",
            "description": "Precision-engineered audio, wearables, and connected essentials.",
            "image": "/static/images/prod-headphones.jpg",
        },
        {
            "name": "Fashion",
            "slug": "fashion",
            "description": "Tailored silhouettes and refined everyday wardrobe staples.",
            "image": "/static/images/prod-blazer.jpg",
        },
        {
            "name": "Home & Living",
            "slug": "home-living",
            "description": "Architectural lighting, ceramics, and tactile textiles for calm spaces.",
            "image": "/static/images/prod-lamp.svg",
        },
        {
            "name": "Accessories",
            "slug": "accessories",
            "description": "Structured leather carryalls, eyewear, and thoughtful finishing touches.",
            "image": "/static/images/prod-tote.jpg",
        },
        {
            "name": "Beauty",
            "slug": "beauty",
            "description": "Clean botanical formulations and elevated daily self-care rituals.",
            "image": "/static/images/prod-serum.jpg",
        },
    ]

    if Category.query.count() == 0:
        for cat in default_categories:
            db.session.add(Category(**cat))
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
        )
        admin.set_password(admin_password)
        db.session.add(admin)

        demo_customer = User(
            name="Aarav Mehta",
            email="customer@velora.com",
            role="customer",
        )
        demo_customer.set_password("Customer@2026")
        db.session.add(demo_customer)
        db.session.commit()

    # Seed curated catalogue products if none exist
    if Product.query.count() == 0:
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
                "category": "Electronics",
                "stock": 24,
                "rating": 4.9,
                "review_count": 142,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": True,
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
                "category": "Electronics",
                "stock": 18,
                "rating": 4.8,
                "review_count": 96,
                "is_featured": True,
                "is_new_arrival": True,
                "is_best_seller": True,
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
                "category": "Electronics",
                "stock": 30,
                "rating": 4.7,
                "review_count": 64,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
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
                "category": "Fashion",
                "stock": 15,
                "rating": 4.9,
                "review_count": 83,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": True,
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
                "category": "Fashion",
                "stock": 28,
                "rating": 4.8,
                "review_count": 119,
                "is_featured": True,
                "is_new_arrival": True,
                "is_best_seller": True,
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
                "category": "Home & Living",
                "stock": 22,
                "rating": 4.9,
                "review_count": 71,
                "is_featured": True,
                "is_new_arrival": True,
                "is_best_seller": False,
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
                "category": "Home & Living",
                "stock": 40,
                "rating": 4.7,
                "review_count": 52,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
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
                "category": "Home & Living",
                "stock": 35,
                "rating": 4.8,
                "review_count": 88,
                "is_featured": False,
                "is_new_arrival": False,
                "is_best_seller": True,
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
                "category": "Accessories",
                "stock": 19,
                "rating": 4.9,
                "review_count": 107,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": True,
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
                "category": "Accessories",
                "stock": 26,
                "rating": 4.7,
                "review_count": 49,
                "is_featured": False,
                "is_new_arrival": True,
                "is_best_seller": False,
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
                "category": "Beauty",
                "stock": 45,
                "rating": 4.9,
                "review_count": 134,
                "is_featured": True,
                "is_new_arrival": True,
                "is_best_seller": True,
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
                "category": "Beauty",
                "stock": 50,
                "rating": 4.8,
                "review_count": 61,
                "is_featured": True,
                "is_new_arrival": False,
                "is_best_seller": False,
            },
        ]

        for item in sample_products:
            db.session.add(Product(**item))
        db.session.commit()
