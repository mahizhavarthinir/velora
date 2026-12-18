# VELORA — Internship Project Presentation & Live Demo Guide

## 1. Pre-Demo Checklist (30 Seconds)
1. Confirm **MySQL84** Windows Service is running (`Get-Service MySQL84`).
2. Start the Flask server from the project folder:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Open **Google Chrome** at **`http://127.0.0.1:5000`**.

---

## 2. Live Demonstration Script (5–7 Minutes)

### Step 1 — Brand Identity & Homepage (`/`)
- Highlight the **3D VELORA shopping bag logo**, warm coral (`#FF7657`) & cream (`#FFF9F2`) aesthetic, hero banner, **Flash Sales** live countdown timer, and **Shop by Category**.
- Hover over **Categories** in the header to demonstrate the **Mega Menu** with subcategories and all **25 departments**.

### Step 2 — Smart Search, Voice Search & 25-Category Marketplace (`/shop`)
- Click the **Search** icon, type `"Head"`, and show live **Autocomplete** suggestions (plus point out the **Voice Search** microphone button).
- Open **`/shop`** to showcase:
  - **25 Major Categories** in the searchable, scrollable department sidebar with live product counts (**680 unique products** in MySQL `velora_db`).
  - **25 products per page** across **28 working pages** (`First`, `Previous`, windowed page numbers, `Next`, `Last`).
  - Click **Mobiles**, switch **Sort** to **Price: Low to High**, and navigate pages — point out that filters and sort stay preserved in URL & SQL queries.

### Step 3 — Product Details, Gallery, Variants & PIN Check (`/product/1`)
- Open a product page to demonstrate **hover image zoom**, **Color & Size variant chips**, live stock badge, **PIN Code Delivery Checker** (test `560002`), **Wishlist** save, **Compare** bar, **Frequently Bought Together**, and **Customer Reviews**.

### Step 4 — Cart, Coupons & Demo Checkout (`/cart` → `/checkout`)
- Sign in as demo customer (`customer@velora.com` / `Customer@2026`).
- Open `/cart`, adjust quantity (`+` / `-`), watch the **$150 Free Shipping** progress bar update, and apply coupon **`VELORA10`** (10% off).
- Click **Proceed to Checkout**, click a **Saved Address** card, choose a **Delivery Date & Time Slot**, optionally test demo gift card **`VLR-GIFT-50`** or **Loyalty Points**, and click **Place Order**.

### Step 5 — 3D Order Success Celebration, PDF Invoice & Tracking
- Show the dedicated **`/order-success/<id>`** page with the **3D Gift Box opening animation**, **Confetti celebration**, Order ID, Demo Payment status, and Loyalty Points earned.
- Click **Download PDF Invoice** to open the dynamically generated `fpdf2` PDF invoice.
- Open **My Orders** (`/orders`) → click **Track Timeline** (5 stages), and show **Cancel Order** / **Return & Refund** options.

### Step 6 — Admin Dashboard (`/admin`)
- Sign out and log in with your `.env` admin account (`admin@velora.com`).
- Showcase:
  - **Analytics & Overview**: Daily/Weekly/Monthly revenue, 7-day bar chart, Top-Selling Products, Low-Stock Alerts.
  - **Products & Flash Sales**: Add/edit/delete product, inline stock update, Flash Sale toggle.
  - **Coupons, Review Moderation, Returns & Customers**: Live MySQL management across all store operations.

### Step 7 — Mobile & Tablet Responsiveness
- Open Chrome DevTools (`F12` → `Ctrl+Shift+M`), switch to **768×1024** (Tablet) and **375×667** (Mobile), and open the hamburger navigation drawer to show zero horizontal overflow.

---

## 3. Automated Quality Proof
Run the pytest integration suite live if asked by evaluators:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
All **9 integration tests** verify authentication, role-based access, MySQL/ORM relationships, server-side totals, all 28 pagination pages with zero duplicate items, PDF generation, and admin controls.
