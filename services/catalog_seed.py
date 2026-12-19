"""25 Amazon-style shopping departments and 850+ verified real-photo INR product records."""
import json
import os
from datetime import datetime, timedelta, timezone

_DATA_FILE = os.path.join(os.path.dirname(__file__), "real_catalog_data.json")

CATEGORY_ALIASES = {
    "mobiles": "Mobiles & Accessories",
    "computers": "Computers & Laptops",
    "beauty": "Beauty & Personal Care",
    "toys": "Toys & Games",
    "sports": "Sports & Fitness",
    "shoes": "Shoes & Footwear",
    "accessories": "Travel Accessories",
    "home & living": "Home & Kitchen",
    "audio & music": "Musical Instruments",
    "luggage & bags": "Travel Accessories",
    "tools & hardware": "Home Improvement",
    "garden & outdoor": "Home Improvement",
    "gaming": "Electronics",
}

CATEGORY_SPECS = [
    {
        "name": "Electronics",
        "slug": "electronics",
        "description": "Precision audio headphones, Hi-Fi speakers, mirrorless cameras, and smart home electronics.",
        "fallback_image": "/static/images/prod-headphones.jpg",
        "subcategories": ["Headphones & Audio", "Smart Wearables", "Cameras", "Smart Speakers"],
        "colors": ["Midnight Black", "Warm Silver", "Navy Slate"],
        "sizes": ["Standard", "Pro Edition"],
    },
    {
        "name": "Mobiles & Accessories",
        "slug": "mobiles-accessories",
        "description": "Unlocked 5G smartphones, fast GaN chargers, MagSafe power banks, and TWS earbuds.",
        "fallback_image": "/static/images/prod-mobile.svg",
        "subcategories": ["5G Smartphones", "TWS Earbuds", "Power Banks", "Cases & Chargers"],
        "colors": ["Graphite Black", "Titanium Coral", "Glacier Silver"],
        "sizes": ["128GB", "256GB"],
    },
    {
        "name": "Computers & Laptops",
        "slug": "computers-laptops",
        "description": "Ultrabooks, tablets, 4K monitors, mechanical keyboards, and high-speed SSD storage.",
        "fallback_image": "/static/images/prod-laptop.svg",
        "subcategories": ["Laptops & Ultrabooks", "Tablets", "Monitors", "Keyboards & Mice"],
        "colors": ["Space Grey", "Silver Aluminum"],
        "sizes": ["14-inch", "16-inch"],
    },
    {
        "name": "Home & Kitchen",
        "slug": "home-kitchen",
        "description": "Artisan ceramic mugs, stainless cookware, architectural lamps, and organic home linens.",
        "fallback_image": "/static/images/prod-throw.jpg",
        "subcategories": ["Cookware", "Tableware", "Decor & Lighting", "Home Linens"],
        "colors": ["Warm Ivory", "Terracotta", "Matte Charcoal"],
        "sizes": ["Standard", "Family Set"],
    },
    {
        "name": "Fashion",
        "slug": "fashion",
        "description": "Contemporary denim jackets, knitwear, polarized eyewear, and tailored seasonal layers.",
        "fallback_image": "/static/images/prod-blazer.jpg",
        "subcategories": ["Outerwear", "Knitwear", "Sunglasses", "Everyday Tops"],
        "colors": ["Navy", "Charcoal", "Sandstone"],
        "sizes": ["S", "M", "L", "XL"],
    },
    {
        "name": "Beauty & Personal Care",
        "slug": "beauty-personal-care",
        "description": "Dermatologist-tested serums, fine fragrances, hair care, and luxury cosmetics.",
        "fallback_image": "/static/images/prod-serum.jpg",
        "subcategories": ["Skincare", "Fragrances", "Hair Care", "Makeup"],
        "colors": ["Botanical Ivory", "Rose Amber"],
        "sizes": ["50 ml", "100 ml"],
    },
    {
        "name": "Grocery",
        "slug": "grocery",
        "description": "Single-origin coffee, cold-pressed pantry oils, gourmet honey, and daily kitchen staples.",
        "fallback_image": "/static/images/prod-grocery.svg",
        "subcategories": ["Coffee & Tea", "Pantry Oils", "Dry Fruits & Honey", "Snacks"],
        "colors": ["Original Reserve"],
        "sizes": ["250g", "500g"],
    },
    {
        "name": "Books",
        "slug": "books",
        "description": "Bestselling software engineering, design thinking, history, and culinary hardcover editions.",
        "fallback_image": "/static/images/prod-book.svg",
        "subcategories": ["Technology", "Design", "History", "Cooking & Lifestyle"],
        "colors": ["Hardcover", "Paperback"],
        "sizes": ["Standard Edition"],
    },
    {
        "name": "Toys & Games",
        "slug": "toys-games",
        "description": "Creative building kits, strategy board games, Montessori wood sets, and family puzzles.",
        "fallback_image": "/static/images/prod-toy.svg",
        "subcategories": ["Building Sets", "Board Games", "Educational STEM", "Plush Toys"],
        "colors": ["Multicolor", "Natural Wood"],
        "sizes": ["Standard Box"],
    },
    {
        "name": "Baby Products",
        "slug": "baby-products",
        "description": "Organic muslin swaddles, gentle baby care, ergonomic strollers, and feeding essentials.",
        "fallback_image": "/static/images/prod-cream.svg",
        "subcategories": ["Strollers & Gear", "Feeding", "Baby Care", "Clothing & Swaddles"],
        "colors": ["Soft Cloud", "Peach Blossom"],
        "sizes": ["0-6M", "6-18M"],
    },
    {
        "name": "Sports & Fitness",
        "slug": "sports-fitness",
        "description": "Cork yoga mats, hex dumbbells, rackets, cycling helmets, and endurance gear.",
        "fallback_image": "/static/images/prod-sports.svg",
        "subcategories": ["Yoga & Recovery", "Strength Training", "Racket Sports", "Cycling"],
        "colors": ["Coral Dusk", "Obsidian Black"],
        "sizes": ["Standard"],
    },
    {
        "name": "Automotive",
        "slug": "automotive",
        "description": "Dual 4K dashcams, cordless tire inflators, touring helmets, and ceramic car care.",
        "fallback_image": "/static/images/prod-tools.svg",
        "subcategories": ["Car Electronics", "Car Care", "Helmets & Riding", "Emergency Tools"],
        "colors": ["Carbon Black", "Matte Steel"],
        "sizes": ["Universal"],
    },
    {
        "name": "Pet Supplies",
        "slug": "pet-supplies",
        "description": "Orthopedic pet beds, nutritious treats, braided leashes, and interactive cat towers.",
        "fallback_image": "/static/images/prod-pet.svg",
        "subcategories": ["Dog Nutrition", "Cat Care", "Beds & Crates", "Walk & Play"],
        "colors": ["Heather Grey", "Warm Caramel"],
        "sizes": ["Medium", "Large"],
    },
    {
        "name": "Office Products",
        "slug": "office-products",
        "description": "Machined fountain pens, dotted journals, LED desk lamps, and ergonomic desk organizers.",
        "fallback_image": "/static/images/prod-keyboard.svg",
        "subcategories": ["Notebooks", "Writing Instruments", "Desk Lighting", "Ergonomics"],
        "colors": ["Espresso", "Slate Black"],
        "sizes": ["Standard"],
    },
    {
        "name": "Jewellery",
        "slug": "jewellery",
        "description": "18k gold vermeil necklaces, pearl drops, solitaire bands, and heirloom silver bracelets.",
        "fallback_image": "/static/images/prod-jewellery.svg",
        "subcategories": ["Necklaces", "Rings", "Earrings", "Bracelets"],
        "colors": ["18k Gold Vermeil", "Sterling Silver"],
        "sizes": ["Free Size", "16 inch"],
    },
    {
        "name": "Watches",
        "slug": "watches",
        "description": "Sapphire automatic watches, chronographs, Bauhaus dress dials, and steel bracelets.",
        "fallback_image": "/static/images/prod-watch.svg",
        "subcategories": ["Automatic", "Chronographs", "Minimalist Dress", "Heritage Straps"],
        "colors": ["Sunburst Navy", "Brushed Silver"],
        "sizes": ["40mm", "42mm"],
    },
    {
        "name": "Shoes & Footwear",
        "slug": "shoes-footwear",
        "description": "Full-grain leather sneakers, cushioned runners, suede Chelsea boots, and penny loafers.",
        "fallback_image": "/static/images/prod-sneakers.jpg",
        "subcategories": ["Sneakers", "Running Shoes", "Boots", "Loafers"],
        "colors": ["Chalk White", "Espresso Brown", "Obsidian"],
        "sizes": ["UK 7", "UK 8", "UK 9", "UK 10"],
    },
    {
        "name": "Furniture",
        "slug": "furniture",
        "description": "Boucle lounge armchairs, solid oak dining tables, bookshelves, and minimalist work desks.",
        "fallback_image": "/static/images/prod-lamp.svg",
        "subcategories": ["Living Room", "Dining Tables", "Study Desks", "Storage"],
        "colors": ["Natural Oak", "Warm Ivory", "Walnut"],
        "sizes": ["Standard"],
    },
    {
        "name": "Health & Wellness",
        "slug": "health-wellness",
        "description": "Percussion massagers, aroma diffusers, organic herbal infusions, and smart health monitors.",
        "fallback_image": "/static/images/prod-mist.svg",
        "subcategories": ["Massage & Recovery", "Aromatherapy", "Supplements", "Health Monitors"],
        "colors": ["Sage White", "Warm Coral"],
        "sizes": ["Standard"],
    },
    {
        "name": "Musical Instruments",
        "slug": "musical-instruments",
        "description": "Spruce acoustic guitars, weighted 61-key pianos, concert ukuleles, and classic violins.",
        "fallback_image": "/static/images/prod-speaker.jpg",
        "subcategories": ["Guitars", "Keyboards", "Ukuleles", "Strings & Percussion"],
        "colors": ["Sunburst", "Natural Spruce"],
        "sizes": ["Full Size"],
    },
    {
        "name": "Travel Accessories",
        "slug": "travel-accessories",
        "description": "Polycarbonate cabin spinners, waterproof backpacks, full-grain totes, and passport wallets.",
        "fallback_image": "/static/images/prod-tote.jpg",
        "subcategories": ["Luggage", "Backpacks", "Totes & Duffels", "Travel Wallets"],
        "colors": ["Deep Navy", "Saddle Tan", "Stone"],
        "sizes": ["Cabin 20\"", "Standard"],
    },
    {
        "name": "Home Improvement",
        "slug": "home-improvement",
        "description": "Brushless cordless drills, chrome-vanadium wrench sets, laser meters, and tool chests.",
        "fallback_image": "/static/images/prod-tools.svg",
        "subcategories": ["Power Tools", "Hand Tools", "Painting Supplies", "Storage Boxes"],
        "colors": ["Industrial Orange", "Matte Steel"],
        "sizes": ["Standard Kit"],
    },
    {
        "name": "Kitchen Appliances",
        "slug": "kitchen-appliances",
        "description": "15-bar espresso machines, high-speed blenders, gooseneck kettles, and 5L air fryers.",
        "fallback_image": "/static/images/prod-kitchen.svg",
        "subcategories": ["Espresso & Coffee", "Blenders & Mixers", "Kettles", "Air Fryers"],
        "colors": ["Brushed Steel", "Matte Cream"],
        "sizes": ["Standard 230V"],
    },
    {
        "name": "Men's Fashion",
        "slug": "mens-fashion",
        "description": "Oxford button-down shirts, tailored wool-blend blazers, pique polos, and selvedge denim.",
        "fallback_image": "/static/images/prod-blazer.jpg",
        "subcategories": ["Shirts", "Blazers", "Polos", "Denim & Trousers"],
        "colors": ["Midnight Navy", "Ivory", "Slate"],
        "sizes": ["S", "M", "L", "XL"],
    },
    {
        "name": "Women's Fashion",
        "slug": "womens-fashion",
        "description": "Linen wrap dresses, satin pleated skirts, silk blouses, and cashmere-touch outerwear.",
        "fallback_image": "/static/images/prod-knitwear.svg",
        "subcategories": ["Dresses", "Outerwear", "Tops & Blouses", "Skirts"],
        "colors": ["Warm Rose", "Cream", "Midnight"],
        "sizes": ["XS", "S", "M", "L"],
    },
]


def load_verified_catalog_records() -> list[dict]:
    """Load pre-verified HTTP-200 real product catalog records (INR base pricing)."""
    if not os.path.exists(_DATA_FILE):
        return []
    with open(_DATA_FILE, encoding="utf-8") as fh:
        raw = json.load(fh)
    return raw if isinstance(raw, list) else []


def build_full_catalog_products(existing_names: set[str] | None = None) -> list[dict]:
    """Return enriched product dicts across all 25 categories from verified real-photo data."""
    if existing_names is None:
        existing_names = set()

    spec_by_cat = {s["name"]: s for s in CATEGORY_SPECS}
    cat_index_map = {s["name"]: i for i, s in enumerate(CATEGORY_SPECS)}
    flash_end = datetime.now(timezone.utc) + timedelta(hours=48)
    raw_items = load_verified_catalog_records()
    per_cat_seen: dict[str, int] = {}
    records: list[dict] = []

    for idx, item in enumerate(raw_items):
        name = (item.get("name") or "").strip()
        cat_name = item.get("category") or "Electronics"
        if not name or cat_name not in spec_by_cat:
            continue
        if name in existing_names:
            continue
        existing_names.add(name)

        seq = per_cat_seen.get(cat_name, 0)
        per_cat_seen[cat_name] = seq + 1
        cat_idx = cat_index_map[cat_name]
        spec = spec_by_cat[cat_name]

        price = float(item.get("price") or 999.0)
        orig_price = item.get("original_price")
        is_flash = seq == 0 and cat_idx < 10
        flash_price = round(price * 0.82, 2) if is_flash else None
        gallery = item.get("gallery_images") or [item["image"]]
        item_variants = item.get("variants") or {"colors": spec["colors"], "sizes": spec["sizes"], "models": []}
        item_specs = item.get("specifications") or {"Brand": item.get("brand") or "VELORA"}
        has_verified = bool(item.get("is_rating_verified") and item.get("rating") is not None)

        records.append(
            {
                "name": name[:160],
                "brand": (item.get("brand") or spec["name"].split()[0])[:80],
                "manufacturer": (item.get("manufacturer") or item.get("brand") or "Authorized Brand")[:140],
                "sku": (item.get("sku") or f"VLR-{idx + 1000}")[:60],
                "description": item.get("description") or f"Genuine {cat_name} product.",
                "specifications": json.dumps(item_specs),
                "data_source": (item.get("data_source") or "Verified Catalog API")[:60],
                "price": price,
                "original_price": float(orig_price) if orig_price else None,
                "image": item["image"],
                "gallery_images": json.dumps(gallery[:6]),
                "category": cat_name,
                "subcategory": item.get("subcategory") or spec["subcategories"][seq % len(spec["subcategories"])],
                "variants": json.dumps(item_variants),
                "stock": max(0, int(item.get("stock", 15))),
                "rating": float(item["rating"]) if has_verified else None,
                "review_count": int(item.get("review_count") or 0) if has_verified else 0,
                "is_rating_verified": has_verified,
                "is_featured": seq == 1 and cat_idx < 6,
                "is_new_arrival": seq % 4 == 0,
                "is_best_seller": seq % 5 == 0,
                "is_flash_sale": is_flash,
                "flash_sale_price": flash_price,
                "flash_sale_ends_at": flash_end if is_flash else None,
                "_reviews": item.get("reviews") or [],
            }
        )

    return records
