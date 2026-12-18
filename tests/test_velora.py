import io
import os
from models.order import Order
from models.product import Product
from models.user import User
from database import db


def test_01_customer_registration_and_duplicate_prevention(client):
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
    assert data["user"]["loyalty_points"] == 100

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
    invalid = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "wrong-password"},
    )
    assert invalid.status_code == 401

    valid = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "Customer@2026"},
    )
    assert valid.status_code == 200
    assert valid.get_json()["user"]["role"] == "customer"

    prof = client.get("/api/profile")
    assert prof.status_code == 200
    assert prof.get_json()["user"]["email"] == "customer@velora.com"

    out = client.post("/api/logout")
    assert out.status_code == 200
    assert client.get("/api/profile").status_code == 401


def test_04_05_06_product_listing_search_filter_sort_pagination(client):
    for page in ("/", "/shop", "/about", "/gift-cards", "/support", "/compare"):
        assert client.get(page).status_code == 200

    res = client.get("/api/products?per_page=5&page=1")
    assert res.status_code == 200
    payload = res.get_json()
    assert len(payload["products"]) == 5
    assert payload["pagination"]["total"] == 30
    assert payload["pagination"]["has_next"] is True

    ac = client.get("/api/products/autocomplete?q=Head")
    assert ac.status_code == 200
    assert len(ac.get_json()["suggestions"]) >= 1

    search = client.get("/api/products?search=Headphones")
    assert search.status_code == 200
    assert any("Headphones" in p["name"] for p in search.get_json()["products"])

    filtered = client.get(
        "/api/products?category=Electronics&min_price=150&max_price=350&sort=price_asc"
    )
    assert filtered.status_code == 200
    f_items = filtered.get_json()["products"]
    assert len(f_items) >= 1
    assert all(p["category"] == "Electronics" for p in f_items)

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

    add_res = customer_client.post(
        "/api/cart",
        json={"product_id": pid, "quantity": 2, "variant": "Midnight Navy / Standard"},
    )
    assert add_res.status_code == 200
    assert add_res.get_json()["item_count"] == 2

    over_res = customer_client.post(
        "/api/cart", json={"product_id": pid, "quantity": stock + 5}
    )
    assert over_res.status_code == 400

    upd_res = customer_client.put(f"/api/cart/{pid}", json={"quantity": 3})
    assert upd_res.status_code == 200
    assert upd_res.get_json()["items"][0]["quantity"] == 3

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
    assert client.get("/api/cart").get_json()["item_count"] == 2


def test_10_11_12_checkout_order_celebration_invoice_cancel_and_isolation(
    app, customer_client, client
):
    with app.app_context():
        product = Product.query.filter(Product.stock >= 5).first()
        pid = product.id
        initial_stock = product.stock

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
            "coupon_code": "VELORA10",
            "gift_card_code": "VLR-GIFT-50",
            "use_loyalty_points": True,
            "delivery_slot": "Morning (9 AM - 12 PM)",
        },
    )
    assert order_res.status_code == 201
    order_data = order_res.get_json()["order"]
    order_id = order_data["id"]
    assert order_data["order_number"].startswith("VLR-")
    assert order_data["discount_amount"] > 0

    # Dedicated 3D Order Success page & PDF Invoice work for owner
    success_page = customer_client.get(f"/order-success/{order_id}")
    assert success_page.status_code == 200
    assert "Thank you for shopping with VELORA!" in success_page.get_data(as_text=True)

    pdf_res = customer_client.get(f"/api/orders/{order_id}/invoice")
    assert pdf_res.status_code == 200
    assert pdf_res.mimetype == "application/pdf"
    assert pdf_res.data.startswith(b"%PDF")

    # Stock deducted
    with app.app_context():
        assert db.session.get(Product, pid).stock == initial_stock - 2

    # Another customer cannot view order or invoice
    client.post(
        "/api/register",
        json={
            "name": "Other User",
            "email": "other@velora.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert client.get(f"/api/orders/{order_id}").status_code == 403
    assert client.get(f"/api/orders/{order_id}/invoice").status_code == 403

    # Owner can cancel Pending order and restore stock
    cancel_res = customer_client.post(
        f"/api/orders/{order_id}/cancel", json={"reason": "Changed mind"}
    )
    assert cancel_res.status_code == 200
    assert cancel_res.get_json()["order"]["status"] == "Cancelled"
    with app.app_context():
        assert db.session.get(Product, pid).stock == initial_stock


def test_real_world_features_wishlist_reviews_coupons_pincode_addresses_giftcards(
    app, customer_client
):
    with app.app_context():
        pid = Product.query.first().id

    # Persistent wishlist toggle & guest sync
    w1 = customer_client.post("/api/wishlist", json={"product_id": pid})
    assert w1.status_code == 200
    assert w1.get_json()["saved"] is True
    assert len(customer_client.get("/api/wishlist").get_json()["items"]) == 1

    sync_res = customer_client.post("/api/wishlist/sync", json={"product_ids": [pid, 2]})
    assert sync_res.status_code == 200
    assert len(sync_res.get_json()["items"]) >= 2

    # Tampered client total_amount ignored (server computes totals)
    customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1})
    tamper_order = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+1 555 0100",
            "shipping_address": "123 Mercer St",
            "city": "New York",
            "postal_code": "10013",
            "total_amount": 0.01,
            "subtotal_amount": 0.01,
        },
    )
    assert tamper_order.status_code == 201
    assert tamper_order.get_json()["order"]["total_amount"] > 10.0
    customer_client.post(f"/api/orders/{tamper_order.get_json()['order']['id']}/cancel", json={"reason": "cleanup"})

    # Reviews
    rev = customer_client.post(
        f"/api/products/{pid}/reviews",
        json={"rating": 5, "title": "Superb build", "comment": "Really happy with this purchase."},
    )
    assert rev.status_code == 201

    # PIN code delivery check
    pin = customer_client.get("/api/delivery/check?pincode=560002")
    assert pin.status_code == 200
    assert pin.get_json()["serviceable"] is True

    # Coupon validation
    cp = customer_client.post("/api/coupons/validate", json={"code": "VELORA10", "subtotal": 200})
    assert cp.status_code == 200
    assert cp.get_json()["discount_amount"] == 20.0

    # Gift card purchase & check
    gc = customer_client.post("/api/gift-cards/purchase", json={"amount": 75})
    assert gc.status_code == 201
    code = gc.get_json()["gift_card"]["code"]
    chk = customer_client.post("/api/gift-cards/check", json={"code": code})
    assert chk.status_code == 200
    assert chk.get_json()["gift_card"]["balance"] == 75.0

    # Saved address & support ticket
    addr = customer_client.post(
        "/api/addresses",
        json={
            "label": "Office",
            "full_name": "Aarav Mehta",
            "phone": "+1 555 9999",
            "street_address": "101 Tech Park",
            "city": "Austin",
            "postal_code": "78701",
        },
    )
    assert addr.status_code == 201
    assert customer_client.get("/account").status_code == 200

    sup = customer_client.post(
        "/api/support",
        json={"subject": "Order question", "message": "Just testing support inquiry endpoint."},
    )
    assert sup.status_code == 201


def test_13_to_18_admin_analytics_coupons_reviews_returns_and_auth(
    app, client, customer_client, admin_client
):
    assert client.get("/admin").status_code == 302
    assert customer_client.get("/api/admin/stats").status_code == 403

    for page in (
        "/admin",
        "/admin/products",
        "/admin/orders",
        "/admin/customers",
        "/admin/promotions",
        "/admin/reviews",
        "/admin/returns",
    ):
        assert admin_client.get(page).status_code == 200

    # Admin creates product with flash sale
    create_res = admin_client.post(
        "/api/products",
        json={
            "name": "Velora Obsidian Desk Tray",
            "description": "Precision milled anodized aluminum desk organizer tray.",
            "price": 85.00,
            "category": "Home & Living",
            "stock": 14,
            "is_flash_sale": True,
            "flash_sale_price": 69.00,
        },
    )
    assert create_res.status_code == 201
    prod_id = create_res.get_json()["product"]["id"]

    # Customer buys & admin marks Delivered -> Customer requests Return -> Admin approves
    customer_client.post("/api/cart", json={"product_id": prod_id, "quantity": 1})
    ord_res = customer_client.post(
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
    order_id = ord_res.get_json()["order"]["id"]
    admin_client.put(f"/api/orders/{order_id}/status", json={"status": "Delivered"})

    ret_res = customer_client.post(
        "/api/returns",
        json={"order_id": order_id, "request_type": "Return", "reason": "Size preference exchange"},
    )
    assert ret_res.status_code == 201
    rr_id = ret_res.get_json()["return_request"]["id"]

    upd_rr = admin_client.put(f"/api/admin/returns/{rr_id}", json={"status": "Approved"})
    assert upd_rr.status_code == 200
    assert upd_rr.get_json()["return_request"]["status"] == "Approved"

    # Admin coupon CRUD
    cp = admin_client.post(
        "/api/admin/coupons",
        json={"code": "VIP25", "discount_type": "fixed", "discount_value": 25},
    )
    assert cp.status_code == 201

    # Admin stats includes daily_series & top_selling
    stats = admin_client.get("/api/admin/stats").get_json()
    assert len(stats["daily_series"]) == 7
    assert len(stats["top_selling"]) >= 1

    # Delete product
    assert admin_client.delete(f"/api/products/{prod_id}").status_code == 200


def test_20_responsive_assets_and_local_images_exist(app, client):
    root = os.path.dirname(os.path.dirname(__file__))
    with app.app_context():
        for p in Product.query.all():
            assert os.path.exists(os.path.join(root, p.image.lstrip("/")))

    home_html = client.get("/").get_data(as_text=True)
    assert 'name="viewport"' in home_html
    assert "VELORA" in home_html
    assert "brand-bag-3d" in home_html
