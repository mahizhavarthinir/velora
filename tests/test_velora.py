import io
import os
from models.order import Order
from models.product import Product
from models.user import User
from database import db


def test_01_customer_registration_and_duplicate_prevention(client):
    # Mismatched passwords rejected
    bad = client.post(
        "/api/register",
        json={
            "name": "Meera Nair",
            "email": "meera@example.com",
            "password": "Password123",
            "confirm_password": "DifferentPassword",
        },
    )
    assert bad.status_code == 400

    # Valid registration always creates customer role even if role='admin' sent
    res = client.post(
        "/api/register",
        json={
            "name": "Meera Nair",
            "email": "meera@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "role": "admin",
        },
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data["user"]["email"] == "meera@example.com"
    assert data["user"]["role"] == "customer"

    # Duplicate email prevented
    dup = client.post(
        "/api/register",
        json={
            "name": "Meera Duplicate",
            "email": "meera@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert dup.status_code == 409


def test_02_and_03_customer_login_invalid_login_and_logout(client):
    # Invalid login
    invalid = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "wrong-password"},
    )
    assert invalid.status_code == 401

    # Valid login
    valid = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "Customer@2026"},
    )
    assert valid.status_code == 200
    assert valid.get_json()["user"]["role"] == "customer"

    # Profile accessible when logged in
    prof = client.get("/api/profile")
    assert prof.status_code == 200
    assert prof.get_json()["user"]["email"] == "customer@velora.com"

    # Logout clears session
    out = client.post("/api/logout")
    assert out.status_code == 200
    assert client.get("/api/profile").status_code == 401


def test_04_05_06_product_listing_search_filter_sort_pagination(client):
    # Page routes render cleanly
    assert client.get("/").status_code == 200
    assert client.get("/shop").status_code == 200
    assert client.get("/about").status_code == 200

    # API list all
    res = client.get("/api/products?per_page=5&page=1")
    assert res.status_code == 200
    payload = res.get_json()
    assert len(payload["products"]) == 5
    assert payload["pagination"]["total"] == 12
    assert payload["pagination"]["has_next"] is True

    # Search by name
    search = client.get("/api/products?search=Headphones")
    assert search.status_code == 200
    items = search.get_json()["products"]
    assert len(items) >= 1
    assert any("Headphones" in p["name"] for p in items)

    # Filter by category & price & sort price_asc
    filtered = client.get(
        "/api/products?category=Electronics&min_price=150&max_price=300&sort=price_asc"
    )
    assert filtered.status_code == 200
    f_items = filtered.get_json()["products"]
    assert len(f_items) >= 1
    assert all(p["category"] == "Electronics" for p in f_items)
    assert all(150 <= p["price"] <= 300 for p in f_items)
    prices = [p["price"] for p in f_items]
    assert prices == sorted(prices)

    # Sort price_desc
    desc_res = client.get("/api/products?sort=price_desc&per_page=12")
    desc_prices = [p["price"] for p in desc_res.get_json()["products"]]
    assert desc_prices == sorted(desc_prices, reverse=True)

    # Product details page & API
    first_id = f_items[0]["id"]
    assert client.get(f"/product/{first_id}").status_code == 200
    detail = client.get(f"/api/products/{first_id}")
    assert detail.status_code == 200
    assert "related_products" in detail.get_json()


def test_07_08_09_19_cart_operations_and_stock_validation(app, customer_client):
    with app.app_context():
        product = Product.query.first()
        pid = product.id
        stock = product.stock

    # Add valid quantity
    add_res = customer_client.post(
        "/api/cart", json={"product_id": pid, "quantity": 2}
    )
    assert add_res.status_code == 200
    assert add_res.get_json()["item_count"] == 2

    # Exceeding stock rejected
    over_res = customer_client.post(
        "/api/cart", json={"product_id": pid, "quantity": stock + 5}
    )
    assert over_res.status_code == 400

    # Update quantity
    upd_res = customer_client.put(f"/api/cart/{pid}", json={"quantity": 3})
    assert upd_res.status_code == 200
    assert upd_res.get_json()["items"][0]["quantity"] == 3

    # Update quantity exceeding stock rejected
    upd_over = customer_client.put(f"/api/cart/{pid}", json={"quantity": stock + 1})
    assert upd_over.status_code == 400

    # Remove item
    rem_res = customer_client.delete(f"/api/cart/{pid}")
    assert rem_res.status_code == 200
    assert rem_res.get_json()["item_count"] == 0


def test_guest_cart_merges_on_login(app, client):
    with app.app_context():
        pid = Product.query.first().id

    res = client.post("/api/cart", json={"product_id": pid, "quantity": 2})
    assert res.status_code == 200
    assert res.get_json()["item_count"] == 2

    login_res = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "Customer@2026"},
    )
    assert login_res.status_code == 200

    cart_after = client.get("/api/cart").get_json()
    assert cart_after["item_count"] == 2


def test_10_11_12_checkout_order_creation_and_order_isolation(app, customer_client, client):
    with app.app_context():
        product = Product.query.filter(Product.stock >= 5).first()
        pid = product.id
        initial_stock = product.stock

    # Cannot place order with empty cart
    empty_order = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+1 555 0100",
            "shipping_address": "123 Mercer St",
            "city": "New York",
            "postal_code": "10013",
        },
    )
    assert empty_order.status_code == 400

    # Add product to cart and checkout
    customer_client.post("/api/cart", json={"product_id": pid, "quantity": 2})
    assert customer_client.get("/checkout").status_code == 200

    order_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+1 555 0100",
            "shipping_address": "123 Mercer St",
            "city": "New York",
            "postal_code": "10013",
        },
    )
    assert order_res.status_code == 201
    order_data = order_res.get_json()["order"]
    assert order_data["order_number"].startswith("VLR-")
    assert order_data["status"] == "Pending"
    assert len(order_data["items"]) == 1

    # Verify stock deducted & cart cleared
    with app.app_context():
        updated_prod = db.session.get(Product, pid)
        assert updated_prod.stock == initial_stock - 2

    assert customer_client.get("/api/cart").get_json()["item_count"] == 0

    # Customer can view their own order history
    hist = customer_client.get("/api/orders")
    assert hist.status_code == 200
    assert len(hist.get_json()["orders"]) == 1
    order_id = order_data["id"]

    # Another customer cannot view someone else's order
    client.post(
        "/api/register",
        json={
            "name": "Other User",
            "email": "other@velora.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    other_orders = client.get("/api/orders").get_json()["orders"]
    assert len(other_orders) == 0
    forbidden_detail = client.get(f"/api/orders/{order_id}")
    assert forbidden_detail.status_code == 403


def test_13_14_15_16_17_18_admin_operations_and_authorization(
    app, client, customer_client, admin_client
):
    # Anonymous and customer cannot access admin pages or APIs
    assert client.get("/admin").status_code == 302
    assert client.get("/api/admin/stats").status_code == 401
    assert customer_client.get("/admin").status_code == 302
    assert customer_client.get("/api/admin/stats").status_code == 403
    assert (
        customer_client.post(
            "/api/products",
            json={
                "name": "Unauthorized Item",
                "description": "Should fail with 403 error",
                "price": 10,
                "category": "Electronics",
                "stock": 5,
            },
        ).status_code
        == 403
    )

    # Admin pages accessible
    for page in ("/admin", "/admin/products", "/admin/orders", "/admin/customers"):
        assert admin_client.get(page).status_code == 200

    # Admin creates product
    create_res = admin_client.post(
        "/api/products",
        json={
            "name": "Velora Obsidian Desk Tray",
            "description": "Precision milled anodized aluminum desk organizer tray.",
            "price": 85.00,
            "original_price": 105.00,
            "category": "Home & Living",
            "stock": 14,
            "is_featured": True,
        },
    )
    assert create_res.status_code == 201
    prod_id = create_res.get_json()["product"]["id"]

    # Admin updates product & stock
    upd_res = admin_client.put(
        f"/api/products/{prod_id}",
        json={"price": 79.00, "stock": 20},
    )
    assert upd_res.status_code == 200
    assert upd_res.get_json()["product"]["price"] == 79.0
    assert upd_res.get_json()["product"]["stock"] == 20

    # Admin uploads image
    upload_res = admin_client.post(
        "/api/admin/upload",
        data={"image": (io.BytesIO(b"fake-png-data"), "test.png")},
        content_type="multipart/form-data",
    )
    assert upload_res.status_code == 201
    uploaded_url = upload_res.get_json()["image_url"]
    assert uploaded_url.startswith("/static/images/uploads/")
    # Clean up test uploaded file
    uploaded_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), uploaded_url.lstrip("/")
    )
    if os.path.exists(uploaded_path):
        os.remove(uploaded_path)

    # Customer places order for the new product, then admin updates order status & cancels to verify stock restoration
    customer_client.post("/api/cart", json={"product_id": prod_id, "quantity": 3})
    order_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+1 555 0100",
            "shipping_address": "123 Mercer St",
            "city": "New York",
            "postal_code": "10013",
        },
    )
    assert order_res.status_code == 201
    order_id = order_res.get_json()["order"]["id"]

    # Customer cannot update order status
    assert (
        customer_client.put(
            f"/api/orders/{order_id}/status", json={"status": "Shipped"}
        ).status_code
        == 403
    )

    # Admin updates status to Shipped, then Cancelled (restores stock from 17 back to 20)
    ship_res = admin_client.put(
        f"/api/orders/{order_id}/status", json={"status": "Shipped"}
    )
    assert ship_res.status_code == 200
    assert ship_res.get_json()["order"]["status"] == "Shipped"

    cancel_res = admin_client.put(
        f"/api/orders/{order_id}/status", json={"status": "Cancelled"}
    )
    assert cancel_res.status_code == 200
    with app.app_context():
        assert db.session.get(Product, prod_id).stock == 20

    # Admin stats & customers endpoints
    stats_res = admin_client.get("/api/admin/stats")
    assert stats_res.status_code == 200
    assert stats_res.get_json()["stats"]["total_orders"] == 1

    cust_res = admin_client.get("/api/admin/customers")
    assert cust_res.status_code == 200
    assert len(cust_res.get_json()["customers"]) >= 1

    # Admin deletes product
    del_res = admin_client.delete(f"/api/products/{prod_id}")
    assert del_res.status_code == 200
    assert admin_client.get(f"/api/products/{prod_id}").status_code == 404


def test_20_responsive_assets_and_local_images_exist(app, client):
    root = os.path.dirname(os.path.dirname(__file__))
    with app.app_context():
        products = Product.query.all()
        for p in products:
            rel_path = p.image.lstrip("/")
            assert os.path.exists(os.path.join(root, rel_path)), f"Missing image: {p.image}"

    home_html = client.get("/").get_data(as_text=True)
    assert 'name="viewport"' in home_html
    assert "VELORA" in home_html
    assert "Find Your Style. Discover Your Next Favorite." in home_html

    css_path = os.path.join(root, "static", "css", "style.css")
    with open(css_path, "r", encoding="utf-8") as f:
        css = f.read()
    assert "@media (max-width: 1024px)" in css
    assert "@media (max-width: 767px)" in css
    assert "overflow-x: hidden" in css
