# VELORA — Full-Stack E-Commerce Web Application

**Discover More. Shop Better.**

VELORA is a full-stack commercial e-commerce platform built for **Thiranex Internship – Task 3** using **HTML5, CSS3, JavaScript (ES6+), Python, Flask, SQLAlchemy ORM, Flask-Bcrypt, and MySQL**.

---

## Key Features

### Customer Storefront
- **Editorial Homepage**: Hero showcase, 5 curated departments (`Electronics`, `Fashion`, `Home & Living`, `Accessories`, `Beauty`), Featured Products, New Arrivals, Best Sellers, Promotional Banner, and Customer Benefits.
- **Live Product Catalogue (`/shop`)**: Search by name/description, filter by category and price range, sort by newest / price low-to-high / price high-to-low / popularity / rating, and paginate cleanly via the Flask REST API.
- **Product Details (`/product/<id>`)**: High-resolution imagery, discount badges, live stock indicators, quantity validation, wishlist saving, and related products.
- **Persistent Shopping Cart (`/cart`)**: Guest session cart automatically merges into MySQL (`cart_items`) upon login or registration; supports live quantity adjustments, item removal, free-shipping threshold tracking ($150+), and stock validation.
- **Demo Checkout & Order Tracking (`/checkout`, `/orders`)**: Shipping form validation, atomic MySQL order creation (`orders` + `order_items`), automatic stock deduction, unique order reference generation (`VLR-YYYY-XXXXXX`), and customer-isolated order tracking with visual fulfillment timelines.
- **Secure Authentication (`/login`, `/register`)**: Bcrypt password hashing, HTTP-only session cookies, duplicate email prevention, and strict role-based access control (`customer` vs `admin`).

### Admin Dashboard (`/admin`)
- **Store Overview**: Live KPIs for Total Products, Total Customers, Total Orders, Total Revenue, Low Stock Alerts, and Recent Orders.
- **Product, Stock & Category Management (`/admin/products`)**: Add, edit, and delete products (with confirmation dialogs), upload product images, update stock inline, and add/remove categories.
- **Order Management (`/admin/orders`)**: Search/filter orders, inspect itemized order details, and update order statuses (`Pending`, `Confirmed`, `Processing`, `Shipped`, `Delivered`, `Cancelled` — cancelling safely restores product stock).
- **Customer Directory (`/admin/customers`)**: View registered customers, order counts, lifetime spend, and per-customer order history.

---

## Technology Stack

- **Frontend**: HTML5, CSS3 (Responsive Grid/Flexbox), Vanilla JavaScript (ES6+), Inter & Manrope typography
- **Backend**: Python 3.11+, Flask, Flask-SQLAlchemy, Flask-Bcrypt
- **Database**: MySQL 8.0+ with PyMySQL driver (`mysql+pymysql://`)
- **Testing**: Pytest

---

## Project Structure

```text
ecommerce-website/
├── app.py                  # Flask app factory, blueprints, context processor, CLI commands
├── config.py               # Environment & MySQL URI configuration
├── database.py             # SQLAlchemy & Bcrypt instances + DB initialization/seeding
├── schema.sql              # MySQL 8.0+ DDL reference script
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template (safe for Git)
├── models/
│   ├── __init__.py
│   ├── user.py             # User model (users table)
│   ├── product.py          # Category & Product models (categories, products tables)
│   ├── order.py            # Order & OrderItem models (orders, order_items tables)
│   └── cart.py             # Persistent CartItem model (cart_items table)
├── routes/
│   ├── auth.py             # Auth pages & /api/register, /api/login, /api/logout, /api/profile
│   ├── products.py         # Storefront pages & /api/products, /api/categories CRUD
│   ├── cart.py             # Cart page & /api/cart endpoints
│   ├── orders.py           # Checkout, tracking pages & /api/orders endpoints
│   └── admin.py            # Admin dashboard pages & /api/admin/* endpoints
├── services/
│   ├── auth_service.py     # Session resolution, @login_required, @admin_required
│   ├── cart_service.py     # Stock-validated cart totals & guest-to-user merge
│   └── order_service.py    # Atomic order placement, stock deduction & cancellation restore
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── shop.html
│   ├── product_details.html
│   ├── cart.html
│   ├── checkout.html
│   ├── orders.html
│   ├── login.html
│   ├── register.html
│   ├── about.html
│   ├── error.html
│   ├── _product_card.html
│   └── admin/
│       ├── base_admin.html
│       ├── dashboard.html
│       ├── products.html
│       ├── orders.html
│       └── customers.html
├── static/
│   ├── css/
│   │   ├── style.css
│   │   └── admin.css
│   ├── js/
│   │   ├── main.js
│   │   ├── cart.js
│   │   ├── products.js
│   │   └── admin.js
│   └── images/
└── tests/
    ├── conftest.py
    └── test_velora.py
```

---

## Installation & Setup

### 1. Clone the Repository
```bash
git clone <your-repo-url>
cd ecommerce-website
```

### 2. Create & Activate Virtual Environment
```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. MySQL Database Setup
Ensure MySQL 8.0+ is running locally, then create the `velora_db` database:

```sql
CREATE DATABASE IF NOT EXISTS velora_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;
```

*(Optional)* You can inspect `schema.sql` for the full relational schema, or let Flask's `init-db` command create all tables and seed initial data automatically.

### 4. Environment Configuration
Copy `.env.example` to `.env` and update your MySQL credentials and secret key:

```powershell
Copy-Item .env.example .env
```

Edit `.env`:
```env
FLASK_ENV=development
FLASK_DEBUG=1
SECRET_KEY=your-long-random-production-secret-key

DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=velora_db
DB_USER=root
DB_PASSWORD=your_mysql_password
```

> **Security Note:** Never commit `.env` or real database passwords/secret keys to GitHub. `.env` is already excluded in `.gitignore`.

### 5. Initialize Database & Seed Sample Data
```bash
flask --app app init-db
```

This creates all tables in MySQL and seeds:
- **5 Categories** (`Electronics`, `Fashion`, `Home & Living`, `Accessories`, `Beauty`)
- **12 Curated Products** with studio imagery
- **Default Accounts** (configurable via `.env`):
  - **Admin**: `admin@velora.com` / `Admin@Velora2026`
  - **Demo Customer**: `customer@velora.com` / `Customer@2026`

### 6. Run the Application
```bash
python app.py
```
Open `http://127.0.0.1:5000` in your browser.

---

## REST API Reference

| Group | Method & Endpoint | Access | Description |
| :--- | :--- | :--- | :--- |
| **Auth** | `POST /api/register` | Public | Register a new customer account |
| | `POST /api/login` | Public | Sign in and start authenticated session |
| | `POST /api/logout` | Public | Clear session |
| | `GET /api/profile` | Auth | Fetch current user profile & order stats |
| **Products** | `GET /api/products` | Public | Search, filter (`category`, `min_price`, `max_price`), sort, paginate |
| | `GET /api/products/<id>` | Public | Fetch product details & related products |
| | `GET /api/categories` | Public | List categories with product counts |
| | `POST /api/products` | Admin | Create new product |
| | `PUT /api/products/<id>` | Admin | Update product or stock |
| | `DELETE /api/products/<id>` | Admin | Delete product |
| **Cart** | `GET /api/cart` | Public | Retrieve cart items, shipping & totals |
| | `POST /api/cart` | Public | Add product with stock validation |
| | `PUT /api/cart/<product_id>` | Public | Update item quantity |
| | `DELETE /api/cart/<product_id>` | Public | Remove item from cart |
| **Orders** | `POST /api/orders` | Auth | Place order, deduct stock, clear cart |
| | `GET /api/orders` | Auth | List authenticated user's orders |
| | `GET /api/orders/<id>` | Owner/Admin | Fetch full order details |
| | `PUT /api/orders/<id>/status` | Admin | Update order status (`Pending`..`Cancelled`) |
| **Admin** | `GET /api/admin/stats` | Admin | Dashboard KPIs, low stock & recent orders |
| | `GET /api/admin/orders` | Admin | Filter & search all store orders |
| | `GET /api/admin/customers` | Admin | List customers with spend metrics |
| | `POST /api/admin/upload` | Admin | Upload product image to `/static/images/uploads/` |

---

## Running Automated Tests

Run the pytest integration suite (uses an isolated in-memory test configuration):

```bash
.\.venv\Scripts\python.exe -m pytest -v
```

Tests verify registration, duplicate email prevention, login/invalid login, search/filter/sort/pagination, guest-to-user cart merge, stock validation, checkout & order isolation, admin CRUD, image upload, status updates with stock restoration, unauthorized access prevention, and responsive asset integrity.

---

## Screenshots

Captured from live Chrome verification at `http://127.0.0.1:5000`:
- [Homepage (Desktop 1440×900)](docs/screenshots/homepage.png)
- [Shop Catalogue — 25 Categories & 28 Pages](docs/screenshots/shop-catalogue.png)
- [Product Details, Variants & Image Zoom](docs/screenshots/product-details.png)
- [Shopping Cart & Coupon Discount](docs/screenshots/shopping-cart.png)
- [3D Gift Box & Confetti Order Success](docs/screenshots/order-success.png)
- [Customer Order Tracking Timeline](docs/screenshots/order-tracking.png)
- [Tablet View (768×1024)](docs/screenshots/tablet-home.png)
- [Mobile View & Drawer (375×667)](docs/screenshots/mobile-home.png)

---

## Deployment Guide

1. Provision a managed MySQL 8.0+ database (e.g., AWS RDS, Railway, or PlanetScale/DigitalOcean Managed MySQL).
2. Set production environment variables (`FLASK_ENV=production`, strong `SECRET_KEY`, `DATABASE_URL` or `DB_*` credentials).
3. Install a production WSGI server such as **Gunicorn** (`gunicorn -w 4 -b 0.0.0.0:8000 "app:create_app('production')"` on Linux) behind Nginx/HTTPS so `SESSION_COOKIE_SECURE=True` works over TLS.
4. Run `flask --app app init-db` once against the production database before serving traffic.
