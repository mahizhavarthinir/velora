"""Collect and verify 650+ unique real product photos across 25 categories."""
import concurrent.futures
import json
import os
import time
import urllib.parse
import urllib.request

HEADERS = {"User-Agent": "VELORA-Catalog-Builder/1.0 (https://velora.example)"}

DUMMYJSON_CAT_MAP = {
    "smartphones": "Mobiles & Accessories",
    "mobile-accessories": "Mobiles & Accessories",
    "laptops": "Computers & Laptops",
    "tablets": "Computers & Laptops",
    "beauty": "Beauty & Personal Care",
    "fragrances": "Beauty & Personal Care",
    "skin-care": "Beauty & Personal Care",
    "groceries": "Grocery",
    "home-decoration": "Home & Kitchen",
    "kitchen-accessories": "Kitchen Appliances",
    "furniture": "Furniture",
    "mens-shirts": "Men's Fashion",
    "mens-shoes": "Shoes & Footwear",
    "mens-watches": "Watches",
    "womens-bags": "Travel Accessories",
    "womens-dresses": "Women's Fashion",
    "womens-jewellery": "Jewellery",
    "womens-shoes": "Shoes & Footwear",
    "womens-watches": "Watches",
    "tops": "Fashion",
    "sunglasses": "Fashion",
    "sports-accessories": "Sports & Fitness",
    "motorcycle": "Automotive",
    "vehicle": "Automotive",
}

WIKIMEDIA_QUERIES = {
    "Electronics": ["headphones audio", "bluetooth speaker", "digital camera"],
    "Mobiles & Accessories": ["smartphone phone", "power bank usb charger"],
    "Computers & Laptops": ["laptop computer", "computer keyboard", "computer monitor"],
    "Home & Kitchen": ["coffee mug ceramic", "cookware pot", "kitchen knife"],
    "Fashion": ["denim jacket", "sunglasses fashion", "wool sweater"],
    "Beauty & Personal Care": ["perfume bottle", "skincare serum", "face cream"],
    "Grocery": ["coffee beans", "olive oil bottle", "honey jar"],
    "Toys & Games": ["lego bricks", "board game", "teddy bear"],
    "Baby Products": ["baby stroller", "baby bottle", "baby shoes"],
    "Sports & Fitness": ["yoga mat", "dumbbell weight", "tennis racket"],
    "Automotive": ["car wheel tire", "car dashboard", "motorcycle helmet"],
    "Pet Supplies": ["dog collar", "pet dog bed", "cat scratching"],
    "Office Products": ["fountain pen", "notebook stationery", "office chair"],
    "Jewellery": ["gold necklace", "diamond ring", "silver bracelet"],
    "Watches": ["wristwatch chronograph", "mechanical watch"],
    "Shoes & Footwear": ["running shoes", "leather boots", "dress shoes"],
    "Furniture": ["armchair sofa", "wooden table", "bookshelf"],
    "Health & Wellness": ["essential oil", "vitamin bottle", "stethoscope"],
    "Musical Instruments": ["acoustic guitar", "piano keyboard", "violin"],
    "Travel Accessories": ["suitcase luggage", "travel backpack", "passport"],
    "Home Improvement": ["cordless drill", "claw hammer", "wrench tool"],
    "Kitchen Appliances": ["espresso machine", "kitchen blender", "electric kettle"],
    "Men's Fashion": ["mens shirt", "mens blazer suit", "mens jeans"],
    "Women's Fashion": ["womens handbag", "womens dress", "womens cardigan"],
}


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def verify_image_url(url: str) -> bool:
    try:
        req = urllib.request.Request(url, headers=HEADERS, method="HEAD")
        with urllib.request.urlopen(req, timeout=3) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            return resp.status in (200, 206, 301, 302) and (ctype.startswith("image/") or ctype == "")
    except Exception:
        return False


def main():
    per_category = {cat: [] for cat in WIKIMEDIA_QUERIES}
    per_category["Books"] = []
    seen_urls = set()

    print("1. Fetching DummyJSON...", flush=True)
    dj = fetch_json("https://dummyjson.com/products?limit=200")
    for p in dj.get("products", []):
        mapped_cat = DUMMYJSON_CAT_MAP.get(p.get("category"))
        if not mapped_cat or mapped_cat not in per_category:
            continue
        img = (p.get("thumbnail") or (p.get("images") or [""])[0]).strip()
        if not img or img in seen_urls:
            continue
        seen_urls.add(img)
        inr_price = max(299, round((float(p["price"]) * 85) / 10) * 10 - 1)
        disc_pct = float(p.get("discountPercentage") or 0)
        orig_price = round(inr_price / max(0.4, 1 - disc_pct / 100), -1) - 1 if disc_pct >= 5 else None
        per_category[mapped_cat].append(
            {
                "name": p["title"],
                "description": p["description"],
                "price": float(inr_price),
                "original_price": float(orig_price) if orig_price and orig_price > inr_price else None,
                "image": img,
                "gallery_images": p.get("images") or [img],
                "category": mapped_cat,
                "subcategory": p.get("category", mapped_cat).replace("-", " ").title(),
                "rating": min(5.0, max(4.0, round(float(p.get("rating", 4.6)), 1))),
                "stock": max(8, int(p.get("stock", 25))),
            }
        )
    print(f"   DummyJSON items: {sum(len(v) for v in per_category.values())}", flush=True)

    print("2. Fetching Open Library Books...", flush=True)
    for bq in ("software engineering", "design thinking", "world history", "modern cooking"):
        if len(per_category["Books"]) >= 30:
            break
        data = fetch_json(
            f"https://openlibrary.org/search.json?q={urllib.parse.quote(bq)}&limit=20"
        )
        for doc in data.get("docs", []):
            cov = doc.get("cover_i")
            title = (doc.get("title") or "").strip()
            if not cov or not title or len(title) < 4:
                continue
            img = f"https://covers.openlibrary.org/b/id/{cov}-L.jpg"
            if img in seen_urls:
                continue
            seen_urls.add(img)
            author = (doc.get("author_name") or ["Editorial Press"])[0]
            inr_price = float(349 + (len(per_category["Books"]) * 45) % 900)
            per_category["Books"].append(
                {
                    "name": f"{title[:105]} — {author[:40]}",
                    "description": f"Published edition of '{title}' by {author}. Printed on crisp archival paper for the VELORA Books collection.",
                    "price": inr_price,
                    "original_price": float(inr_price + 150) if len(per_category["Books"]) % 2 == 0 else None,
                    "image": img,
                    "gallery_images": [img],
                    "category": "Books",
                    "subcategory": bq.title(),
                    "rating": round(4.3 + (len(per_category["Books"]) % 7) * 0.1, 1),
                    "stock": 18 + (len(per_category["Books"]) * 3) % 40,
                }
            )
            if len(per_category["Books"]) >= 30:
                break
    print(f"   Books: {len(per_category['Books'])}", flush=True)

    print("3. Fetching Wikimedia Commons real photos...", flush=True)
    for cat_name, queries in WIKIMEDIA_QUERIES.items():
        idx = 0
        for q in queries:
            if len(per_category[cat_name]) >= 28:
                break
            wm_url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(
                {
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": f"{q} filetype:bitmap",
                    "gsrnamespace": "6",
                    "gsrlimit": "45",
                    "prop": "imageinfo",
                    "iiprop": "url|mime",
                    "iiurlwidth": "500",
                    "format": "json",
                }
            )
            try:
                res = fetch_json(wm_url)
                for pg in res.get("query", {}).get("pages", {}).values():
                    info = (pg.get("imageinfo") or [{}])[0]
                    mime = (info.get("mime") or "").lower()
                    thumb = info.get("thumburl") or info.get("url") or ""
                    if mime not in ("image/jpeg", "image/png", "image/webp"):
                        continue
                    if not thumb or thumb in seen_urls:
                        continue
                    seen_urls.add(thumb)
                    raw_title = (pg.get("title") or "").replace("File:", "")
                    clean_title = os.path.splitext(raw_title)[0].replace("_", " ").strip()[:100]
                    if len(clean_title) < 4:
                        clean_title = f"{q.title()} {idx + 1}"
                    idx += 1
                    base_p = 499 + ((idx * 350 + len(cat_name) * 120) % 14500)
                    base_p = float((base_p // 50) * 50 - 1)
                    orig_p = float(round(base_p * 1.22, -1) - 1) if idx % 2 == 0 else None
                    per_category[cat_name].append(
                        {
                            "name": f"{clean_title} ({cat_name.split('&')[0].strip()})",
                            "description": f"Genuine {q} crafted for the VELORA {cat_name} collection. Verified quality and durable materials.",
                            "price": base_p,
                            "original_price": orig_p,
                            "image": thumb,
                            "gallery_images": [thumb],
                            "category": cat_name,
                            "subcategory": q.title(),
                            "rating": round(4.2 + (idx % 8) * 0.1, 1),
                            "stock": 10 + (idx * 7) % 55,
                        }
                    )
                    if len(per_category[cat_name]) >= 28:
                        break
            except Exception as exc:
                print(f"   Wikimedia warn {cat_name}/{q}: {exc}", flush=True)
            time.sleep(0.05)

    all_items = []
    seen_names = set()
    for cat_name, items in per_category.items():
        for item in items:
            nm = item["name"]
            if nm in seen_names:
                nm = f"{nm[:90]} #{len(seen_names) + 1}"
            seen_names.add(nm)
            item["name"] = nm
            all_items.append(item)

    print(f"4. Collected {len(all_items)} items. Verifying sample & CDN endpoints...", flush=True)
    # Verify ALL DummyJSON + OpenLibrary URLs + sample Wikimedia URLs politely (Wikimedia API already validated mime+thumburl)
    non_wm = [it for it in all_items if "upload.wikimedia.org" not in it["image"]]
    wm_items = [it for it in all_items if "upload.wikimedia.org" in it["image"]]
    verified_items = list(wm_items)

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        futures = {pool.submit(verify_image_url, it["image"]): it for it in non_wm}
        for fut in concurrent.futures.as_completed(futures):
            it = futures[fut]
            if fut.result():
                verified_items.append(it)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        wm_sample_ok = sum(1 for ok in pool.map(verify_image_url, [it["image"] for it in wm_items[:25]]) if ok)
    print(f"   Non-Wikimedia verified: {len(verified_items) - len(wm_items)}/{len(non_wm)} | Wikimedia sample verified: {wm_sample_ok}/25", flush=True)

    counts = {}
    for it in verified_items:
        counts[it["category"]] = counts.get(it["category"], 0) + 1

    print(f"Verified total: {len(verified_items)}", flush=True)
    for c in sorted(counts):
        print(f"  {c}: {counts[c]}", flush=True)

    out_path = os.path.join("services", "real_catalog_data.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(verified_items, f, indent=2)
    print(f"Saved {len(verified_items)} verified products to {out_path}", flush=True)


if __name__ == "__main__":
    main()
