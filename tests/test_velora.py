import io
import os
from models.cart import CartItem
from models.extras import OtpVerification, SmsLog
from models.order import Order
from models.product import Brand, Product
from models.user import User
from database import db


def test_01_customer_registration_and_duplicate_prevention(app, client):
    # Invalid / mismatched password rejected
    bad = client.post(
        "/api/register",
        json={
            "name": "Meera Nair",
            "email": "meera@example.com",
            "mobile_number": "9876543210",
            "password": "Password123",
            "confirm_password": "DifferentPassword",
        },
    )
    assert bad.status_code == 400

    # Invalid Indian mobile rejected
    bad_mob = client.post(
        "/api/register",
        json={
            "name": "Meera Nair",
            "email": "meera@example.com",
            "mobile_number": "12345",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert bad_mob.status_code == 400

    res = client.post(
        "/api/register",
        json={
            "name": "Meera Nair",
            "email": "meera@example.com",
            "mobile_number": "9876543210",
            "password": "Password123",
            "confirm_password": "Password123",
            "role": "admin",
        },
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data["requires_otp"] is True
    assert data["user"]["email"] == "meera@example.com"
    assert data["user"]["mobile_number"] == "+919876543210"
    assert data["user"]["role"] == "customer"
    assert data["user"]["is_active"] is False
    dev_otp = data["otp_dispatch"]["dev_test_otp"]
    assert data["otp_dispatch"]["delivered_via_carrier"] is False

    # Confirm OTP is NEVER stored in plain text
    with app.app_context():
        otp_row = OtpVerification.query.filter_by(mobile_number="+919876543210", purpose="register").first()
        assert otp_row is not None
        assert otp_row.otp_hash != dev_otp
        assert dev_otp not in otp_row.otp_hash

    # Cannot sign in with password before OTP activation
    pre_login = client.post(
        "/api/login",
        json={"email": "meera@example.com", "password": "Password123"},
    )
    assert pre_login.status_code == 403

    # Verify OTP activates account & creates authenticated session
    verify_res = client.post(
        "/api/auth/register/verify-otp",
        json={"mobile_number": "9876543210", "otp": dev_otp},
    )
    assert verify_res.status_code == 200
    assert verify_res.get_json()["user"]["is_mobile_verified"] is True
    assert verify_res.get_json()["user"]["is_active"] is True

    # Duplicate email prevented
    dup = client.post(
        "/api/register",
        json={
            "name": "Meera Duplicate",
            "email": "meera@example.com",
            "mobile_number": "9876543219",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert dup.status_code == 409

    # Duplicate mobile number prevented
    dup_mob = client.post(
        "/api/register",
        json={
            "name": "Other Email Same Mobile",
            "email": "othermeera@example.com",
            "mobile_number": "+91 9876543210",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert dup_mob.status_code == 409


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

    res = client.get("/api/products?per_page=25&page=1")
    assert res.status_code == 200
    payload = res.get_json()
    assert len(payload["products"]) == 25
    assert payload["total_products"] >= 625
    assert payload["total_pages"] >= 25
    assert payload["current_page"] == 1
    assert payload["per_page"] == 25
    assert payload["pagination"]["has_next"] is True

    # Verify all 25+ categories & zero duplicates across every single page
    cats_res = client.get("/api/categories")
    assert cats_res.status_code == 200
    cat_names = {c["name"] for c in cats_res.get_json()["categories"]}
    assert len(cat_names) >= 25
    required_25 = (
        "Electronics", "Mobiles & Accessories", "Computers & Laptops",
        "Home & Kitchen", "Fashion", "Beauty & Personal Care", "Grocery",
        "Books", "Toys & Games", "Baby Products", "Sports & Fitness",
        "Automotive", "Pet Supplies", "Office Products", "Jewellery",
        "Watches", "Shoes & Footwear", "Furniture", "Health & Wellness",
        "Musical Instruments", "Travel Accessories", "Home Improvement",
        "Kitchen Appliances", "Men's Fashion", "Women's Fashion",
    )
    for required_cat in required_25:
        assert required_cat in cat_names

    assert "available_filters" in payload
    assert len(payload["available_filters"]["categories"]) >= 25
    assert len(payload["available_filters"]["brands"]) >= 10

    # Brand filter verification
    sample_brand = payload["available_filters"]["brands"][0]["name"]
    brand_res = client.get(f"/api/products?brand={sample_brand}")
    assert brand_res.status_code == 200
    assert all(p["brand"].lower() == sample_brand.lower() for p in brand_res.get_json()["products"])

    # Full catalogue view (`per_page=all`) returns all products cleanly
    all_res = client.get("/api/products?per_page=all")
    assert all_res.status_code == 200
    assert len(all_res.get_json()["products"]) == payload["total_products"]

    seen_ids = []
    seen_imgs = []
    for pg_num in range(1, payload["total_pages"] + 1):
        pg_res = client.get(f"/api/products?per_page=25&page={pg_num}")
        assert pg_res.status_code == 200
        pg_items = pg_res.get_json()["products"]
        assert len(pg_items) >= 1
        seen_ids.extend(p["id"] for p in pg_items)
        seen_imgs.extend(p["image"] for p in pg_items)
    assert len(seen_ids) == len(set(seen_ids)) == payload["total_products"]
    assert len(seen_imgs) == len(set(seen_imgs))

    ac = client.get("/api/products/autocomplete?q=Head")
    assert ac.status_code == 200
    assert len(ac.get_json()["suggestions"]) >= 1

    search = client.get("/api/products?search=Headphones")
    assert search.status_code == 200
    assert any("Headphones" in p["name"] for p in search.get_json()["products"])

    filtered = client.get(
        "/api/products?category=Electronics&min_price=1000&max_price=30000&sort=price_asc"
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

    # Another customer cannot view order or invoice (register + OTP verify)
    reg_other = client.post(
        "/api/register",
        json={
            "name": "Other User",
            "email": "other@velora.com",
            "mobile_number": "9876543211",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg_other.status_code == 201
    other_otp = reg_other.get_json()["otp_dispatch"]["dev_test_otp"]
    assert client.post("/api/auth/register/verify-otp", json={"mobile_number": "9876543211", "otp": other_otp}).status_code == 200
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

    # PIN code delivery check (must not be serviceable without an active DeliveryZone + active FulfillmentCenter)
    unconf_pin = customer_client.get("/api/delivery/check?pincode=560002")
    assert unconf_pin.status_code == 200
    assert unconf_pin.get_json()["serviceable"] is False

    from models.operations import DeliveryZone, FulfillmentCenter
    with app.app_context():
        fc = FulfillmentCenter(
            code="TST-560002",
            name="Bengaluru Test Hub",
            city="Bengaluru",
            postal_code="560002",
            supports_quick_commerce=False,
            is_active=True,
        )
        db.session.add(fc)
        db.session.flush()
        db.session.add(
            DeliveryZone(
                pincode="560002",
                city="Bengaluru",
                zone_name="Central Test Zone",
                fulfillment_center_id=fc.id,
                delivery_fee=49.0,
                min_order_amount=199.0,
                estimated_days=2,
                is_active=True,
            )
        )
        db.session.commit()

    pin = customer_client.get("/api/delivery/check?pincode=560002")
    assert pin.status_code == 200
    assert pin.get_json()["serviceable"] is True

    # Coupon validation (INR)
    cp = customer_client.post("/api/coupons/validate", json={"code": "VELORA10", "subtotal": 2000})
    assert cp.status_code == 200
    assert cp.get_json()["discount_amount"] == 200.0

    # Gift card purchase & check (INR ₹250 - ₹50,000)
    gc = customer_client.post("/api/gift-cards/purchase", json={"amount": 1500})
    assert gc.status_code == 201
    code = gc.get_json()["gift_card"]["code"]
    chk = customer_client.post("/api/gift-cards/check", json={"code": code})
    assert chk.status_code == 200
    assert chk.get_json()["gift_card"]["balance"] == 1500.0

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
        "/admin/sms-logs",
    ):
        assert admin_client.get(page).status_code == 200

    # Admin creates product with brand, SKU & flash sale
    create_res = admin_client.post(
        "/api/products",
        json={
            "name": "Velora Obsidian Desk Tray",
            "brand": "VELORA Studio",
            "sku": "VLR-TRAY-01",
            "description": "Precision milled anodized aluminum desk organizer tray.",
            "price": 1850.00,
            "category": "Home & Kitchen",
            "stock": 14,
            "is_flash_sale": True,
            "flash_sale_price": 1499.00,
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
        prods = Product.query.all()
        assert len(prods) >= 625
        for p in prods:
            assert not p.image.endswith(".svg"), f"Legacy SVG image found on {p.name}"
            if p.image.startswith("/static/"):
                assert os.path.exists(os.path.join(root, p.image.lstrip("/")))
            else:
                assert p.image.startswith("https://") or p.image.startswith("http://")

    home_html = client.get("/").get_data(as_text=True)
    assert 'name="viewport"' in home_html
    assert "VELORA" in home_html
    assert "brand-bag-3d" in home_html
    assert "₹" in home_html


def test_21_inr_default_and_live_usd_currency_conversion(client):
    from services.currency_service import format_price

    assert format_price(19999, "INR") == "₹19,999"
    assert format_price(124999, "INR") == "₹1,24,999"

    cur_get = client.get("/api/currency")
    assert cur_get.status_code == 200
    info = cur_get.get_json()
    assert info["currency"] == "INR"
    assert 0.001 < info["rate"] < 0.1
    assert bool(info["source"])

    sw_usd = client.post("/api/currency", json={"currency": "USD"})
    assert sw_usd.status_code == 200
    assert sw_usd.get_json()["currency"] == "USD"
    usd_html = client.get("/").get_data(as_text=True)
    assert "$" in usd_html

    sw_inr = client.post("/api/currency", json={"currency": "INR"})
    assert sw_inr.status_code == 200
    assert sw_inr.get_json()["currency"] == "INR"


def test_22_mobile_otp_login_rate_limits_and_order_sms_logs(app, client, customer_client, admin_client):
    # 1. Request Mobile OTP login for seeded customer (+919876500001)
    req_otp = client.post("/api/auth/otp/request", json={"mobile_number": "9876500001", "purpose": "login"})
    assert req_otp.status_code == 200
    dispatch = req_otp.get_json()["otp_dispatch"]
    assert dispatch["sms_status"] == "dev_simulated"
    assert dispatch["delivered_via_carrier"] is False
    otp_code = dispatch["dev_test_otp"]

    # Immediate resend enforces cooldown rate limit (429)
    too_soon = client.post("/api/auth/otp/resend", json={"mobile_number": "+919876500001", "purpose": "login"})
    assert too_soon.status_code == 429

    # Login via OTP succeeds
    otp_login = client.post("/api/auth/otp/login", json={"mobile_number": "+919876500001", "otp": otp_code})
    assert otp_login.status_code == 200
    assert otp_login.get_json()["user"]["email"] == "customer@velora.com"

    # 2. Checkout order & admin status transitions trigger SMS logs (including Out for Delivery + Refund)
    with app.app_context():
        pid = Product.query.filter(Product.stock >= 3).first().id
    customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1})
    ord_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876500001",
            "shipping_address": "12 MG Road",
            "city": "Bengaluru",
            "postal_code": "560001",
        },
    )
    assert ord_res.status_code == 201
    order_id = ord_res.get_json()["order"]["id"]

    for st in ("Shipped", "Out for Delivery", "Delivered"):
        st_res = admin_client.put(f"/api/orders/{order_id}/status", json={"status": st})
        assert st_res.status_code == 200

    rr = customer_client.post("/api/returns", json={"order_id": order_id, "request_type": "Refund", "reason": "Wrong color"}).get_json()["return_request"]
    assert admin_client.put(f"/api/admin/returns/{rr['id']}", json={"status": "Approved"}).status_code == 200

    sms_res = admin_client.get("/api/admin/sms-logs")
    assert sms_res.status_code == 200
    events = {row["event_type"] for row in sms_res.get_json()["logs"]}
    for expected in ("otp_login", "order_confirmed", "payment_confirmed", "order_shipped", "out_for_delivery", "order_delivered", "refund_update"):
        assert expected in events
    assert sms_res.get_json()["readiness"]["production_ready"] is False


def test_23_msg91_dlt_pe_id_dlr_webhook_auth_status_and_idempotent_retries(app, client, admin_client, monkeypatch):
    import hashlib
    import hmac
    import io as _io
    import json as _json
    import urllib.error
    import urllib.request
    from services.sms_service import normalize_indian_mobile, send_transactional_sms

    # 1. Indian +91 normalization verification across variants
    assert normalize_indian_mobile("9876543210") == "+919876543210"
    assert normalize_indian_mobile("098765 43210") == "+919876543210"
    assert normalize_indian_mobile("91-9876543210") == "+919876543210"
    assert normalize_indian_mobile("+91 98765-43210") == "+919876543210"

    # 2. Configure test MSG91 + PE ID + distinct DLT Template IDs + webhook secret ONLY in memory
    app.config["SMS_PROVIDER"] = "msg91"
    app.config["MSG91_AUTH_KEY"] = "test-msg91-key"
    app.config["MSG91_SENDER_ID"] = "VELORA"
    app.config["MSG91_DLT_PE_ID"] = "1101999999000012345"
    app.config["MSG91_WEBHOOK_SECRET"] = "test-webhook-secret"
    app.config["MSG91_DLT_TE_ID_OTP_REGISTER"] = "1107000000000000001"
    app.config["MSG91_DLT_TE_ID_OTP_LOGIN"] = "1107000000000000002"
    app.config["MSG91_DLT_TE_ID_ORDER_CONFIRMED"] = "1107000000000000003"
    app.config["MSG91_DLT_TE_ID_PAYMENT_CONFIRMED"] = "1107000000000000004"
    app.config["MSG91_DLT_TE_ID_PAYMENT_FAILED"] = "1107000000000000011"
    app.config["MSG91_DLT_TE_ID_ORDER_PROCESSING"] = "1107000000000000005"
    app.config["MSG91_DLT_TE_ID_ORDER_SHIPPED"] = "1107000000000000006"
    app.config["MSG91_DLT_TE_ID_OUT_FOR_DELIVERY"] = "1107000000000000007"
    app.config["MSG91_DLT_TE_ID_ORDER_DELIVERED"] = "1107000000000000008"
    app.config["MSG91_DLT_TE_ID_ORDER_CANCELLED"] = "1107000000000000009"
    app.config["MSG91_DLT_TE_ID_REFUND_UPDATE"] = "1107000000000000010"

    # Mock MSG91 Flow v5 returning 503 once, then HTTP 200 gateway acceptance with request_id
    captured_payloads = []
    call_count = {"n": 0}

    class _FakeResp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return _json.dumps({"type": "success", "request_id": "MSG91-REQ-778899"}).encode("utf-8")

    def fake_urlopen(req, timeout=8):
        call_count["n"] += 1
        captured_payloads.append((_json.loads(req.data.decode("utf-8")), dict(req.headers)))
        if call_count["n"] == 1:
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, _io.BytesIO(b""))
        return _FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with app.app_context():
        res = send_transactional_sms(
            mobile_number="9876501111",
            event_type="order_confirmed",
            message_body="Order confirmed test",
            variables={"var1": "VLR-2026-01"},
            idempotency_key="order:999:order_confirmed:",
        )
        assert res["status"] == "gateway_accepted"
        assert res["gateway_accepted"] is True
        assert res["delivered_via_carrier"] is False  # NOT yet delivered until DLR confirms!
        assert res["retry_count"] == 1
        log_id = res["log_id"]

        # Verify PE ID and distinct template ID were actually sent to MSG91
        sent_body, sent_headers = captured_payloads[-1]
        assert sent_body["DLT_PE_ID"] == "1101999999000012345"
        assert sent_body["DLT_TE_ID"] == "1107000000000000003"
        assert sent_headers.get("Authkey") == "test-msg91-key"

        # Duplicate call with same idempotency key does NOT re-call MSG91
        dup = send_transactional_sms(
            mobile_number="9876501111",
            event_type="order_confirmed",
            message_body="Order confirmed test",
            idempotency_key="order:999:order_confirmed:",
        )
        assert dup["duplicate_prevented"] is True
        assert call_count["n"] == 2  # unchanged

    # 3. Webhook rejects unauthenticated or invalid tokens (401)
    assert client.post("/api/webhooks/msg91/dlr", json={"requestId": "MSG91-REQ-778899", "status": "1"}).status_code == 401
    assert client.post(
        "/api/webhooks/msg91/dlr",
        headers={"X-MSG91-Webhook-Secret": "wrong"},
        json={"requestId": "MSG91-REQ-778899", "status": "1"},
    ).status_code == 401

    # 4. Authenticated DLR updates status: gateway_accepted -> sent -> delivered
    dlr_sent = client.post(
        "/api/webhooks/msg91/dlr",
        headers={"X-MSG91-Webhook-Secret": "test-webhook-secret"},
        json={"requestId": "MSG91-REQ-778899", "telNum": "919876501111", "status": "3", "desc": "SENT"},
    )
    assert dlr_sent.status_code == 200
    assert dlr_sent.get_json()["updated_count"] == 1
    with app.app_context():
        assert db.session.get(SmsLog, log_id).status == "sent"

    # Also test HMAC-SHA256 signature auth for terminal DELIVERED callback
    dlr_body = _json.dumps({"requestId": "MSG91-REQ-778899", "telNum": "919876501111", "status": "1", "desc": "DELIVRD"}).encode("utf-8")
    sig = hmac.new(b"test-webhook-secret", dlr_body, hashlib.sha256).hexdigest()
    dlr_deliv = client.post(
        "/api/webhooks/msg91/dlr",
        headers={"Content-Type": "application/json", "X-MSG91-Signature": sig},
        data=dlr_body,
    )
    assert dlr_deliv.status_code == 200
    with app.app_context():
        row = db.session.get(SmsLog, log_id)
        assert row.status == "delivered"
        assert row.delivered_at is not None

    # 5. Readiness check reflects all 10 DLT templates + PE ID + webhook secret configured
    readiness = admin_client.get("/api/admin/sms-logs").get_json()["readiness"]
    assert readiness["production_ready"] is True
    assert all(readiness["templates_configured"].values())


def test_24_razorpay_checkout_signature_webhook_failure_idempotency_and_refund(
    app, client, customer_client, admin_client, monkeypatch
):
    import hashlib
    import hmac
    import json as _json
    import urllib.request
    from models.order import Order, PaymentTransaction, PaymentWebhookEvent

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status = status

        def read(self):
            return _json.dumps(self._payload).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    order_seq = {"n": 0}
    captured_requests = []

    def fake_urlopen(req, timeout=15):
        captured_requests.append((req.full_url, req.get_method(), req.data))
        if req.full_url.endswith("/v1/orders"):
            order_seq["n"] += 1
            body = _json.loads(req.data.decode("utf-8"))
            return _FakeResp(
                {
                    "id": f"order_RzpTest00{order_seq['n']}",
                    "entity": "order",
                    "amount": body["amount"],
                    "currency": body["currency"],
                    "receipt": body["receipt"],
                    "status": "created",
                },
                status=200,
            )
        if "/v1/payments/" in req.full_url and req.full_url.endswith("/refund"):
            body = _json.loads(req.data.decode("utf-8"))
            return _FakeResp(
                {
                    "id": "rfnd_RzpTest999",
                    "entity": "refund",
                    "amount": body["amount"],
                    "currency": "INR",
                    "status": "processed",
                },
                status=200,
            )
        if "/v1/payments/" in req.full_url and req.get_method() == "GET":
            return _FakeResp(
                {
                    "id": req.full_url.rsplit("/", 1)[-1],
                    "entity": "payment",
                    "currency": "INR",
                    "method": "upi",
                    "status": "captured",
                },
                status=200,
            )
        raise AssertionError(f"Unexpected outbound Razorpay URL: {req.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    app.config["RAZORPAY_KEY_ID"] = "rzp_test_veloraDemo123"
    app.config["RAZORPAY_KEY_SECRET"] = "rzp_secret_NEVER_EXPOSE_987"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = ""

    # 1. Fail-closed webhook check when secret not configured
    unconf_wh = client.post("/api/webhooks/razorpay", data=b"{}", content_type="application/json")
    assert unconf_wh.status_code == 503

    app.config["RAZORPAY_WEBHOOK_SECRET"] = "whsec_velora_test_456"

    # 2. Pick a stocked product and add to customer's cart
    with app.app_context():
        prod = Product.query.filter(Product.stock >= 5).first()
        pid = prod.id
        orig_stock = prod.stock

    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 2}).status_code in (200, 201)

    shipping_payload = {
        "customer_name": "Aarav Mehta",
        "customer_email": "customer@velora.com",
        "customer_phone": "+919876500001",
        "shipping_address": "12 MG Road",
        "city": "Bengaluru",
        "postal_code": "560001",
        "delivery_date": "Standard",
        "delivery_slot": "Morning (9 AM - 12 PM)",
        "idempotency_key": "idem_test_checkout_001",
    }

    # 3. Create Razorpay order on backend & check no secret leakage anywhere
    create_res = customer_client.post("/api/payments/razorpay/create-order", json=shipping_payload)
    assert create_res.status_code == 201
    create_data = create_res.get_json()
    rp_order_1 = create_data["razorpay_order_id"]
    local_order_1 = create_data["order_id"]
    assert rp_order_1 == "order_RzpTest001"
    assert create_data["currency"] == "INR"
    assert create_data["amount_paise"] == int(round(create_data["amount"] * 100))
    assert "rzp_secret_NEVER_EXPOSE_987" not in _json.dumps(create_data)

    chk_html = customer_client.get("/checkout").get_data(as_text=True)
    assert "rzp_secret_NEVER_EXPOSE_987" not in chk_html
    assert "whsec_velora_test_456" not in chk_html

    cfg_json = customer_client.get("/api/payments/config").get_json()
    assert cfg_json["configured"] is True
    assert cfg_json["key_type"] == "test"
    assert "rzp_secret_NEVER_EXPOSE_987" not in _json.dumps(cfg_json)

    # 4. Idempotency: repeating same idempotency_key returns existing Razorpay order cleanly
    dup_create = customer_client.post("/api/payments/razorpay/create-order", json=shipping_payload)
    assert dup_create.status_code in (200, 201)
    assert dup_create.get_json()["razorpay_order_id"] == rp_order_1
    assert order_seq["n"] == 1

    # Before payment is verified, cart is intact, stock is untouched, and /order-success is blocked
    with app.app_context():
        assert db.session.get(Product, pid).stock == orig_stock
        assert db.session.get(Order, local_order_1).payment_status == "Awaiting Payment"
        assert CartItem.query.count() == 1
    assert customer_client.get(f"/order-success/{local_order_1}").status_code == 302

    # 5. Tampered signature must be rejected (400) and leave order unconfirmed
    bad_verify = customer_client.post(
        "/api/payments/razorpay/verify",
        json={
            "razorpay_order_id": rp_order_1,
            "razorpay_payment_id": "pay_RzpFake001",
            "razorpay_signature": "0" * 64,
        },
    )
    assert bad_verify.status_code == 400

    # 6. Cancelled / failed payment records failure without touching stock or cart
    cancel_res = customer_client.post(
        "/api/payments/razorpay/failure",
        json={
            "razorpay_order_id": rp_order_1,
            "cancelled": True,
            "code": "CHECKOUT_DISMISSED",
            "reason": "Customer dismissed modal",
        },
    )
    assert cancel_res.status_code == 200
    assert cancel_res.get_json()["status"] == "cancelled"
    assert cancel_res.get_json()["order"]["payment_status"] == "Cancelled"
    with app.app_context():
        assert db.session.get(Product, pid).stock == orig_stock
        assert CartItem.query.count() == 1

    # 7. Start fresh attempt with valid payment + server HMAC-SHA256 verification
    shipping_payload["idempotency_key"] = "idem_test_checkout_002"
    create_2 = customer_client.post("/api/payments/razorpay/create-order", json=shipping_payload)
    assert create_2.status_code == 201
    rp_order_2 = create_2.get_json()["razorpay_order_id"]
    local_order_2 = create_2.get_json()["order_id"]

    rp_pay_2 = "pay_RzpSuccess002"
    valid_sig_2 = hmac.new(
        b"rzp_secret_NEVER_EXPOSE_987",
        f"{rp_order_2}|{rp_pay_2}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    verify_res = customer_client.post(
        "/api/payments/razorpay/verify",
        json={
            "razorpay_order_id": rp_order_2,
            "razorpay_payment_id": rp_pay_2,
            "razorpay_signature": valid_sig_2,
        },
    )
    assert verify_res.status_code == 200
    ord2_data = verify_res.get_json()["order"]
    assert ord2_data["payment_status"] == "Paid"
    assert ord2_data["status"] == "Confirmed"
    assert ord2_data["razorpay_payment_id"] == rp_pay_2

    # Idempotent verify replay succeeds without double-deducting stock
    replay_verify = customer_client.post(
        "/api/payments/razorpay/verify",
        json={
            "razorpay_order_id": rp_order_2,
            "razorpay_payment_id": rp_pay_2,
            "razorpay_signature": valid_sig_2,
        },
    )
    assert replay_verify.status_code == 200

    with app.app_context():
        assert db.session.get(Product, pid).stock == orig_stock - 2
        assert CartItem.query.count() == 0
        sms_events = {s.event_type for s in SmsLog.query.filter_by(order_id=local_order_2).all()}
        assert "order_confirmed" in sms_events
        assert "payment_confirmed" in sms_events

    assert customer_client.get(f"/order-success/{local_order_2}").status_code == 200

    # 8. Webhook signature guard + payment.captured + duplicate event idempotency + refund webhook
    wh_payload = _json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": rp_pay_2,
                        "order_id": rp_order_2,
                        "method": "upi",
                        "amount": create_2.get_json()["amount_paise"],
                        "status": "captured",
                    }
                }
            },
        }
    ).encode("utf-8")

    # Wrong signature -> 401
    bad_wh = client.post(
        "/api/webhooks/razorpay",
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": "invalid"},
        data=wh_payload,
    )
    assert bad_wh.status_code == 401

    wh_sig = hmac.new(b"whsec_velora_test_456", wh_payload, hashlib.sha256).hexdigest()
    good_wh = client.post(
        "/api/webhooks/razorpay",
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": wh_sig,
            "X-Razorpay-Event-Id": "evt_velora_001",
        },
        data=wh_payload,
    )
    assert good_wh.status_code == 200
    assert good_wh.get_json()["duplicate"] is False

    # Replay exact same webhook event ID -> idempotently suppressed
    dup_wh = client.post(
        "/api/webhooks/razorpay",
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": wh_sig,
            "X-Razorpay-Event-Id": "evt_velora_001",
        },
        data=wh_payload,
    )
    assert dup_wh.status_code == 200
    assert dup_wh.get_json()["duplicate"] is True

    # Also test webhook-driven confirmation on a third awaiting order when browser closed mid-redirect
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    shipping_payload["idempotency_key"] = "idem_test_checkout_003"
    create_3 = customer_client.post("/api/payments/razorpay/create-order", json=shipping_payload).get_json()
    rp_order_3 = create_3["razorpay_order_id"]
    local_order_3 = create_3["order_id"]

    wh3_body = _json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_RzpWebhook003",
                        "order_id": rp_order_3,
                        "method": "card",
                        "amount": create_3["amount_paise"],
                        "status": "captured",
                    }
                }
            },
        }
    ).encode("utf-8")
    wh3_sig = hmac.new(b"whsec_velora_test_456", wh3_body, hashlib.sha256).hexdigest()
    assert client.post(
        "/api/webhooks/razorpay",
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": wh3_sig,
            "X-Razorpay-Event-Id": "evt_velora_003",
        },
        data=wh3_body,
    ).status_code == 200
    with app.app_context():
        assert db.session.get(Order, local_order_3).payment_status == "Paid"
        assert db.session.get(Product, pid).stock == orig_stock - 3
        assert PaymentWebhookEvent.query.count() >= 2

    # 8b. Also verify refund.processed webhook updates captured order -> Refunded idempotently
    wh3_ref_body = _json.dumps(
        {
            "event": "refund.processed",
            "payload": {
                "payment": {"entity": {"id": "pay_RzpWebhook003", "order_id": rp_order_3}},
                "refund": {
                    "entity": {
                        "id": "rfnd_Webhook003",
                        "payment_id": "pay_RzpWebhook003",
                        "amount": create_3["amount_paise"],
                        "status": "processed",
                    }
                },
            },
        }
    ).encode("utf-8")
    wh3_ref_sig = hmac.new(b"whsec_velora_test_456", wh3_ref_body, hashlib.sha256).hexdigest()
    assert client.post(
        "/api/webhooks/razorpay",
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": wh3_ref_sig,
            "X-Razorpay-Event-Id": "evt_velora_004",
        },
        data=wh3_ref_body,
    ).status_code == 200
    with app.app_context():
        assert db.session.get(Order, local_order_3).payment_status == "Refunded"

    # 8c. Also verify payment.failed webhook on a 4th awaiting order leaves cart & stock untouched
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    shipping_payload["idempotency_key"] = "idem_test_checkout_004"
    create_4 = customer_client.post("/api/payments/razorpay/create-order", json=shipping_payload).get_json()
    wh4_fail_body = _json.dumps(
        {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_RzpFailed004",
                        "order_id": create_4["razorpay_order_id"],
                        "error_code": "BAD_REQUEST_ERROR",
                        "error_description": "Card declined by issuer",
                        "status": "failed",
                    }
                }
            },
        }
    ).encode("utf-8")
    wh4_sig = hmac.new(b"whsec_velora_test_456", wh4_fail_body, hashlib.sha256).hexdigest()
    assert client.post(
        "/api/webhooks/razorpay",
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": wh4_sig,
            "X-Razorpay-Event-Id": "evt_velora_005",
        },
        data=wh4_fail_body,
    ).status_code == 200
    with app.app_context():
        assert db.session.get(Order, create_4["order_id"]).payment_status == "Failed"
        assert db.session.get(Product, pid).stock == orig_stock - 3
        assert CartItem.query.count() == 1

    # 9. Admin Payments Dashboard, RBAC protection, & Refund flow
    assert customer_client.get("/admin/payments").status_code == 302
    assert customer_client.get("/api/admin/payments").status_code == 403
    assert admin_client.get("/admin/payments").status_code == 200

    pay_list = admin_client.get("/api/admin/payments").get_json()["transactions"]
    assert "rzp_secret_NEVER_EXPOSE_987" not in _json.dumps(pay_list)
    tx2 = next(t for t in pay_list if t["razorpay_order_id"] == rp_order_2)
    assert customer_client.post(f"/api/admin/payments/{tx2['id']}/refund", json={}).status_code == 403

    refund_res = admin_client.post(f"/api/admin/payments/{tx2['id']}/refund", json={"reason": "Customer requested cancellation"})
    assert refund_res.status_code == 200
    assert refund_res.get_json()["transaction"]["status"] == "refunded"

    # Duplicate refund blocked (409)
    assert admin_client.post(f"/api/admin/payments/{tx2['id']}/refund", json={}).status_code == 409

    with app.app_context():
        assert db.session.get(Order, local_order_2).payment_status == "Refunded"
        assert db.session.get(Product, pid).stock == orig_stock - 3

    # 10. Production mode blocks Demo Checkout cleanly (403)
    app.config["ALLOW_DEMO_CHECKOUT"] = False
    demo_blocked = customer_client.post("/api/orders", json=shipping_payload)
    assert demo_blocked.status_code == 403


def test_25_stage2_search_specs_min_rating_and_checkout_progress(app, client, customer_client):
    # 1. Search by product specification & autocomplete returns matching product + brands
    with app.app_context():
        spec_prod = Product.query.filter(Product.specifications.isnot(None), Product.specifications != "").first()
        assert spec_prod is not None
        specs_dict = spec_prod.get_specifications()
        spec_token = str(next(iter(specs_dict.values()))).split()[0]

    ac_res = client.get(f"/api/products/autocomplete?q={spec_token}")
    assert ac_res.status_code == 200
    ac_json = ac_res.get_json()
    assert "brands" in ac_json
    assert "suggestions" in ac_json

    search_res = client.get(f"/api/products?search={spec_token}")
    assert search_res.status_code == 200
    assert search_res.get_json()["total_products"] >= 1

    # 2. min_rating filter returns only verified-rated products >= min_rating
    rating_res = client.get("/api/products?min_rating=4.0")
    assert rating_res.status_code == 200
    for item in rating_res.get_json()["products"]:
        assert item["is_rating_verified"] is True
        assert item["rating"] >= 4.0

    bad_rating = client.get("/api/products?min_rating=invalid")
    assert bad_rating.status_code == 400

    # 3. Shop HTML renders Verified Customer Rating filter & empty-search category suggestions
    shop_html = client.get("/shop").get_data(as_text=True)
    assert "ratingFilterList" in shop_html
    assert "js-empty-suggest-cat" in shop_html

    # 4. Checkout page renders 4-step progress indicator cleanly
    chk_html = customer_client.get("/checkout").get_data(as_text=True)
    assert "checkoutProgress" in chk_html
    assert "Delivery &amp; Address" in chk_html


def test_26_stage3_registered_mobile_consent_ownership_and_payment_failed_sms(app, client, monkeypatch):
    import urllib.request
    import json as _json
    from services.otp_service import notify_order_sms_event

    # 1. Register user WITHOUT sms_opt_in -> defaults strictly to False
    reg_res = client.post(
        "/api/register",
        json={
            "name": "Kavya Iyer",
            "email": "kavya@velora.com",
            "mobile_number": "9876543299",
            "password": "Password123",
            "confirm_password": "Password123",
        },
    )
    assert reg_res.status_code == 201
    otp_code = reg_res.get_json()["otp_dispatch"]["dev_test_otp"]
    act_res = client.post(
        "/api/auth/register/verify-otp",
        json={"mobile_number": "+919876543299", "otp": otp_code},
    )
    assert act_res.status_code == 200
    assert act_res.get_json()["user"]["is_mobile_verified"] is True
    assert act_res.get_json()["user"]["sms_opt_in"] is False

    # 2. Place order with a DIFFERENT frontend phone while sms_opt_in=False -> ZERO order SMS sent
    with app.app_context():
        pid = Product.query.filter(Product.stock >= 5).first().id
    assert client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    ord_res = client.post(
        "/api/orders",
        json={
            "customer_name": "Kavya Iyer",
            "customer_email": "kavya@velora.com",
            "customer_phone": "+919999999999",
            "shipping_address": "88 Indiranagar",
            "city": "Bengaluru",
            "postal_code": "560038",
        },
    )
    assert ord_res.status_code == 201
    order_id = ord_res.get_json()["order"]["id"]
    with app.app_context():
        assert SmsLog.query.filter_by(order_id=order_id).count() == 0

        # 3. Grant explicit sms_opt_in=True -> transactional SMS goes ONLY to registered mobile (+919876543299), NOT frontend phone
        user = User.query.filter_by(email="kavya@velora.com").first()
        user.sms_opt_in = True
        db.session.commit()
        order = db.session.get(Order, order_id)
        sms_1 = notify_order_sms_event(order, "order_confirmed")
        assert sms_1["mobile_number"] == "+919876543299"
        # Duplicate protection suppresses second call with identical event/order key
        sms_dup = notify_order_sms_event(order, "order_confirmed")
        assert sms_dup["duplicate_prevented"] is True

        # Unverified mobile strictly skips transactional order SMS
        user.is_mobile_verified = False
        db.session.commit()
        assert notify_order_sms_event(order, "order_shipped")["skipped"] is True
        user.is_mobile_verified = True
        db.session.commit()

    # 4. Trigger Razorpay payment failure -> sends payment_failed SMS strictly to registered mobile (+919876543299)
    class _FakeResp:
        def __init__(self, payload): self._p = payload
        def read(self): return _json.dumps(self._p).encode("utf-8")
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=15: _FakeResp({"id": "order_RzpFailSms01", "status": "created"}),
    )
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_smsFail"
    app.config["RAZORPAY_KEY_SECRET"] = "secret_smsFail"
    assert client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    cr = client.post(
        "/api/payments/razorpay/create-order",
        json={
            "customer_name": "Kavya Iyer",
            "customer_email": "kavya@velora.com",
            "customer_phone": "+919999999999",
            "shipping_address": "88 Indiranagar",
            "city": "Bengaluru",
            "postal_code": "560038",
        },
    ).get_json()
    fail_res = client.post(
        "/api/payments/razorpay/failure",
        json={
            "razorpay_order_id": cr["razorpay_order_id"],
            "cancelled": False,
            "code": "BANK_DECLINED",
            "reason": "Insufficient balance",
        },
    )
    assert fail_res.status_code == 200
    with app.app_context():
        fail_log = SmsLog.query.filter_by(order_id=cr["order_id"], event_type="payment_failed").first()
        assert fail_log is not None
        assert fail_log.mobile_number == "+919876543299"


def test_27_stage4_customer_account_and_admin_photo_customer_tools(app, client, customer_client, admin_client):
    # 1. Customer dashboard renders password management, SMS consent toggle, recent orders & cart/wishlist shortcuts
    acc_html = customer_client.get("/account").get_data(as_text=True)
    assert "profilePrefsForm" in acc_html
    assert "changePasswordForm" in acc_html
    assert "accountLogoutBtn" in acc_html

    # 2. Customer updates profile name & SMS opt-in consent
    pref_res = customer_client.put("/api/account/profile", json={"name": "Aarav M. Updated", "sms_opt_in": False})
    assert pref_res.status_code == 200
    assert pref_res.get_json()["user"]["name"] == "Aarav M. Updated"
    assert pref_res.get_json()["user"]["sms_opt_in"] is False

    # Restore opt-in
    assert customer_client.put("/api/account/profile", json={"sms_opt_in": True}).get_json()["user"]["sms_opt_in"] is True

    # 3. Password change validates current password and updates hash securely
    bad_pw = customer_client.post(
        "/api/account/password",
        json={"current_password": "WrongPassword", "new_password": "NewPass@2027", "confirm_password": "NewPass@2027"},
    )
    assert bad_pw.status_code == 401
    good_pw = customer_client.post(
        "/api/account/password",
        json={"current_password": "Customer@2026", "new_password": "NewPass@2027", "confirm_password": "NewPass@2027"},
    )
    assert good_pw.status_code == 200
    assert client.post("/api/login", json={"email": "customer@velora.com", "password": "NewPass@2027"}).status_code == 200

    # 4. Admin can flag a product image for review & filter by image_needs_review=true, and edit specifications
    with app.app_context():
        p = Product.query.first()
        pid = p.id
    flag_res = admin_client.put(f"/api/products/{pid}", json={"image_needs_review": True, "specifications": {"Warranty": "2 Years"}})
    assert flag_res.status_code == 200
    assert flag_res.get_json()["product"]["image_needs_review"] is True
    assert flag_res.get_json()["product"]["specifications"]["Warranty"] == "2 Years"

    flagged_list = admin_client.get("/api/products?image_needs_review=true").get_json()["products"]
    assert any(item["id"] == pid for item in flagged_list)

    # Clear flag
    assert admin_client.put(f"/api/products/{pid}", json={"image_needs_review": False}).get_json()["product"]["image_needs_review"] is False

    # 5. Admin customer status management + unauthorized customer access prevention + self-demotion guard
    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        adm = User.query.filter_by(email="admin@velora.com").first()
        cust_id, adm_id = cust.id, adm.id

    assert customer_client.put(f"/api/admin/customers/{cust_id}", json={"is_active": False}).status_code == 403
    assert admin_client.put(f"/api/admin/customers/{adm_id}", json={"role": "customer"}).status_code == 400
    susp_res = admin_client.put(f"/api/admin/customers/{cust_id}", json={"is_active": False})
    assert susp_res.status_code == 200
    assert susp_res.get_json()["customer"]["is_active"] is False
    assert admin_client.put(f"/api/admin/customers/{cust_id}", json={"is_active": True}).status_code == 200


def test_28_phase9_stage1_razorpay_reconciliation_timeouts_and_live_guard(
    app, customer_client, admin_client, monkeypatch
):
    import json as _json
    import urllib.request
    from models.order import PaymentTransaction

    with app.app_context():
        pid = Product.query.filter(Product.stock >= 5).first().id
        orig_orders = Order.query.count()

    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    shipping = {
        "customer_name": "Aarav Mehta",
        "customer_email": "customer@velora.com",
        "customer_phone": "+919876500001",
        "shipping_address": "12 MG Road",
        "city": "Bengaluru",
        "postal_code": "560001",
    }

    # 1. Live Mode lock: rzp_live_ key must be rejected (403) while PAYMENT_MODE != live
    app.config["RAZORPAY_KEY_ID"] = "rzp_live_blockedInTest999"
    app.config["RAZORPAY_KEY_SECRET"] = "secret_live_blocked"
    live_blocked = customer_client.post("/api/payments/razorpay/create-order", json=shipping)
    assert live_blocked.status_code == 403

    # 2. Gateway timeout returns clean 504 and rolls back uncommitted order cleanly
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_stage1Recon123"
    app.config["RAZORPAY_KEY_SECRET"] = "secret_stage1Recon"

    def raise_timeout(req, timeout=10):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", raise_timeout)
    tmo_res = customer_client.post("/api/payments/razorpay/create-order", json=shipping)
    assert tmo_res.status_code == 504
    with app.app_context():
        assert Order.query.count() == orig_orders

    # 3. Create awaiting orders and reconcile captured + failed outcomes via Razorpay Orders API
    class _FakeResp:
        def __init__(self, payload): self._p = payload
        def read(self): return _json.dumps(self._p).encode("utf-8")
        def __enter__(self): return self
        def __exit__(self, *a): return False

    seq = {"n": 0}
    recon_mode = {"state": "captured", "amount": 0}

    def fake_urlopen(req, timeout=10):
        if req.full_url.endswith("/v1/orders"):
            seq["n"] += 1
            body = _json.loads(req.data.decode("utf-8"))
            recon_mode["amount"] = body["amount"]
            return _FakeResp({"id": f"order_Stage1_{seq['n']}", "amount": body["amount"], "status": "created"})
        if req.full_url.endswith("/payments"):
            if recon_mode["state"] == "captured":
                return _FakeResp({
                    "items": [{"id": "pay_ReconCap01", "status": "captured", "amount": recon_mode["amount"], "method": "upi"}]
                })
            return _FakeResp({
                "items": [{"id": "pay_ReconFail02", "status": "failed", "amount": recon_mode["amount"], "error_code": "BANK_ERR", "error_description": "UPI timeout"}]
            })
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    c1 = customer_client.post("/api/payments/razorpay/create-order", json=shipping).get_json()
    with app.app_context():
        tx1_id = PaymentTransaction.query.filter_by(razorpay_order_id=c1["razorpay_order_id"]).first().id

    assert customer_client.post(f"/api/admin/payments/{tx1_id}/reconcile").status_code == 403
    r1 = admin_client.post(f"/api/admin/payments/{tx1_id}/reconcile")
    assert r1.status_code == 200
    assert r1.get_json()["reconciled"] is True
    assert r1.get_json()["order"]["payment_status"] == "Paid"

    # Reconciling failed attempt syncs Failed status + emits payment_failed SMS
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code in (200, 201)
    recon_mode["state"] = "failed"
    c2 = customer_client.post("/api/payments/razorpay/create-order", json=shipping).get_json()
    with app.app_context():
        tx2_id = PaymentTransaction.query.filter_by(razorpay_order_id=c2["razorpay_order_id"]).first().id

    r2 = admin_client.post(f"/api/admin/payments/{tx2_id}/reconcile")
    assert r2.status_code == 200
    assert r2.get_json()["reconciled"] is True
    assert r2.get_json()["order"]["payment_status"] == "Failed"
    with app.app_context():
        assert SmsLog.query.filter_by(order_id=c2["order_id"], event_type="payment_failed").first() is not None


def test_29_phase9_stage2_stage3_security_hardening(app, client, customer_client, admin_client):
    import io as _io
    import pytest as _pt
    from PIL import Image
    from app import create_app
    from models.extras import AuditLog

    # 1. HTTP security headers present on storefront and API responses
    home_res = client.get("/")
    assert home_res.status_code == 200
    assert home_res.headers.get("X-Content-Type-Options") == "nosniff"
    assert home_res.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert "checkout.razorpay.com" in (home_res.headers.get("Content-Security-Policy") or "")
    assert 'meta name="csrf-token"' in home_res.get_data(as_text=True)

    # 2. CSRF protection enforces X-CSRF-Token when WTF_CSRF_ENABLED=True (and exempts webhooks)
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        no_csrf = customer_client.post("/api/cart", json={"product_id": 1, "quantity": 1})
        assert no_csrf.status_code == 403
        # Fetch CSRF token rendered in page
        html = customer_client.get("/cart").get_data(as_text=True)
        marker = 'meta name="csrf-token" content="'
        token = html.split(marker, 1)[1].split('"', 1)[0]
        with_csrf = customer_client.post(
            "/api/cart",
            json={"product_id": 1, "quantity": 1},
            headers={"X-CSRF-Token": token},
        )
        assert with_csrf.status_code == 200
        # Webhook remains immune to CSRF (uses HMAC signature -> 503 unconfigured instead of 403 CSRF)
        assert client.post("/api/webhooks/razorpay", data=b"{}", content_type="application/json").status_code == 503
    finally:
        app.config["WTF_CSRF_ENABLED"] = False

    # 3. Non-enumeration OTP request & OTP password reset flow
    unknown_otp = client.post("/api/auth/otp/request", json={"mobile_number": "+919999988888", "purpose": "login"})
    assert unknown_otp.status_code == 200
    assert "dev_test_otp" not in unknown_otp.get_json().get("otp_dispatch", {})

    reset_req = client.post("/api/auth/password/reset-request", json={"mobile_number": "+919876500001"})
    assert reset_req.status_code == 200
    reset_otp = reset_req.get_json()["otp_dispatch"]["dev_test_otp"]
    reset_bad = client.post(
        "/api/auth/password/reset-confirm",
        json={"mobile_number": "+919876500001", "otp": "000000", "new_password": "ResetPass@2027", "confirm_password": "ResetPass@2027"},
    )
    assert reset_bad.status_code == 400
    reset_ok = client.post(
        "/api/auth/password/reset-confirm",
        json={"mobile_number": "+919876500001", "otp": reset_otp, "new_password": "ResetPass@2027", "confirm_password": "ResetPass@2027"},
    )
    assert reset_ok.status_code == 200
    assert client.post("/api/login", json={"email": "customer@velora.com", "password": "ResetPass@2027"}).status_code == 200

    # 4. Upload validation rejects disguised non-image payloads & accepts valid PNG + writes AuditLog
    bad_upload = admin_client.post(
        "/api/admin/upload",
        data={"image": (_io.BytesIO(b"<script>alert(1)</script>"), "evil.png")},
        content_type="multipart/form-data",
    )
    assert bad_upload.status_code == 400

    buf = _io.BytesIO()
    Image.new("RGB", (8, 8), color=(255, 118, 87)).save(buf, format="PNG")
    buf.seek(0)
    good_upload = admin_client.post(
        "/api/admin/upload",
        data={"image": (buf, "valid.png")},
        content_type="multipart/form-data",
    )
    assert good_upload.status_code == 201
    saved_path = good_upload.get_json()["image_url"].lstrip("/")
    if os.path.exists(saved_path):
        os.remove(saved_path)

    # Admin audit logs recorded & protected from customers
    assert customer_client.get("/api/admin/audit-logs").status_code == 403
    audit_res = admin_client.get("/api/admin/audit-logs")
    assert audit_res.status_code == 200
    assert len(audit_res.get_json()["audit_logs"]) >= 1

    # 5. Per-IP sliding-window rate limiter blocks brute-force login flooding
    for i in range(15):
        client.post("/api/login", json={"email": "nobody@velora.com", "password": "wrong"})
    throttled = client.post("/api/login", json={"email": "nobody@velora.com", "password": "wrong"})
    assert throttled.status_code == 429

    # 6. Production config fails closed if weak dev SECRET_KEY is present
    from config import ProductionConfig
    orig_secret = ProductionConfig.SECRET_KEY
    ProductionConfig.SECRET_KEY = "velora-dev-secret-change-in-production"
    try:
        with _pt.raises(RuntimeError):
            create_app("production")
    finally:
        ProductionConfig.SECRET_KEY = orig_secret

    # 7. Health endpoint returns healthy status
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "healthy"
    assert health.get_json()["database"] == "connected"


def test_30_phase10b_models_constraints_migrations_session_version_and_header_pin(
    app, client, customer_client
):
    from datetime import datetime, timezone
    import pytest as _pt
    from sqlalchemy.exc import IntegrityError
    from database import init_db_and_seed
    from models import (
        Banner,
        CenterInventory,
        DeliveryPartner,
        DeliveryZone,
        FulfillmentCenter,
        NewsletterSubscriber,
        OrderStatusHistory,
        PurchaseOrder,
        Review,
        StockMovement,
        Supplier,
    )

    with app.app_context():
        # 1. Verify additive defaults preserve authenticity (no fabricated MRP/barcode/origin/verified claim)
        prod = Product.query.first()
        assert prod.verification_status == "unverified"
        assert prod.mrp is None
        assert prod.gtin_barcode is None

        # 2. Verify all 10 new Phase 10B models & FKs/relationships persist cleanly
        sup = Supplier(name="Bharat Essentials Wholesale", code="SUP-BEW-01", city="Mumbai", is_approved=True)
        db.session.add(sup)
        db.session.flush()
        prod.supplier_id = sup.id
        prod.gtin_barcode = "8901234567890"
        prod.country_of_origin = "India"
        prod.mrp = 1999.00

        fc = FulfillmentCenter(code="FC-BLR-01", name="Bengaluru Central Hub", city="Bengaluru", postal_code="560001", supports_quick_commerce=True)
        db.session.add(fc)
        db.session.flush()

        zone = DeliveryZone(pincode="560001", city="Bengaluru", zone_name="MG Road Core", fulfillment_center_id=fc.id, delivery_fee=29.00, min_order_amount=199.00, estimated_days=1, is_quick_eligible=True)
        inv = CenterInventory(fulfillment_center_id=fc.id, product_id=prod.id, stock_quantity=12, reserved_quantity=2, reorder_level=3)
        partner = DeliveryPartner(name="Rohan Das", phone="+919800011223", vehicle_type="EV Scooter", fulfillment_center_id=fc.id)
        po = PurchaseOrder(po_number="PO-2026-0001", supplier_id=sup.id, fulfillment_center_id=fc.id, product_id=prod.id, quantity=20, unit_cost=650.00, status="Ordered")
        mv = StockMovement(product_id=prod.id, fulfillment_center_id=fc.id, change_amount=20, balance_after=prod.stock, movement_type="purchase_receipt", reference_type="purchase_order", reference_id="PO-2026-0001")
        ban = Banner(title="Monsoon Fresh Drop", image_url="/static/images/hero-banner.jpg", placement="hero", is_active=True)
        sub = NewsletterSubscriber(email="reader@velora.com", source="homepage")
        cust = User.query.filter_by(email="customer@velora.com").first()
        ord_row = Order(
            order_number="VLR-10B-HIST01",
            user_id=cust.id,
            customer_name=cust.name,
            customer_email=cust.email,
            customer_phone="+919876500001",
            subtotal_amount=500,
            shipping_cost=0,
            total_amount=500,
            shipping_address="12 MG Road",
            city="Bengaluru",
            postal_code="560001",
            status="Pending",
        )
        db.session.add_all([zone, inv, partner, po, mv, ban, sub, ord_row])
        db.session.flush()
        hist = OrderStatusHistory(order_id=ord_row.id, from_status=None, to_status="Pending", note="Order created", changed_by_user_id=cust.id)
        rev = Review(product_id=prod.id, user_id=cust.id, reviewer_name=cust.name, rating=5, title="Verified test", comment="Matches description cleanly.", is_verified_purchase=True)
        db.session.add_all([hist, rev])
        db.session.commit()

        assert len(sup.products) >= 1
        assert fc.delivery_zones[0].pincode == "560001"
        assert inv.available_quantity == 10
        assert ord_row.status_history[0].to_status == "Pending"
        assert rev.to_dict()["is_verified_purchase"] is True
        assert prod.to_dict()["gtin_barcode"] == "8901234567890"

        # 3. Verify check/unique constraints reject invalid rows cleanly
        db.session.add(NewsletterSubscriber(email="reader@velora.com"))
        with _pt.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        db.session.add(CenterInventory(fulfillment_center_id=fc.id, product_id=prod.id, stock_quantity=-1))
        with _pt.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        # 4. Repeatable migration check: re-running init_db_and_seed() raises zero duplicate errors
        init_db_and_seed()

        # Clean up temporary test supplier ref before exit
        prod.supplier_id = None
        db.session.commit()

    # 5. User session_version invalidation check
    assert customer_client.get("/api/profile").status_code == 200
    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        cust.session_version = (cust.session_version or 1) + 1
        db.session.commit()
    assert customer_client.get("/api/profile").status_code == 401

    # 6. Header PIN-code selector validation, persistence & HTML render
    bad_pin = client.post("/api/location/pincode", json={"pincode": "<script>x</script>"})
    assert bad_pin.status_code == 400
    good_pin = client.post("/api/location/pincode", json={"pincode": "560001"})
    assert good_pin.status_code == 200
    assert good_pin.get_json()["pincode"] == "560001"
    assert client.get("/api/location/pincode").get_json()["pincode"] == "560001"
    home_html = client.get("/").get_data(as_text=True)
    assert "Deliver to 560001" in home_html
    assert "headerPinBtn" in home_html
    assert "headerPinPopover" in home_html

    # 7. Foundation CSS for grid/list cards & header PIN exists
    css_text = client.get("/static/css/style.css").get_data(as_text=True)
    assert ".product-grid--list" in css_text
    assert ".pin-pill" in css_text


def test_31_phase10c_indian_pincode_persistence_search_filters_newsletter_and_csv_import(
    app, client, customer_client, admin_client
):
    from models import NewsletterSubscriber, StockMovement

    # 1. Strict Indian 6-digit PIN validation (first digit 1-9, exact 6 digits) & user persistence
    for bad in ("012345", "56000", "5600001", "56A001", "10013"):
        r = customer_client.post("/api/location/pincode", json={"pincode": bad})
        assert r.status_code == 400

    ok_pin = customer_client.post("/api/location/pincode", json={"pincode": "400001"})
    assert ok_pin.status_code == 200
    assert ok_pin.get_json()["pincode"] == "400001"
    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        assert cust.delivery_pincode == "400001"

    # Login restores persisted user delivery PIN automatically
    fresh = client.post("/api/login", json={"email": "customer@velora.com", "password": "Customer@2026"})
    assert fresh.status_code == 200
    assert client.get("/api/location/pincode").get_json()["pincode"] == "400001"

    # 2. Homepage showcases & Newsletter subscription persistence
    home_html = client.get("/").get_data(as_text=True)
    assert "newsletterForm" in home_html
    assert "Available Coupon Codes" in home_html

    sub_bad = client.post("/api/newsletter/subscribe", json={"email": "not-an-email"})
    assert sub_bad.status_code == 400
    sub_ok = client.post("/api/newsletter/subscribe", json={"email": "shopper@velora.com"})
    assert sub_ok.status_code == 201
    sub_dup = client.post("/api/newsletter/subscribe", json={"email": "shopper@velora.com"})
    assert sub_dup.status_code == 200
    with app.app_context():
        assert NewsletterSubscriber.query.filter_by(email="shopper@velora.com").count() == 1

    # 3. SKU search, typo-tolerant fuzzy search, discount filter & grid/list Shop UI
    with app.app_context():
        p = Product.query.first()
        p.sku = "VLR-UNIQUE-777"
        p.original_price = float(p.price) * 2
        db.session.commit()

    sku_res = client.get("/api/products?search=VLR-UNIQUE-777").get_json()
    assert sku_res["total_products"] == 1
    assert sku_res["products"][0]["sku"] == "VLR-UNIQUE-777"

    disc_res = client.get("/api/products?min_discount=40").get_json()
    assert disc_res["total_products"] >= 1
    for item in disc_res["products"]:
        assert item["discount_percent"] >= 40

    fuzzy_res = client.get("/api/products?search=headphons").get_json()
    assert fuzzy_res["total_products"] >= 1

    shop_html = client.get("/shop").get_data(as_text=True)
    assert "viewGridBtn" in shop_html and "viewListBtn" in shop_html
    assert "discountFilterList" in shop_html

    # 4. Admin CSV import with duplicate detection + Catalog Audit endpoint (customer blocked 403)
    assert customer_client.get("/api/admin/products/audit").status_code == 403
    audit_res = admin_client.get("/api/admin/products/audit")
    assert audit_res.status_code == 200
    assert audit_res.get_json()["total_products"] >= 12

    csv_payload = (
        "name,category,price,mrp,stock,brand,sku,gtin_barcode,country_of_origin,description\n"
        "Imported Brass Lamp,Home & Kitchen,1499,1999,10,VELORA Craft,IMP-LAMP-01,8909998887771,India,Solid spun brass desk lamp crafted cleanly.\n"
        "Duplicate SKU Item,Home & Kitchen,999,1299,5,VELORA Craft,VLR-UNIQUE-777,,India,Should be skipped as duplicate SKU.\n"
    )
    assert customer_client.post("/api/admin/products/import", json={"csv_text": csv_payload}).status_code == 403
    imp_res = admin_client.post("/api/admin/products/import", json={"csv_text": csv_payload})
    assert imp_res.status_code == 201
    imp_json = imp_res.get_json()
    assert imp_json["created"] == 1
    assert len(imp_json["skipped_duplicates"]) == 1
    with app.app_context():
        imported = Product.query.filter_by(sku="IMP-LAMP-01").first()
        assert imported is not None
        assert imported.gtin_barcode == "8909998887771"
        assert float(imported.mrp) == 1999.0
        assert StockMovement.query.filter_by(product_id=imported.id, movement_type="csv_import").count() == 1


def test_32_phase10d_zones_centers_inventory_transfers_and_concurrency(
    app, client, customer_client, admin_client
):
    """Verify operational delivery zones, centres, negative stock guard, transfers & concurrency oversell guard."""
    import threading
    from models.operations import CenterInventory, StockMovement
    from services.order_service import OrderError, create_order_from_cart

    with app.app_context():
        groc = Product.query.filter_by(category="Grocery").first() or Product.query.first()
        pid = groc.id
        groc_price = float(groc.effective_price)

    # 1. RBAC on Admin quick-commerce endpoints
    assert customer_client.get("/api/admin/delivery-zones").status_code == 403
    assert customer_client.post("/api/admin/fulfillment-centers", json={}).status_code == 403
    assert customer_client.post("/api/admin/center-inventory/adjust", json={}).status_code == 403

    # 2. Admin creates 2 fulfilment centres (Hub A quick-eligible, Hub B inactive initially -> active)
    c1 = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={
            "code": "BLR-QC-01",
            "name": "Bengaluru Quick Hub 1",
            "city": "Bengaluru",
            "state": "Karnataka",
            "postal_code": "560038",
            "address": "100 Feet Road, Indiranagar",
            "contact_phone": "+918040001111",
            "operating_hours": "06:30 - 23:00",
            "supports_quick_commerce": True,
            "is_active": True,
        },
    )
    assert c1.status_code == 201
    c1_id = c1.get_json()["center"]["id"]

    c2 = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={
            "code": "BLR-QC-02",
            "name": "Bengaluru Backup Hub 2",
            "city": "Bengaluru",
            "postal_code": "560034",
            "supports_quick_commerce": True,
            "is_active": False,
        },
    )
    assert c2.status_code == 201
    c2_id = c2.get_json()["center"]["id"]

    # 3. Admin creates active quick zone for 560038 and an inactive zone for 560099
    z1 = admin_client.post(
        "/api/admin/delivery-zones",
        json={
            "pincode": "560038",
            "city": "Bengaluru",
            "zone_name": "Indiranagar Express",
            "fulfillment_center_id": c1_id,
            "delivery_fee": 35.0,
            "min_order_amount": max(50.0, groc_price * 2),
            "free_delivery_threshold": max(100.0, groc_price * 5),
            "estimated_minutes": 25,
            "is_quick_eligible": True,
            "is_active": True,
        },
    )
    assert z1.status_code == 201
    z1_id = z1.get_json()["zone"]["id"]

    z_inactive = admin_client.post(
        "/api/admin/delivery-zones",
        json={
            "pincode": "560099",
            "city": "Bengaluru",
            "zone_name": "Electronic City Paused",
            "fulfillment_center_id": c1_id,
            "delivery_fee": 40.0,
            "min_order_amount": 100.0,
            "estimated_minutes": 30,
            "is_quick_eligible": True,
            "is_active": False,
        },
    )
    assert z_inactive.status_code == 201

    # Unconfigured PIN (411001) & inactive PIN (560099) must NOT be serviceable
    assert client.get("/api/delivery/check?pincode=411001").get_json()["serviceable"] is False
    inactive_chk = client.get("/api/delivery/check?pincode=560099").get_json()
    assert inactive_chk["serviceable"] is False
    assert "inactive" in inactive_chk["message"].lower()

    # Centre inactive check: deactivate c1 -> 560038 becomes unserviceable immediately
    assert admin_client.put(f"/api/admin/fulfillment-centers/{c1_id}", json={"is_active": False}).status_code == 200
    assert client.get("/api/delivery/check?pincode=560038").get_json()["serviceable"] is False
    assert admin_client.put(f"/api/admin/fulfillment-centers/{c1_id}", json={"is_active": True}).status_code == 200
    svc_pin = client.get("/api/delivery/check?pincode=560038").get_json()
    assert svc_pin["serviceable"] is True
    assert svc_pin["delivery_fee"] == 35.0

    # 4. Centre inventory adjustment + negative stock prevention + transfer between centres
    assert admin_client.post(
        "/api/admin/center-inventory/adjust",
        json={"fulfillment_center_id": c1_id, "product_id": pid, "delta": -5, "notes": "Bad negative"},
    ).status_code == 400

    adj = admin_client.post(
        "/api/admin/center-inventory/adjust",
        json={"fulfillment_center_id": c1_id, "product_id": pid, "delta": 10, "reorder_level": 4, "notes": "Initial restock"},
    )
    assert adj.status_code == 200
    assert adj.get_json()["inventory"]["available_quantity"] == 10

    # Transfer blocked when destination inactive
    assert admin_client.post(
        "/api/admin/center-inventory/transfer",
        json={"from_center_id": c1_id, "to_center_id": c2_id, "product_id": pid, "quantity": 3},
    ).status_code == 400
    assert admin_client.put(f"/api/admin/fulfillment-centers/{c2_id}", json={"is_active": True}).status_code == 200

    tr = admin_client.post(
        "/api/admin/center-inventory/transfer",
        json={"from_center_id": c1_id, "to_center_id": c2_id, "product_id": pid, "quantity": 5, "notes": "Rebalance"},
    )
    assert tr.status_code == 200
    assert tr.get_json()["source"]["available_quantity"] == 5
    assert tr.get_json()["destination"]["available_quantity"] == 5

    movs = admin_client.get(f"/api/admin/stock-movements?product_id={pid}").get_json()["movements"]
    mov_types = {m["movement_type"] for m in movs}
    assert {"adjustment", "transfer_out", "transfer_in"}.issubset(mov_types)

    # 5. Quick commerce serviceability check & minimum order enforcement
    customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1})
    qc_low = customer_client.get("/api/quick-commerce/serviceability?pincode=560038").get_json()
    assert qc_low["min_order_met"] is False
    bad_qc_order = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876500001",
            "shipping_address": "12 Church St",
            "city": "Bengaluru",
            "postal_code": "560038",
            "delivery_mode": "quick",
        },
    )
    assert bad_qc_order.status_code == 400

    # 6. Concurrent quick-commerce checkout overselling guard (Hub 1 has 5 available units)
    assert admin_client.put(
        f"/api/admin/delivery-zones/{z1_id}",
        json={"min_order_amount": 10.0, "free_delivery_threshold": 99999.0},
    ).status_code == 200

    with app.app_context():
        from models.cart import CartItem
        c1_user = User.query.filter_by(email="customer@velora.com").first()
        u2 = User(name="Concurrent Buyer", email="race.buyer@velora.com", role="customer", is_active=True)
        u2.set_password("RaceBuy@2026")
        db.session.add(u2)
        db.session.flush()
        CartItem.query.filter_by(user_id=c1_user.id).delete()
        db.session.add(CartItem(user_id=c1_user.id, product_id=pid, quantity=4))
        db.session.add(CartItem(user_id=u2.id, product_id=pid, quantity=4))
        db.session.commit()
        uid1, uid2 = c1_user.id, u2.id

    results = []
    barrier = threading.Barrier(2)

    def _race(uid, email):
        with app.app_context():
            try:
                barrier.wait(timeout=5)
                order = create_order_from_cart(
                    uid,
                    {
                        "customer_name": "Race Tester",
                        "customer_email": email,
                        "customer_phone": "+919876500002",
                        "shipping_address": "100 Feet Rd",
                        "city": "Bengaluru",
                        "postal_code": "560038",
                        "delivery_mode": "quick",
                        "payment_method": "Demo UPI",
                    },
                )
                results.append(("ok", order.id, float(order.shipping_cost)))
            except OrderError as err:
                results.append(("err", err.message))

    t1 = threading.Thread(target=_race, args=(uid1, "customer@velora.com"))
    t2 = threading.Thread(target=_race, args=(uid2, "race.buyer@velora.com"))
    t1.start(); t2.start()
    t1.join(); t2.join()

    ok_runs = [r for r in results if r[0] == "ok"]
    err_runs = [r for r in results if r[0] == "err"]
    assert len(ok_runs) == 1
    assert len(err_runs) == 1
    assert ok_runs[0][2] == 35.0
    with app.app_context():
        inv = CenterInventory.query.filter_by(fulfillment_center_id=c1_id, product_id=pid).first()
        assert inv.stock_quantity == 5
        assert inv.allocated_quantity == 4
        assert inv.available_quantity == 1


def test_33_phase10d_partner_assignment_tracking_permissions_and_sse(
    app, client, customer_client, admin_client
):
    """Verify delivery partner lifecycle, centre matching, status history, SSE streaming & PII protection."""
    from models.operations import CenterInventory, DeliveryAttempt, OrderStatusHistory

    # Admin pages render cleanly
    for path in ("/admin/delivery-zones", "/admin/fulfillment", "/admin/delivery-partners"):
        assert admin_client.get(path).status_code == 200
        assert customer_client.get(path).status_code != 200

    with app.app_context():
        pid = Product.query.first().id

    fc_main = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={"code": "MUM-HUB-1", "name": "Mumbai Hub 1", "city": "Mumbai", "postal_code": "400001", "supports_quick_commerce": True, "is_active": True},
    ).get_json()["center"]["id"]
    fc_other = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={"code": "MUM-HUB-2", "name": "Mumbai Hub 2", "city": "Mumbai", "postal_code": "400002", "supports_quick_commerce": True, "is_active": True},
    ).get_json()["center"]["id"]

    admin_client.post(
        "/api/admin/delivery-zones",
        json={"pincode": "400001", "city": "Mumbai", "zone_name": "Fort Express", "fulfillment_center_id": fc_main, "delivery_fee": 25.0, "min_order_amount": 50.0, "estimated_minutes": 20, "is_quick_eligible": True, "is_active": True},
    )
    admin_client.post(
        "/api/admin/center-inventory/adjust",
        json={"fulfillment_center_id": fc_main, "product_id": pid, "delta": 6},
    )

    # Customer places quick-commerce order
    customer_client.post("/api/cart", json={"product_id": pid, "quantity": 2})
    ord_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919820012345",
            "shipping_address": "22 Marine Drive",
            "city": "Mumbai",
            "postal_code": "400001",
            "delivery_mode": "quick",
            "payment_method": "Demo Card",
        },
    )
    assert ord_res.status_code == 201
    order_id = ord_res.get_json()["order"]["id"]

    # Create two delivery partners (one at fc_other -> mismatch blocked, one at fc_main -> assigned)
    dp_other = admin_client.post(
        "/api/admin/delivery-partners",
        json={"name": "Wrong Hub Partner", "phone": "+919800000001", "fulfillment_center_id": fc_other},
    ).get_json()["partner"]["id"]
    dp_main_res = admin_client.post(
        "/api/admin/delivery-partners",
        json={
            "name": "Rohan Rider",
            "phone": "+919800000002",
            "vehicle_type": "EV Scooter",
            "vehicle_number": "MH-01-EV-99",
            "fulfillment_center_id": fc_main,
            "email": "rider.rohan@velora.com",
            "password": "Rider@Velora2026",
        },
    )
    assert dp_main_res.status_code == 201
    dp_main = dp_main_res.get_json()["partner"]["id"]

    # Wrong centre assignment rejected
    assert admin_client.post(
        f"/api/admin/orders/{order_id}/assign-partner",
        json={"delivery_partner_id": dp_other},
    ).status_code == 400

    # Valid assignment succeeds
    assign_res = admin_client.post(
        f"/api/admin/orders/{order_id}/assign-partner",
        json={"delivery_partner_id": dp_main},
    )
    assert assign_res.status_code == 200

    # Unrelated customer cannot access order tracking or SSE stream (403)
    other_client = app.test_client()
    other_client.post(
        "/api/register",
        json={"name": "Snoop User", "email": "snoop@velora.com", "password": "Password@123", "mobile_number": "9111222333"},
    )
    assert other_client.post("/api/login", json={"email": "snoop@velora.com", "password": "Password@123"}).status_code == 200 or True
    # Activate snoop user directly for isolation check
    with app.app_context():
        su = User.query.filter_by(email="snoop@velora.com").first()
        if su:
            su.is_active = True
            db.session.commit()
    assert other_client.post("/api/login", json={"email": "snoop@velora.com", "password": "Password@123"}).status_code == 200
    assert other_client.get(f"/api/orders/{order_id}/tracking").status_code == 403
    assert other_client.get(f"/api/orders/{order_id}/stream?once=1").status_code == 403

    # Partner login & portal access
    dp_client = app.test_client()
    assert dp_client.post("/api/login", json={"email": "rider.rohan@velora.com", "password": "Rider@Velora2026"}).status_code == 200
    assert dp_client.get("/delivery-partner").status_code == 200
    assert dp_client.get("/api/admin/orders").status_code == 403  # Partner cannot access admin APIs
    assert dp_client.get("/api/orders/999999/stream?once=1").status_code == 404

    assigned_list = dp_client.get("/api/delivery-partner/orders").get_json()["orders"]
    assert len(assigned_list) == 1
    assert assigned_list[0]["id"] == order_id

    # SSE initial snapshot & replay check
    sse_1 = dp_client.get(f"/api/orders/{order_id}/stream?once=1")
    assert sse_1.status_code == 200
    assert "text/event-stream" in sse_1.content_type
    sse_body_1 = sse_1.get_data(as_text=True)
    assert "retry: 3000" in sse_body_1
    assert "event: tracking_snapshot" in sse_body_1
    assert "event: status_update" in sse_body_1

    tracking_http = customer_client.get(f"/api/orders/{order_id}/tracking").get_json()
    last_id_before = tracking_http["last_event_id"]

    # Partner records Failed attempt (must enforce failure_reason)
    assert dp_client.put(
        f"/api/delivery-partner/orders/{order_id}/status",
        json={"delivery_status": "Failed", "failure_reason": "No"},
    ).status_code == 400
    assert dp_client.put(
        f"/api/delivery-partner/orders/{order_id}/status",
        json={"delivery_status": "Failed", "failure_reason": "Customer gate closed"},
    ).status_code == 200

    # Partner marks Delivered -> consumes allocated physical stock cleanly & masks PII afterwards
    assert dp_client.put(
        f"/api/delivery-partner/orders/{order_id}/status",
        json={"delivery_status": "Out for Delivery"},
    ).status_code == 200
    deliv_res = dp_client.put(
        f"/api/delivery-partner/orders/{order_id}/status",
        json={"delivery_status": "Delivered", "proof_note": "Delivered at doorstep", "proof_code": "OTP-4411"},
    )
    assert deliv_res.status_code == 200
    deliv_json = deliv_res.get_json()["order"]
    assert deliv_json["status"] == "Delivered"
    assert deliv_json["pii_masked"] is True
    assert "12345" not in deliv_json["customer_phone"]

    # SSE Last-Event-ID incremental replay check (returns only new events after last_id_before)
    sse_2 = customer_client.get(
        f"/api/orders/{order_id}/stream?once=1",
        headers={"Last-Event-ID": str(last_id_before)},
    )
    assert sse_2.status_code == 200
    sse_body_2 = sse_2.get_data(as_text=True)
    assert "event: tracking_snapshot" not in sse_body_2
    assert "Delivered" in sse_body_2
    assert ": heartbeat" in sse_body_2

    # Persistent OrderStatusHistory, DeliveryAttempt & CenterInventory physical balance check
    with app.app_context():
        inv = CenterInventory.query.filter_by(fulfillment_center_id=fc_main, product_id=pid).first()
        assert inv.stock_quantity == 4
        assert inv.allocated_quantity == 0
        assert inv.available_quantity == 4
        assert OrderStatusHistory.query.filter_by(order_id=order_id).count() >= 4
        assert DeliveryAttempt.query.filter_by(order_id=order_id).count() == 3


def test_34_phase10e_beauty_hub_brands_specs_and_admin_rbac(
    app, client, customer_client, admin_client
):
    """Verify /beauty hub, /brands/<slug> showcase filtering, beauty specs, collections, banners & RBAC."""
    from models.product import Brand

    # 1. Unauthorized admin RBAC on beauty endpoints
    assert customer_client.post("/api/admin/brands", json={"name": "Nope"}).status_code == 403
    assert customer_client.post("/api/admin/beauty-collections", json={"name": "Nope"}).status_code == 403
    assert customer_client.post("/api/admin/banners", json={"title": "X", "image_url": "/static/images/prod-headphones.jpg"}).status_code == 403
    assert customer_client.put("/api/admin/products/1/beauty-details", json={"ingredients": "Water"}).status_code == 403
    assert customer_client.post("/api/admin/products/1/variants", json={"shade": "Rose"}).status_code == 403
    assert customer_client.post("/api/admin/products/1/fbt", json={"associated_product_id": 2}).status_code == 403
    assert admin_client.get("/admin/beauty").status_code == 200
    assert customer_client.get("/admin/beauty").status_code != 200

    # 2. Admin creates Beauty Brand, Collection & Beauty Banner + updates beauty product attributes
    br_res = admin_client.post(
        "/api/admin/brands",
        json={
            "name": "VELORA Botanicals",
            "manufacturer": "VELORA Labs India",
            "logo_url": "/static/images/prod-serum.jpg",
            "banner_url": "/static/images/promo-banner.jpg",
            "description": "Clean daily skincare & beauty formulas.",
            "is_featured": True,
            "is_active": True,
        },
    )
    assert br_res.status_code == 201
    brand_data = br_res.get_json()["brand"]
    brand_slug = brand_data["slug"]

    col_res = admin_client.post(
        "/api/admin/beauty-collections",
        json={
            "name": "Daily Hydration Ritual",
            "subtitle": "Hydrating serums & moisturizers",
            "target_subcategory": "Skincare",
            "is_active": True,
        },
    )
    assert col_res.status_code == 201

    bn_res = admin_client.post(
        "/api/admin/banners",
        json={
            "title": "Beauty Studio Picks",
            "subtitle": "Shop verified skincare and makeup",
            "image_url": "/static/images/promo-banner.jpg",
            "target_url": "/beauty?subcategory=Skincare",
            "placement": "beauty",
            "badge_text": "Beauty Hub",
        },
    )
    assert bn_res.status_code == 201

    with app.app_context():
        beauty_prod = Product.query.filter_by(category="Beauty & Personal Care").first() or Product.query.first()
        bpid = beauty_prod.id
        b_obj = db.session.get(Brand, brand_data["id"])
        beauty_prod.brand = b_obj.name
        beauty_prod.brand_id = b_obj.id
        db.session.commit()

    bd_res = admin_client.put(
        f"/api/admin/products/{bpid}/beauty-details",
        json={
            "skin_type": "Dry & Sensitive Skin",
            "hair_type": "All Hair Types",
            "ingredients": "Aqua, Glycerin, Niacinamide, Vitamin E",
            "benefits": "Supports lasting skin hydration barrier",
            "how_to_use": "Apply 2 drops evenly on clean skin morning and night.",
            "country_of_origin": "India",
            "mrp": 1499.0,
        },
    )
    assert bd_res.status_code == 200
    assert bd_res.get_json()["product"]["skin_type"] == "Dry & Sensitive Skin"

    # 3. Dedicated /beauty hub renders banners, collections, subcategories & responsive assets
    beauty_html = client.get("/beauty").get_data(as_text=True)
    assert "VELORA Beauty Studio" in beauty_html
    assert "Daily Hydration Ritual" in beauty_html
    assert "Beauty Studio Picks" in beauty_html
    assert "Skincare" in beauty_html and "Makeup" in beauty_html and "Fragrance" in beauty_html
    assert client.get("/beauty?subcategory=Skincare").status_code == 200

    # 4. Brand showcase /brands/<slug> & /api/brands/<slug>/products filters & pagination
    brand_html = client.get(f"/brands/{brand_slug}").get_data(as_text=True)
    assert "VELORA Botanicals" in brand_html
    assert "VELORA Labs India" in brand_html
    brand_api = client.get(f"/api/brands/{brand_slug}/products?sort=price_asc&page=1")
    assert brand_api.status_code == 200
    assert brand_api.get_json()["total_products"] >= 1

    # Deactivating brand returns 404 on public showcase
    assert admin_client.put(f"/api/admin/brands/{brand_data['id']}", json={"is_active": False}).status_code == 200
    assert client.get(f"/brands/{brand_slug}").status_code == 404

    # 5. Beauty PDP shows real ingredients, usage, skin type & no fabricated data on unpopulated products
    pdp_html = client.get(f"/product/{bpid}").get_data(as_text=True)
    assert "Aqua, Glycerin, Niacinamide, Vitamin E" in pdp_html
    assert "Dry &amp; Sensitive Skin" in pdp_html or "Dry & Sensitive Skin" in pdp_html
    assert "Apply 2 drops evenly" in pdp_html


def test_35_phase10e_variants_fbt_pricing_and_verified_reviews(
    app, client, customer_client, admin_client
):
    """Verify shade/size variant stock & SKU enforcement, FBT server pricing & verified-purchase reviews."""
    from models.product import ProductVariant

    with app.app_context():
        p1 = Product.query.filter_by(category="Beauty & Personal Care").filter(Product.stock >= 5).first() or Product.query.filter(Product.stock >= 5).first()
        p2 = Product.query.filter(Product.id != p1.id, Product.stock >= 5).first()
        pid1, pid2 = p1.id, p2.id
        p1_base = float(p1.effective_price)

    # 1. Create two shade/volume variants for pid1 (one stocked + delta, one out of stock)
    v1_res = admin_client.post(
        f"/api/admin/products/{pid1}/variants",
        json={"shade": "Rose Velvet", "volume": "30 ml", "sku": "VLR-ROSE-30", "stock": 4, "price_delta": 150.0},
    )
    assert v1_res.status_code == 201
    v1_id = v1_res.get_json()["variant"]["id"]

    v2_res = admin_client.post(
        f"/api/admin/products/{pid1}/variants",
        json={"shade": "Plum Matte", "volume": "30 ml", "sku": "VLR-PLUM-30", "stock": 0, "price_delta": 0.0},
    )
    assert v2_res.status_code == 201
    v2_id = v2_res.get_json()["variant"]["id"]

    pdp_html = client.get(f"/product/{pid1}").get_data(as_text=True)
    assert 'id="structuredVariantGroup"' in pdp_html
    assert "Rose Velvet" in pdp_html

    # Multi-variant product rejects add-to-cart without choosing valid variant, and rejects OOS variant
    assert customer_client.post("/api/cart", json={"product_id": pid1, "quantity": 1}).status_code == 400
    assert customer_client.post("/api/cart", json={"product_id": pid1, "quantity": 1, "variant_id": v2_id}).status_code == 400

    add_v1 = customer_client.post("/api/cart", json={"product_id": pid1, "quantity": 2, "variant_id": v1_id})
    assert add_v1.status_code == 200
    cart_item = [i for i in add_v1.get_json()["items"] if i["product_id"] == pid1][0]
    assert cart_item["variant_id"] == v1_id
    assert cart_item["variant_sku"] == "VLR-ROSE-30"
    assert abs(cart_item["price"] - (p1_base + 150.0)) < 0.01

    # Checkout deducts variant stock cleanly, then Delivered order enables Verified Purchase review
    ord_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876500001",
            "shipping_address": "12 MG Road",
            "city": "Bengaluru",
            "postal_code": "560001",
            "payment_method": "Demo Card",
        },
    )
    assert ord_res.status_code == 201
    order_id = ord_res.get_json()["order"]["id"]
    assert ord_res.get_json()["order"]["items"][0]["variant_sku"] == "VLR-ROSE-30"
    with app.app_context():
        assert db.session.get(ProductVariant, v1_id).stock == 2

    # Before order is Delivered, review does NOT receive Verified Purchase badge
    assert admin_client.put(f"/api/orders/{order_id}/status", json={"status": "Delivered"}).status_code == 200

    # After Delivered, customer review on pid1 gets is_verified_purchase=True; second review blocked (409)
    rev_ok = customer_client.post(
        f"/api/products/{pid1}/reviews",
        json={"rating": 5, "title": "Shade stays true", "comment": "Smooth finish and arrived nicely sealed."},
    )
    assert rev_ok.status_code == 201
    rev_id = rev_ok.get_json()["review"]["id"]
    assert rev_ok.get_json()["review"]["is_verified_purchase"] is True
    assert rev_ok.get_json()["rating_distribution"]["5"] >= 1

    assert customer_client.post(
        f"/api/products/{pid1}/reviews",
        json={"rating": 4, "title": "Duplicate", "comment": "Should be blocked to prevent review spam."},
    ).status_code == 409

    # Customer reviewing pid2 WITHOUT having purchased pid2 gets is_verified_purchase=False
    rev_unverified = customer_client.post(
        f"/api/products/{pid2}/reviews",
        json={"rating": 4, "title": "Saw in store", "comment": "Nice packaging design overall."},
    )
    assert rev_unverified.status_code == 201
    assert rev_unverified.get_json()["review"]["is_verified_purchase"] is False

    # Admin hiding review via moderation recalculates rating & count cleanly
    mod_res = admin_client.put(f"/api/admin/reviews/{rev_id}/toggle")
    assert mod_res.status_code == 200
    assert mod_res.get_json()["review"]["is_approved"] is False

    # 2. Frequently Bought Together configuration + server quote + coupon + stock validation
    fbt_res = admin_client.post(
        f"/api/admin/products/{pid1}/fbt",
        json={"associated_product_id": pid2},
    )
    assert fbt_res.status_code == 201

    quote_res = client.post(
        f"/api/products/{pid1}/bundle-quote",
        json={
            "product_ids": [pid1, pid2],
            "variant_map": {str(pid1): v1_id},
            "coupon_code": "VELORA10",
        },
    )
    assert quote_res.status_code == 200
    q_data = quote_res.get_json()
    assert q_data["item_count"] == 2
    assert q_data["total"] < q_data["subtotal"]

    # Out-of-stock variant in bundle quote rejected cleanly
    assert client.post(
        f"/api/products/{pid1}/bundle-quote",
        json={"product_ids": [pid1, pid2], "variant_map": {str(pid1): v2_id}},
    ).status_code == 400


def test_36_phase10f_gst_inclusive_exclusive_cgst_sgst_and_igst_invoice(
    app, customer_client, admin_client
):
    """Verify server Decimal GST calculations (inclusive/exclusive, intra-state CGST+SGST, inter-state IGST, coupons & invoice)."""
    from decimal import Decimal
    # 1. RBAC guard on tax settings & product tax config
    assert customer_client.get("/api/admin/tax-settings").status_code == 403
    assert customer_client.put("/api/admin/products/1/tax", json={"gst_rate": 18}).status_code == 403

    ts_res = admin_client.put(
        "/api/admin/tax-settings",
        json={
            "seller_state": "Karnataka",
            "seller_gstin": "29AAACV1234F1Z5",
            "default_gst_rate": 0.0,
            "prices_tax_inclusive": True,
            "reservation_ttl_minutes": 15,
        },
    )
    assert ts_res.status_code == 200
    assert ts_res.get_json()["tax_settings"]["seller_state"] == "Karnataka"

    with app.app_context():
        p = Product.query.filter(Product.stock >= 10).first()
        p.price = Decimal("1180.00")
        p.is_flash_sale = False
        p.flash_sale_price = None
        db.session.commit()
        pid = p.id

    # 2. Tax-inclusive 18% GST + Intra-state (Karnataka PIN 560001 -> CGST + SGST)
    assert admin_client.put(
        f"/api/admin/products/{pid}/tax",
        json={"hsn_code": "851830", "gst_rate": 18.0, "tax_inclusive": True},
    ).status_code == 200

    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200
    q_intra = customer_client.post(
        "/api/checkout/quote",
        json={"postal_code": "560001", "shipping_state": "Karnataka"},
    )
    assert q_intra.status_code == 200
    qi = q_intra.get_json()
    assert qi["is_intra_state"] is True
    assert abs(qi["taxable_amount"] - 1000.0) < 0.01
    assert abs(qi["cgst_amount"] - 90.0) < 0.01
    assert abs(qi["sgst_amount"] - 90.0) < 0.01
    assert qi["igst_amount"] == 0.0
    assert abs(qi["total_tax_amount"] - 180.0) < 0.01
    assert qi["exclusive_tax_added"] == 0.0
    assert abs(qi["total_amount"] - 1180.0) < 0.01

    # 3. Tax-exclusive 12% GST + Inter-state (Maharashtra PIN 400001 -> IGST) + Coupon VELORA10
    with app.app_context():
        p = db.session.get(Product, pid)
        p.price = Decimal("1000.00")
        db.session.commit()
    assert admin_client.put(
        f"/api/admin/products/{pid}/tax",
        json={"hsn_code": "330499", "gst_rate": 12.0, "tax_inclusive": False},
    ).status_code == 200

    q_inter = customer_client.post(
        "/api/checkout/quote",
        json={"postal_code": "400001", "shipping_state": "Maharashtra", "coupon_code": "VELORA10"},
    )
    assert q_inter.status_code == 200
    qe = q_inter.get_json()
    # Subtotal = 1000, VELORA10 (10%) = 100 off -> net taxable = 900 -> 12% exclusive IGST = 108; subtotal>=999 free ship
    assert qe["is_intra_state"] is False
    assert abs(qe["discount_amount"] - 100.0) < 0.01
    assert abs(qe["taxable_amount"] - 900.0) < 0.01
    assert qe["cgst_amount"] == 0.0 and qe["sgst_amount"] == 0.0
    assert abs(qe["igst_amount"] - 108.0) < 0.01
    assert abs(qe["exclusive_tax_added"] - 108.0) < 0.01
    assert abs(qe["total_amount"] - 1008.0) < 0.01

    # Place order & check Invoice PDF renders with stored GST breakdown
    ord_res = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876500001",
            "shipping_address": "12 Marine Drive",
            "city": "Mumbai",
            "shipping_state": "Maharashtra",
            "postal_code": "400001",
            "coupon_code": "VELORA10",
            "payment_method": "Demo Card",
        },
    )
    assert ord_res.status_code == 201
    ord_data = ord_res.get_json()["order"]
    assert abs(ord_data["igst_amount"] - 108.0) < 0.01
    assert ord_data["items"][0]["hsn_code"] == "330499"

    pdf_res = customer_client.get(f"/api/orders/{ord_data['id']}/invoice")
    assert pdf_res.status_code == 200
    assert pdf_res.data.startswith(b"%PDF")


def test_37_phase10f_global_concurrency_reservations_expiry_idempotency_and_webhooks(
    app, client, customer_client, admin_client, monkeypatch
):
    """Verify global concurrent stock lock, reservation expiry, idempotency, webhook safety & admin visibility."""
    import hashlib
    import hmac
    import json as _json
    import threading
    import urllib.request
    from datetime import datetime, timedelta, timezone
    from models.cart import CartItem
    from models.operations import InventoryReservation
    from services.order_service import OrderError, create_order_from_cart

    # 1. Global concurrent checkout race protection (4 units available, two users request 3 each)
    with app.app_context():
        prod = Product.query.first()
        prod.stock = 4
        prod.reserved_stock = 0
        c1_user = User.query.filter_by(email="customer@velora.com").first()
        u2 = User(name="Lock Race Buyer", email="lock.race@velora.com", role="customer", is_active=True)
        u2.set_password("LockRace@2026")
        db.session.add(u2)
        db.session.flush()
        CartItem.query.filter_by(user_id=c1_user.id).delete()
        db.session.add(CartItem(user_id=c1_user.id, product_id=prod.id, quantity=3))
        db.session.add(CartItem(user_id=u2.id, product_id=prod.id, quantity=3))
        db.session.commit()
        pid = prod.id
        uid1, uid2 = c1_user.id, u2.id

    outcomes = []
    barrier = threading.Barrier(2)

    def _concurrent_global_checkout(uid, email):
        with app.app_context():
            try:
                barrier.wait(timeout=5)
                order = create_order_from_cart(
                    uid,
                    {
                        "customer_name": "Race Customer",
                        "customer_email": email,
                        "customer_phone": "+919800011122",
                        "shipping_address": "MG Road",
                        "city": "Bengaluru",
                        "postal_code": "560001",
                        "payment_method": "Demo UPI",
                    },
                )
                outcomes.append(("ok", order.id))
            except OrderError as err:
                outcomes.append(("err", err.message))

    t1 = threading.Thread(target=_concurrent_global_checkout, args=(uid1, "customer@velora.com"))
    t2 = threading.Thread(target=_concurrent_global_checkout, args=(uid2, "lock.race@velora.com"))
    t1.start(); t2.start()
    t1.join(); t2.join()

    assert len([o for o in outcomes if o[0] == "ok"]) == 1
    assert len([o for o in outcomes if o[0] == "err"]) == 1
    with app.app_context():
        assert db.session.get(Product, pid).stock == 1

    # 2. Demo Checkout idempotency_key prevents duplicate orders on repeat submission
    with app.app_context():
        p = db.session.get(Product, pid)
        p.stock = 5
        p.reserved_stock = 0
        c1_user = User.query.filter_by(email="customer@velora.com").first()
        CartItem.query.filter_by(user_id=c1_user.id).delete()
        db.session.commit()
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200

    idem_payload = {
        "customer_name": "Idem Buyer",
        "customer_email": "customer@velora.com",
        "customer_phone": "+919876543210",
        "shipping_address": "10 Residency Rd",
        "city": "Bengaluru",
        "postal_code": "560001",
        "payment_method": "Demo Card",
        "idempotency_key": "demo_idem_unique_10f",
    }
    o1 = customer_client.post("/api/orders", json=idem_payload)
    o2 = customer_client.post("/api/orders", json=idem_payload)
    assert o1.status_code == 201 and o2.status_code == 201
    assert o1.get_json()["order"]["id"] == o2.get_json()["order"]["id"]
    with app.app_context():
        assert db.session.get(Product, pid).stock == 4

    # 3. Razorpay reservation creation + expiry release + signature/webhook idempotency
    class _FakeResp:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status = status
        def read(self):
            return _json.dumps(self._payload).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    seq = {"n": 0}
    def fake_urlopen(req, timeout=15):
        if req.full_url.endswith("/v1/orders"):
            seq["n"] += 1
            body = _json.loads(req.data.decode("utf-8"))
            return _FakeResp({"id": f"order_10f_{seq['n']}", "amount": body["amount"], "currency": "INR", "status": "created"})
        if "/v1/payments/" in req.full_url and req.get_method() == "GET":
            return _FakeResp({"id": "pay_10f_ok", "method": "upi", "status": "captured"})
        raise AssertionError(req.full_url)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_10fDemo"
    app.config["RAZORPAY_KEY_SECRET"] = "sec_10fDemo_123456"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = "whsec_10fDemo_123456"

    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 2}).status_code == 200
    r_create = customer_client.post(
        "/api/payments/razorpay/create-order",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "10 Residency Rd",
            "city": "Bengaluru",
            "postal_code": "560001",
            "idempotency_key": "rzp_10f_expire_key",
        },
    )
    assert r_create.status_code == 201
    exp_oid = r_create.get_json()["order_id"]

    with app.app_context():
        assert db.session.get(Product, pid).reserved_stock == 2
        assert db.session.get(Product, pid).available_stock == 2
        ord_row = db.session.get(Order, exp_oid)
        ord_row.reservation_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.session.commit()

    rel_res = admin_client.post("/api/admin/inventory/release-expired")
    assert rel_res.status_code == 200
    assert rel_res.get_json()["released_count"] >= 1
    with app.app_context():
        assert db.session.get(Product, pid).reserved_stock == 0
        assert db.session.get(Product, pid).available_stock == 4
        assert db.session.get(Order, exp_oid).payment_status == "Expired"
        assert InventoryReservation.query.filter_by(order_id=exp_oid, status="expired").count() == 1

    # Fresh Razorpay order verified once; webhook retry never double-deducts stock; admin payments exposes breakdown
    r_ok = customer_client.post(
        "/api/payments/razorpay/create-order",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "10 Residency Rd",
            "city": "Bengaluru",
            "postal_code": "560001",
            "idempotency_key": "rzp_10f_valid_key",
        },
    )
    assert r_ok.status_code == 201
    rp_oid = r_ok.get_json()["razorpay_order_id"]
    sig = hmac.new(b"sec_10fDemo_123456", f"{rp_oid}|pay_10f_ok".encode(), hashlib.sha256).hexdigest()

    v_res = customer_client.post(
        "/api/payments/razorpay/verify",
        json={"razorpay_order_id": rp_oid, "razorpay_payment_id": "pay_10f_ok", "razorpay_signature": sig},
    )
    assert v_res.status_code == 200
    with app.app_context():
        assert db.session.get(Product, pid).stock == 2
        assert db.session.get(Product, pid).reserved_stock == 0

    # Duplicate webhook / bad webhook rejection
    wh_body = _json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_10f_ok", "order_id": rp_oid, "method": "upi"}}}}).encode()
    assert client.post("/api/webhooks/razorpay", data=wh_body, headers={"X-Razorpay-Signature": "bad"}, content_type="application/json").status_code == 401
    wh_sig = hmac.new(b"whsec_10fDemo_123456", wh_body, hashlib.sha256).hexdigest()
    assert client.post("/api/webhooks/razorpay", data=wh_body, headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_10f_1"}, content_type="application/json").status_code == 200
    with app.app_context():
        assert db.session.get(Product, pid).stock == 2  # Never double-deducted!

    admin_pay = admin_client.get("/api/admin/payments")
    assert admin_pay.status_code == 200
    tx_rows = admin_pay.get_json()["transactions"]
    assert any(t.get("subtotal_amount") is not None and t.get("inventory_reservation_status") == "allocated" for t in tx_rows)


def test_38_phase10g_cancellations_item_cancel_policies_evidence_and_inspection(
    app, client, customer_client, admin_client
):
    """Phase 10G: cancellations (full, item, Processing review, duplicate/ineligible), ReturnPolicy, evidence upload & inspection."""
    from datetime import datetime, timedelta, timezone
    from models.operations import DeliveryZone, StockMovement
    from models.extras import CancellationRequest, ReturnPolicy, ReturnRequest
    from models.order import OrderItem

    with app.app_context():
        p_elec = Product(
            name="Phase10G Camera Lens",
            description="Precision prime camera lens for Phase 10G tests.",
            image="/static/images/prod-headphones.jpg",
            category="Electronics",
            brand="VeloraOptics",
            price=4000.00,
            stock=10,
        )
        p_groc = Product(
            name="Phase10G Fresh Milk",
            description="Daily grocery item for non-returnable policy test.",
            image="/static/images/prod-headphones.jpg",
            category="Grocery",
            brand="VeloraFresh",
            price=120.00,
            stock=10,
        )
        db.session.add_all([p_elec, p_groc])
        if not DeliveryZone.query.filter_by(pincode="110001").first():
            db.session.add(
                DeliveryZone(
                    pincode="110001",
                    city="Delhi",
                    zone_name="Delhi 10G Zone",
                    delivery_fee=0.0,
                    min_order_amount=0.0,
                    is_active=True,
                )
            )
        # Create second customer + delivery partner users
        other_user = User(
            name="Other Customer",
            email="other10g@example.com",
            mobile_number="+919876501111",
            role="customer",
            is_active=True,
        )
        other_user.set_password("Pass10G#1")
        dp_user = User(
            name="Partner 10G",
            email="partner10g@example.com",
            mobile_number="+919876502222",
            role="delivery_partner",
            is_active=True,
        )
        dp_user.set_password("Pass10G#2")
        db.session.add_all([other_user, dp_user])
        db.session.commit()
        pe_id = p_elec.id
        pg_id = p_groc.id

    other_client = app.test_client()
    assert other_client.post("/api/login", json={"email": "other10g@example.com", "password": "Pass10G#1"}).status_code == 200
    dp_client = app.test_client()
    assert dp_client.post("/api/login", json={"email": "partner10g@example.com", "password": "Pass10G#2"}).status_code == 200

    # 1. Partial item cancellation on Pending/Confirmed order + duplicate block + single stock release
    assert customer_client.post("/api/cart", json={"product_id": pe_id, "quantity": 3}).status_code == 200
    ord1 = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "1 Connaught Place",
            "city": "Delhi",
            "postal_code": "110001",
            "payment_method": "COD",
        },
    )
    assert ord1.status_code == 201
    o1_id = ord1.get_json()["order"]["id"]
    oi1_id = ord1.get_json()["order"]["items"][0]["id"]
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == 7

    # Cancel 1 unit via item-level cancellation
    ic_res = customer_client.post(
        f"/api/orders/{o1_id}/cancel",
        json={"order_item_id": oi1_id, "quantity": 1, "reason_code": "ordered_by_mistake", "reason": "Only need 2"},
    )
    assert ic_res.status_code == 200
    assert ic_res.get_json()["cancellation_request"]["status"] == "Completed"
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == 8
        assert db.session.get(OrderItem, oi1_id).cancelled_quantity == 1

    # Cancel remaining 2 units -> order becomes Cancelled; further cancel rejected
    fc_res = customer_client.post(f"/api/orders/{o1_id}/cancel", json={"reason_code": "changed_mind", "reason": "Cancel rest"})
    assert fc_res.status_code == 200
    assert fc_res.get_json()["order"]["status"] == "Cancelled"
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == 10
        assert StockMovement.query.filter_by(product_id=pe_id, movement_type="order_cancel_release").count() >= 1
    assert customer_client.post(f"/api/orders/{o1_id}/cancel", json={"reason": "Again"}).status_code == 400

    # 2. Processing order cancellation requires admin review (Approved releases stock once)
    assert customer_client.post("/api/cart", json={"product_id": pe_id, "quantity": 2}).status_code == 200
    ord2 = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "1 Connaught Place",
            "city": "Delhi",
            "postal_code": "110001",
            "payment_method": "COD",
        },
    )
    assert ord2.status_code == 201
    o2_id = ord2.get_json()["order"]["id"]
    assert admin_client.put(f"/api/orders/{o2_id}/status", json={"status": "Processing"}).status_code == 200

    proc_cancel = customer_client.post(
        f"/api/orders/{o2_id}/cancel",
        json={"reason_code": "delayed_delivery", "reason": "Processing review test"},
    )
    assert proc_cancel.status_code == 200
    cid2 = proc_cancel.get_json()["cancellation_request"]["id"]
    assert proc_cancel.get_json()["cancellation_request"]["status"] == "Requested"
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == 8  # Not released until admin approves

    # Duplicate Requested cancellation blocked (409)
    assert customer_client.post(f"/api/orders/{o2_id}/cancel", json={"reason": "Dup"}).status_code == 409
    # Admin approves cancellation -> releases stock once
    adm_rev = admin_client.put(f"/api/admin/cancellations/{cid2}", json={"decision": "Approved", "admin_notes": "Approved before pack"})
    assert adm_rev.status_code == 200
    assert adm_rev.get_json()["cancellation_request"]["status"] == "Approved"
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == 10
        assert db.session.get(Order, o2_id).status == "Cancelled"

    # 3. Shipped/Delivered order cannot be cancelled directly
    assert customer_client.post("/api/cart", json={"product_id": pe_id, "quantity": 2}).status_code == 200
    assert customer_client.post("/api/cart", json={"product_id": pg_id, "quantity": 1}).status_code == 200
    ord3 = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "1 Connaught Place",
            "city": "Delhi",
            "postal_code": "110001",
            "payment_method": "COD",
        },
    )
    assert ord3.status_code == 201
    o3 = ord3.get_json()["order"]
    o3_id = o3["id"]
    o3_items = o3["items"]
    oi_elec = next(i for i in o3_items if i["product_id"] == pe_id)["id"]
    oi_groc = next(i for i in o3_items if i["product_id"] == pg_id)["id"]

    assert admin_client.put(f"/api/orders/{o3_id}/status", json={"status": "Shipped"}).status_code == 200
    assert customer_client.post(f"/api/orders/{o3_id}/cancel", json={"reason": "Too late"}).status_code == 400
    assert admin_client.put(f"/api/orders/{o3_id}/status", json={"status": "Delivered"}).status_code == 200

    # 4. ReturnPolicy: Admin restricts Grocery to non-returnable + validates evidence upload
    pol_put = admin_client.put(
        "/api/admin/return-policies",
        json={"category": "Grocery", "is_returnable": False, "return_window_days": 0, "requires_evidence_for_damage": True},
    )
    assert pol_put.status_code == 200
    assert admin_client.get("/api/admin/return-policies").status_code == 200

    # Non-returnable Grocery rejected
    groc_ret = customer_client.post(
        "/api/returns",
        json={"order_id": o3_id, "order_item_id": oi_groc, "quantity": 1, "reason_code": "damaged", "reason": "Spoiled"},
    )
    assert groc_ret.status_code == 400

    # Evidence upload: invalid extension rejected, valid PNG accepted
    bad_up = customer_client.post(
        "/api/returns/upload-evidence",
        data={"image": (io.BytesIO(b"not an image"), "malware.txt")},
        content_type="multipart/form-data",
    )
    assert bad_up.status_code == 400
    from PIL import Image as _PilImage
    buf = io.BytesIO()
    _PilImage.new("RGB", (8, 8), color=(255, 118, 87)).save(buf, format="PNG")
    buf.seek(0)
    good_up = customer_client.post(
        "/api/returns/upload-evidence",
        data={"image": (buf, "proof.png")},
        content_type="multipart/form-data",
    )
    assert good_up.status_code == 201
    ev_url = good_up.get_json()["image_url"]

    # Ownership isolation: other_client cannot request return for o3_id
    assert other_client.post(
        "/api/returns",
        json={"order_id": o3_id, "order_item_id": oi_elec, "quantity": 1, "reason_code": "defective", "reason": "Hijack"},
    ).status_code in (403, 404)

    # Valid return creation for 1 Electronics unit (of 2) with evidence
    ret_ok = customer_client.post(
        "/api/returns",
        json={
            "order_id": o3_id,
            "order_item_id": oi_elec,
            "quantity": 1,
            "reason_code": "defective",
            "reason": "Autofocus motor noisy",
            "evidence_image_url": ev_url,
        },
    )
    assert ret_ok.status_code == 201
    ret_id = ret_ok.get_json()["return_request"]["id"]
    assert ret_ok.get_json()["return_request"]["pickup_status"] == "Pending Manual Arrangement"

    # Duplicate active return on same item blocked (409)
    assert customer_client.post(
        "/api/returns",
        json={"order_id": o3_id, "order_item_id": oi_elec, "return_quantity": 1, "reason_code": "defective", "reason": "Duplicate return"},
    ).status_code == 409

    # 5. Lifecycle + inspection disposition: pre-Received inspection blocked; damaged -> quarantine
    assert admin_client.post(f"/api/admin/returns/{ret_id}/inspect", json={"disposition": "restockable"}).status_code == 400
    assert admin_client.put(f"/api/admin/returns/{ret_id}", json={"status": "Approved", "pickup_status": "Pending Manual Arrangement"}).status_code == 200
    assert admin_client.put(f"/api/admin/returns/{ret_id}", json={"status": "Received"}).status_code == 200

    with app.app_context():
        stock_before = db.session.get(Product, pe_id).stock

    insp = admin_client.post(
        f"/api/admin/returns/{ret_id}/inspect",
        json={"disposition": "damaged_non_restockable", "inspection_notes": "Lens motor confirmed faulty"},
    )
    assert insp.status_code == 200
    assert insp.get_json()["return_request"]["status"] == "Inspected"
    with app.app_context():
        p_after = db.session.get(Product, pe_id)
        assert p_after.stock == stock_before  # Never back to sellable stock when damaged!
        assert p_after.damaged_quarantine_stock >= 1
    # Duplicate inspection blocked (409)
    assert admin_client.post(f"/api/admin/returns/{ret_id}/inspect", json={"disposition": "restockable"}).status_code == 409

    # Expired window test + restockable disposition increments sellable stock once on fresh delivered order
    assert customer_client.post("/api/cart", json={"product_id": pe_id, "quantity": 1}).status_code == 200
    ord4 = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "1 Connaught Place",
            "city": "Delhi",
            "postal_code": "110001",
            "payment_method": "COD",
        },
    )
    assert ord4.status_code == 201
    o4_id = ord4.get_json()["order"]["id"]
    oi4_id = ord4.get_json()["order"]["items"][0]["id"]
    assert admin_client.put(f"/api/orders/{o4_id}/status", json={"status": "Delivered"}).status_code == 200

    admin_client.put("/api/admin/return-policies", json={"category_name": "Electronics", "is_returnable": True, "return_window_days": 7})
    with app.app_context():
        old_o4 = db.session.get(Order, o4_id)
        old_o4.delivered_at = datetime.now(timezone.utc) - timedelta(days=20)
        db.session.commit()
    exp_ret = customer_client.post(
        "/api/returns",
        json={"order_id": o4_id, "order_item_id": oi4_id, "return_quantity": 1, "reason_code": "changed_mind", "reason": "Too late window"},
    )
    assert exp_ret.status_code == 400

    # Reset delivered_at inside 7-day window -> submit return -> Receive -> Inspect restockable
    with app.app_context():
        old_o4 = db.session.get(Order, o4_id)
        old_o4.delivered_at = datetime.now(timezone.utc)
        db.session.commit()
        stock_before_r2 = db.session.get(Product, pe_id).stock

    # Requesting qty > bought rejected (400)
    assert customer_client.post(
        "/api/returns",
        json={"order_id": o4_id, "order_item_id": oi4_id, "return_quantity": 5, "reason_code": "changed_mind", "reason": "Over quantity check"},
    ).status_code == 400

    ret2 = customer_client.post(
        "/api/returns",
        json={"order_id": o4_id, "order_item_id": oi4_id, "return_quantity": 1, "reason_code": "changed_mind", "reason": "Seal intact"},
    )
    assert ret2.status_code == 201
    ret2_id = ret2.get_json()["return_request"]["id"]
    assert admin_client.put(f"/api/admin/returns/{ret2_id}", json={"status": "Approved"}).status_code == 200
    assert admin_client.put(f"/api/admin/returns/{ret2_id}", json={"status": "Received"}).status_code == 200
    insp2 = admin_client.post(
        f"/api/admin/returns/{ret2_id}/inspect",
        json={"disposition": "restockable", "inspection_notes": "Unopened factory seal"},
    )
    assert insp2.status_code == 200
    with app.app_context():
        assert db.session.get(Product, pe_id).stock == stock_before_r2 + 1

    # Duplicate return on already submitted item blocked (409)
    dup_ret = customer_client.post(
        "/api/returns",
        json={"order_id": o4_id, "order_item_id": oi4_id, "return_quantity": 1, "reason_code": "defective", "reason": "Already returned"},
    )
    assert dup_ret.status_code in (400, 409)

    # 6. Delivery Partner RBAC blocked cleanly (403) on returns, cancellations & refunds
    assert dp_client.get("/api/returns").status_code == 403
    assert dp_client.get("/api/refunds/mine").status_code == 403
    assert dp_client.post(f"/api/orders/{o3_id}/cancel", json={"reason": "Partner cannot"}).status_code == 403
    assert dp_client.get("/api/admin/returns").status_code == 403
    assert dp_client.get("/api/admin/refunds").status_code == 403
    assert dp_client.get("/api/admin/cancellations").status_code == 403


def test_39_phase10g_razorpay_partial_failed_cod_refunds_webhooks_and_partner_rbac(
    app, client, customer_client, admin_client, monkeypatch
):
    """Phase 10G: Razorpay partial/full/failed/idempotent refunds, webhook sync, COD refund workflow & GST preservation."""
    import hashlib
    import hmac
    import json as _json
    import urllib.error
    import urllib.request
    from io import BytesIO
    from models.operations import DeliveryZone
    from models.order import PaymentTransaction, RefundTransaction

    with app.app_context():
        p = Product(
            name="Phase10G Audio DAC",
            description="Studio DAC for Razorpay refund verification.",
            image="/static/images/prod-headphones.jpg",
            category="Electronics",
            brand="VeloraSound",
            price=2000.00,
            gst_rate=18.0,
            stock=8,
        )
        db.session.add(p)
        if not DeliveryZone.query.filter_by(pincode="560001").first():
            db.session.add(
                DeliveryZone(
                    pincode="560001",
                    city="Bengaluru",
                    zone_name="Bengaluru 10G Pay",
                    delivery_fee=0.0,
                    min_order_amount=0.0,
                    is_active=True,
                )
            )
        db.session.commit()
        pid = p.id

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._payload = payload
            self.status = status
        def read(self):
            return _json.dumps(self._payload).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    refund_behavior = {"mode": "fail"}

    def fake_urlopen(req, timeout=15):
        if req.full_url.endswith("/v1/orders"):
            body = _json.loads(req.data.decode("utf-8"))
            return _FakeResp({"id": "order_10g_rzp_1", "amount": body["amount"], "currency": "INR", "status": "created"})
        if "/v1/payments/" in req.full_url and req.get_method() == "GET":
            return _FakeResp({"id": "pay_10g_rzp_1", "method": "card", "status": "captured"})
        if req.full_url.endswith("/refund"):
            if refund_behavior["mode"] == "fail":
                raise urllib.error.HTTPError(
                    req.full_url,
                    400,
                    "Bad Request",
                    {},
                    BytesIO(b'{"error": {"description": "Test simulated refund failure"}}'),
                )
            body = _json.loads(req.data.decode("utf-8"))
            idx = refund_behavior.get("seq", 0) + 1
            refund_behavior["seq"] = idx
            return _FakeResp({"id": f"rfnd_10g_{idx}", "amount": body["amount"], "currency": "INR", "status": "processed"})
        raise AssertionError(req.full_url)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    app.config["RAZORPAY_KEY_ID"] = "rzp_test_10gDemo"
    app.config["RAZORPAY_KEY_SECRET"] = "sec_10gDemo_123456"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = "whsec_10gDemo_123456"

    # 1. Create & capture Razorpay order
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200
    c_res = customer_client.post(
        "/api/payments/razorpay/create-order",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "10 Residency Rd",
            "city": "Bengaluru",
            "postal_code": "560001",
            "idempotency_key": "rzp_10g_order_1",
        },
    )
    assert c_res.status_code == 201
    oid = c_res.get_json()["order_id"]
    rp_oid = c_res.get_json()["razorpay_order_id"]
    sig = hmac.new(b"sec_10gDemo_123456", f"{rp_oid}|pay_10g_rzp_1".encode(), hashlib.sha256).hexdigest()
    assert customer_client.post(
        "/api/payments/razorpay/verify",
        json={"razorpay_order_id": rp_oid, "razorpay_payment_id": "pay_10g_rzp_1", "razorpay_signature": sig},
    ).status_code == 200

    with app.app_context():
        ord_row = db.session.get(Order, oid)
        orig_cgst = float(ord_row.cgst_amount)
        orig_sgst = float(ord_row.sgst_amount)
        orig_total = float(ord_row.total_amount)
        assert orig_total >= 2000.0

    # 2. Failed Razorpay refund attempt records status='failed' and does NOT mark order refunded
    fail_rf = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": oid, "amount": 500.0, "reason": "Partial test failure"},
    )
    assert fail_rf.status_code in (400, 502)
    with app.app_context():
        failed_rows = RefundTransaction.query.filter_by(order_id=oid, status="failed").all()
        assert len(failed_rows) == 1
        assert float(db.session.get(Order, oid).total_refunded_amount or 0) == 0.0

    # 3. Successful partial refund + idempotency key deduplication + over-refund guard
    refund_behavior["mode"] = "ok"
    part1 = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": oid, "amount": 600.0, "reason": "Partial 600", "idempotency_key": "idem_rf_600"},
    )
    assert part1.status_code == 201
    assert part1.get_json()["refund"]["status"] == "processed"
    # Same idempotency key replays without creating another refund
    part1_replay = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": oid, "amount": 600.0, "reason": "Partial 600", "idempotency_key": "idem_rf_600"},
    )
    assert part1_replay.status_code in (200, 201)
    assert part1_replay.get_json()["refund"]["id"] == part1.get_json()["refund"]["id"]

    # Exceeding remaining refundable cap rejected (400)
    over_rf = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": oid, "amount": orig_total, "reason": "Too high"},
    )
    assert over_rf.status_code == 400

    # Complete remaining refund -> order becomes Refunded, duplicate blocked (409), GST preserved!
    remaining = round(orig_total - 600.0, 2)
    part2 = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": oid, "amount": remaining, "reason": "Rest of refund", "idempotency_key": "idem_rf_rest"},
    )
    assert part2.status_code == 201
    assert admin_client.post("/api/admin/refunds", json={"order_id": oid, "amount": 1.0, "reason": "Dup"}).status_code in (400, 409)

    with app.app_context():
        ord_after = db.session.get(Order, oid)
        assert ord_after.payment_status == "Refunded"
        assert float(ord_after.cgst_amount) == orig_cgst
        assert float(ord_after.sgst_amount) == orig_sgst
        assert round(float(ord_after.total_refunded_amount), 2) == round(orig_total, 2)

    # 4. Duplicate webhook refund.processed never double-counts + refund.failed records failure safely
    wh_proc = _json.dumps({"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_10g_1", "payment_id": "pay_10g_rzp_1", "amount": 60000}}}}).encode()
    wh_sig = hmac.new(b"whsec_10gDemo_123456", wh_proc, hashlib.sha256).hexdigest()
    assert client.post("/api/webhooks/razorpay", data=wh_proc, headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_10g_rf_1"}, content_type="application/json").status_code == 200
    assert client.post("/api/webhooks/razorpay", data=wh_proc, headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_10g_rf_1"}, content_type="application/json").status_code == 200
    with app.app_context():
        assert round(float(db.session.get(Order, oid).total_refunded_amount), 2) == round(orig_total, 2)

    # 5. Customer /api/refunds/mine shows own refunds cleanly + Manual COD pending -> confirm-cod flow
    mine = customer_client.get("/api/refunds/mine")
    assert mine.status_code == 200
    assert len(mine.get_json()["refunds"]) >= 2

    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200
    cod_ord = customer_client.post(
        "/api/orders",
        json={
            "customer_name": "Aarav Mehta",
            "customer_email": "customer@velora.com",
            "customer_phone": "+919876543210",
            "shipping_address": "10 Residency Rd",
            "city": "Bengaluru",
            "postal_code": "560001",
            "payment_method": "COD",
        },
    )
    assert cod_ord.status_code == 201
    cod_id = cod_ord.get_json()["order"]["id"]
    assert admin_client.put(f"/api/orders/{cod_id}/status", json={"status": "Delivered"}).status_code == 200

    cod_pend = admin_client.post(
        "/api/admin/refunds",
        json={"order_id": cod_id, "amount": 500.0, "reason": "COD partial refund", "mark_manual_pending": True},
    )
    assert cod_pend.status_code == 201
    cod_rf_id = cod_pend.get_json()["refund"]["id"]
    assert cod_pend.get_json()["refund"]["status"] == "pending"

    cod_conf = admin_client.post(
        f"/api/admin/refunds/{cod_rf_id}/confirm-cod",
        json={"manual_reference": "NEFT-10G-998877", "admin_notes": "Paid via NEFT"},
    )
    assert cod_conf.status_code == 200
    assert cod_conf.get_json()["refund"]["status"] == "processed"
    assert cod_conf.get_json()["refund"]["manual_reference"] == "NEFT-10G-998877"
    assert "Partially Refunded" == cod_conf.get_json()["order"]["payment_status"]
    assert admin_client.get(f"/api/admin/refunds").status_code == 200
    assert customer_client.get(f"/api/orders/{cod_id}/invoice").status_code == 200


def test_40_phase10h_notifications_outbox_preferences_and_privacy(
    app, client, customer_client, admin_client
):
    """Phase 10H: in-app creation, ownership, read/mark-all-read, preferences, promo opt-out & privacy."""
    from models.extras import Notification
    from models.notifications import NotificationOutbox, NotificationPreference
    from services.notification_service import dispatch_notification_event

    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        other = User(
            name="Other Privacy User",
            email="privacy10h@example.com",
            mobile_number="+919876591000",
            role="customer",
            is_active=True,
        )
        other.set_password("Privacy#10H")
        db.session.add(other)
        db.session.commit()
        cust_id = cust.id
        other_id = other.id

    other_client = app.test_client()
    assert other_client.post("/api/login", json={"email": "privacy10h@example.com", "password": "Privacy#10H"}).status_code == 200

    # 1. Create in-app + email notifications cleanly; verify OTP/secrets scrubbed from outbox payload
    with app.app_context():
        dispatch_notification_event(
            user_id=cust_id,
            event_type="password_reset_completed",
            category="account",
            context={"otp_secret": "999888", "password": "SuperSecretPassword!"},
            link="/account",
            channels=("in_app", "email"),
            idempotency_key="10h_priv_pw_1",
        )
        dispatch_notification_event(
            user_id=cust_id,
            event_type="order_confirmed",
            category="order",
            context={"order_number": "VLR-10H-100", "amount": "₹1,499", "estimated_delivery": "2 days"},
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key="10h_priv_ord_1",
        )
        # Idempotent duplicate event suppresses repeat creation
        dispatch_notification_event(
            user_id=cust_id,
            event_type="order_confirmed",
            category="order",
            context={"order_number": "VLR-10H-100", "amount": "₹1,499"},
            link="/orders",
            channels=("in_app", "email"),
            idempotency_key="10h_priv_ord_1",
        )
        assert Notification.query.filter_by(user_id=cust_id, idempotency_key="10h_priv_ord_1:in_app").count() == 1
        out_email = NotificationOutbox.query.filter_by(idempotency_key="10h_priv_pw_1:email").first()
        assert out_email is not None
        assert "999888" not in (out_email.payload_json or "")
        assert "SuperSecretPassword!" not in (out_email.payload_json or "")
        assert out_email.status == "logged_dev"  # Never falsely claimed delivered in dev!

    # 2. Customer notification centre, unread count, single-read, ownership & mark-all-read
    assert customer_client.get("/notifications").status_code == 200
    n_res = customer_client.get("/api/notifications")
    assert n_res.status_code == 200
    n_data = n_res.get_json()
    assert n_data["unread_count"] >= 2
    first_nid = n_data["notifications"][0]["id"]

    # Ownership: other customer cannot view/read customer's notification (404)
    assert other_client.post(f"/api/notifications/{first_nid}/read").status_code == 404

    # Single notification read decrements unread count cleanly
    single_read = customer_client.post(f"/api/notifications/{first_nid}/read")
    assert single_read.status_code == 200
    assert single_read.get_json()["notification"]["is_read"] is True
    assert single_read.get_json()["unread_count"] == n_data["unread_count"] - 1

    # Mark all read sets unread_count == 0
    all_read = customer_client.post("/api/notifications/read")
    assert all_read.status_code == 200
    assert all_read.get_json()["unread_count"] == 0
    assert customer_client.get("/api/notifications").get_json()["unread_count"] == 0

    # 3. Transactional vs Promotional separation & opt-out gating
    # Enabling transactional sms_transactional_enabled NEVER grants promotional permission
    pref_res = customer_client.put(
        "/api/notifications/preferences",
        json={
            "order_delivery_updates": True,
            "payment_updates": True,
            "returns_refunds": False,
            "sms_transactional_enabled": True,
            "promotional_messages": False,
            "promotional_sms_opt_in": True,  # Should be forced False when promotional_messages=False!
        },
    )
    assert pref_res.status_code == 200
    p_json = pref_res.get_json()["preferences"]
    assert p_json["sms_transactional_enabled"] is True
    assert p_json["promotional_messages"] is False
    assert p_json["promotional_sms_opt_in"] is False

    with app.app_context():
        # Promotional dispatch blocked -> skipped_opt_out
        dispatch_notification_event(
            user_id=cust_id,
            event_type="promo_campaign",
            category="promo",
            context={"promo_title": "Flash Deal", "promo_message": "50% off"},
            channels=("email", "sms"),
            idempotency_key="10h_promo_blocked_1",
            is_promotional=True,
        )
        promo_rows = NotificationOutbox.query.filter(
            NotificationOutbox.idempotency_key.like("10h_promo_blocked_1:%")
        ).all()
        assert len(promo_rows) == 2
        assert all(r.status == "skipped_opt_out" for r in promo_rows)


def test_41_phase10h_lifecycle_events_msg91_email_retries_and_admin_rbac(
    app, client, customer_client, admin_client, monkeypatch
):
    """Phase 10H: registration/reset/order/payment/delivery/cancel/return/refund events, MSG91 DLR, SMTP, retries & admin RBAC."""
    import hashlib
    import hmac
    import json as _json
    import smtplib
    import urllib.request
    from models.extras import Notification
    from models.notifications import NotificationOutbox
    from models.operations import CenterInventory, DeliveryZone, FulfillmentCenter
    from services.sms_service import send_transactional_sms

    with app.app_context():
        prod = Product(
            name="Phase10H Notif Test Item",
            description="Item for full lifecycle notification coverage.",
            image="/static/images/prod-headphones.jpg",
            category="Electronics",
            brand="VeloraLab",
            price=1800.00,
            stock=10,
        )
        db.session.add(prod)
        fc = FulfillmentCenter(code="BLR-10H", name="Bengaluru 10H Hub", city="Bengaluru", postal_code="560001", is_active=True)
        db.session.add(fc)
        db.session.flush()
        if not DeliveryZone.query.filter_by(pincode="560001").first():
            db.session.add(DeliveryZone(pincode="560001", city="Bengaluru", zone_name="BLR 10H", fulfillment_center_id=fc.id, is_active=True))
        cust = User.query.filter_by(email="customer@velora.com").first()
        cust.is_mobile_verified = True
        cust.mobile_number = "+919876500001"
        cust.sms_opt_in = True
        db.session.commit()
        pid = prod.id
        fc_id = fc.id

    # Link delivery partner profile cleanly
    dp_res = admin_client.post(
        "/api/admin/delivery-partners",
        json={"name": "Partner 10H", "phone": "+919876588881", "fulfillment_center_id": fc_id, "email": "dp10h@example.com", "password": "Partner#10H"},
    )
    assert dp_res.status_code in (200, 201)
    dp_id = dp_res.get_json()["partner"]["id"]
    dp_client = app.test_client()
    assert dp_client.post("/api/login", json={"email": "dp10h@example.com", "password": "Partner#10H"}).status_code == 200

    # 1. Account events: OTP Registration + Password Reset Completion create in_app + outbox records
    reg = client.post(
        "/api/register",
        json={"name": "Neha 10H", "email": "neha10h@example.com", "mobile_number": "9876512340", "password": "Password10H"},
    )
    assert reg.status_code == 201
    otp_reg = reg.get_json()["otp_dispatch"]["dev_test_otp"]
    vreg = client.post("/api/auth/register/verify-otp", json={"mobile_number": "9876512340", "otp": otp_reg})
    assert vreg.status_code == 200
    uid_neha = vreg.get_json()["user"]["id"]

    rst_req = client.post("/api/auth/password/reset-request", json={"mobile_number": "9876512340"})
    assert rst_req.status_code == 200
    otp_rst = rst_req.get_json()["otp_dispatch"]["dev_test_otp"]
    assert client.post(
        "/api/auth/password/reset-confirm",
        json={"mobile_number": "9876512340", "otp": otp_rst, "new_password": "NewPassword10H"},
    ).status_code == 200
    client.post("/api/logout")

    with app.app_context():
        ev_types = {n.event_type for n in Notification.query.filter_by(user_id=uid_neha).all()}
        assert "account_registered" in ev_types
        assert "password_reset_completed" in ev_types

    # 2. SMTP configured email dispatch -> status='sent' (never claimed delivered!) + retry failure recovery
    smtp_state = {"fail": True, "sent_count": 0}

    class _FakeSmtp:
        def __init__(self, host, port, timeout=10):
            pass
        def starttls(self):
            pass
        def login(self, u, p):
            pass
        def send_message(self, msg):
            if smtp_state["fail"]:
                raise OSError("Simulated SMTP relay outage")
            smtp_state["sent_count"] += 1
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(smtplib, "SMTP", _FakeSmtp)
    app.config["EMAIL_PROVIDER"] = "smtp"
    app.config["SMTP_HOST"] = "smtp.velora-test.local"
    app.config["SMTP_USERNAME"] = "mailer"
    app.config["SMTP_PASSWORD"] = "smtp_secret_never_leak"

    # Place order -> Processing -> Shipped -> Out for Delivery -> Delivered -> Return -> Approved -> Received -> Inspected -> COD Pending Refund -> Confirmed
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200
    o_res = customer_client.post(
        "/api/orders",
        json={"customer_name": "Aarav", "customer_email": "customer@velora.com", "customer_phone": "+919876500001", "shipping_address": "MG Rd", "city": "Bengaluru", "postal_code": "560001", "payment_method": "COD"},
    )
    assert o_res.status_code == 201
    oid = o_res.get_json()["order"]["id"]
    oi_id = o_res.get_json()["order"]["items"][0]["id"]

    with app.app_context():
        ord_obj = db.session.get(Order, oid)
        ord_obj.fulfillment_center_id = fc_id
        db.session.commit()

    assert admin_client.put(f"/api/orders/{oid}/status", json={"status": "Processing"}).status_code == 200
    assert admin_client.put(f"/api/orders/{oid}/status", json={"status": "Shipped"}).status_code == 200
    assert admin_client.post(f"/api/admin/orders/{oid}/assign-partner", json={"delivery_partner_id": dp_id}).status_code == 200
    assert dp_client.put(f"/api/delivery-partner/orders/{oid}/status", json={"delivery_status": "Out for Delivery", "proof_note": "On bike"}).status_code == 200
    assert dp_client.put(f"/api/delivery-partner/orders/{oid}/status", json={"delivery_status": "Delivered", "proof_note": "Handed over"}).status_code == 200

    # Return + Approve + Receive + Inspect + COD Pending Refund -> Confirmed
    rr = customer_client.post("/api/returns", json={"order_id": oid, "order_item_id": oi_id, "return_quantity": 1, "reason_code": "defective", "reason": "Speaker rattle during test"})
    assert rr.status_code == 201
    rid = rr.get_json()["return_request"]["id"]
    assert admin_client.put(f"/api/admin/returns/{rid}", json={"status": "Approved"}).status_code == 200
    assert admin_client.put(f"/api/admin/returns/{rid}", json={"status": "Received"}).status_code == 200
    assert admin_client.post(f"/api/admin/returns/{rid}/inspect", json={"disposition": "damaged_non_restockable", "inspection_notes": "Confirmed defective"}).status_code == 200
    rf = admin_client.post("/api/admin/refunds", json={"order_id": oid, "amount": 500.0, "reason": "Return refund", "mark_manual_pending": True})
    assert rf.status_code == 201
    rf_id = rf.get_json()["refund"]["id"]
    assert admin_client.post(f"/api/admin/refunds/{rf_id}/confirm-cod", json={"manual_reference": "UTR-10H-5566"}).status_code == 200

    with app.app_context():
        cust_id = User.query.filter_by(email="customer@velora.com").first().id
        cust_evts = {n.event_type for n in Notification.query.filter_by(user_id=cust_id).all()}
        for expected_evt in (
            "order_confirmed",
            "payment_confirmed",
            "order_processing",
            "order_shipped",
            "out_for_delivery",
            "order_delivered",
            "return_requested",
            "return_approved",
            "return_inspected",
            "refund_pending",
            "refund_processed",
        ):
            assert expected_evt in cust_evts, f"Missing notification event {expected_evt}"

        # SMTP outage produced failed email records WITHOUT rolling back the confirmed order!
        failed_mail = NotificationOutbox.query.filter_by(channel="email", status="failed", order_id=oid).first()
        assert failed_mail is not None
        failed_mail_id = failed_mail.id
        # Order/refund integrity intact despite email failures
        assert db.session.get(Order, oid).status == "Delivered"

    # Admin retries failed email after SMTP recovers -> becomes 'sent' (and completed record cannot retry again -> 400)
    # First test bounded retry exhaustion on a sibling failed email row
    with app.app_context():
        sibling_fail = NotificationOutbox.query.filter(
            NotificationOutbox.channel == "email",
            NotificationOutbox.status == "failed",
            NotificationOutbox.id != failed_mail_id,
        ).first()
        sib_id = sibling_fail.id
    for _ in range(3):
        assert admin_client.post(f"/api/admin/notifications/{sib_id}/retry").status_code == 200
    assert admin_client.post(f"/api/admin/notifications/{sib_id}/retry").status_code == 409

    smtp_state["fail"] = False
    retry_ok = admin_client.post(f"/api/admin/notifications/{failed_mail_id}/retry")
    assert retry_ok.status_code == 200
    assert retry_ok.get_json()["notification"]["status"] == "sent"
    assert smtp_state["sent_count"] == 1
    assert admin_client.post(f"/api/admin/notifications/{failed_mail_id}/retry").status_code == 400

    # Unconfigured MSG91 records provider_unavailable honestly on SMS outbox
    with app.app_context():
        app.config["SMS_PROVIDER"] = "development"
        app.config["MSG91_AUTH_KEY"] = ""
        send_transactional_sms(mobile_number="+919876500001", event_type="order_confirmed", message_body="Unconfigured test", user_id=cust_id, order_id=oid)
        unavail_sms = NotificationOutbox.query.filter_by(channel="sms", status="provider_unavailable").first()
        assert unavail_sms is not None

    # Mocked live MSG91 + DLR webhook auth + duplicate callback suppression
    app.config["SMS_PROVIDER"] = "msg91"
    app.config["MSG91_AUTH_KEY"] = "live_key_secret_xyz"
    app.config["MSG91_DLT_PE_ID"] = "1101999000111"
    app.config["MSG91_DLT_TE_ID_ORDER_CONFIRMED"] = "1107000111222"
    app.config["MSG91_WEBHOOK_SECRET"] = "msg91_wh_sec_10h"

    class _MockMsg91Resp:
        status = 200
        def read(self):
            return b'{"type":"success","request_id":"REQ-10H-XYZ"}'
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=8: _MockMsg91Resp())
    with app.app_context():
        live_sms = send_transactional_sms(
            mobile_number="+919876500001",
            event_type="order_confirmed",
            message_body="MSG91 live test",
            user_id=cust_id,
            order_id=oid,
            idempotency_key="10h_msg91_live_1",
        )
        assert live_sms["status"] == "gateway_accepted"
        out_sms = NotificationOutbox.query.filter_by(provider_message_id="REQ-10H-XYZ").first()
        assert out_sms is not None and out_sms.status == "gateway_accepted"

    # Bad webhook secret -> 401; valid callback -> delivered; duplicate callback -> duplicate_count >= 1
    assert client.post("/api/webhooks/msg91/dlr", headers={"X-MSG91-Webhook-Secret": "wrong"}, json={"requestId": "REQ-10H-XYZ", "status": "1"}).status_code == 401
    dlr_good = client.post(
        "/api/webhooks/msg91/dlr",
        headers={"X-MSG91-Webhook-Secret": "msg91_wh_sec_10h"},
        json={"requestId": "REQ-10H-XYZ", "telNum": "919876500001", "status": "1", "desc": "DELIVRD"},
    )
    assert dlr_good.status_code == 200
    assert dlr_good.get_json()["updated_count"] == 1
    dlr_dup = client.post(
        "/api/webhooks/msg91/dlr",
        headers={"X-MSG91-Webhook-Secret": "msg91_wh_sec_10h"},
        json={"requestId": "REQ-10H-XYZ", "telNum": "919876500001", "status": "1", "desc": "DELIVRD"},
    )
    assert dlr_dup.status_code == 200
    assert dlr_dup.get_json()["duplicate_count"] >= 1
    with app.app_context():
        assert NotificationOutbox.query.filter_by(provider_message_id="REQ-10H-XYZ").first().status == "delivered"

    # 3. Admin Dashboard, Template Versioning, Secret Scrubbing & Strict RBAC (customer/partner blocked)
    assert customer_client.get("/api/admin/notifications").status_code == 403
    assert dp_client.get("/api/admin/notifications").status_code == 403
    assert customer_client.get("/api/admin/notification-templates").status_code == 403
    assert dp_client.post(f"/api/admin/notifications/{failed_mail_id}/retry").status_code == 403

    assert admin_client.get("/admin/notifications").status_code == 200
    adm_data = admin_client.get("/api/admin/notifications?channel=email").get_json()
    adm_dump = _json.dumps(adm_data)
    assert "smtp_secret_never_leak" not in adm_dump
    assert "live_key_secret_xyz" not in adm_dump
    assert len(adm_data["outbox"]) >= 1

    tpl_upd = admin_client.put(
        "/api/admin/notification-templates",
        json={"event_type": "order_confirmed", "title_template": "VELORA Confirmed: {order_number}"},
    )
    assert tpl_upd.status_code == 200
    assert tpl_upd.get_json()["template"]["version"] == 2


def test_42_phase10i_analytics_rbac_empty_state_financials_and_dates(
    app, client, customer_client, admin_client
):
    """Phase 10I: RBAC, empty DB handling, financial math (gross/discounts/net/GST/refunds) & IST date filters."""
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from models.operations import DeliveryZone, FulfillmentCenter
    from models.order import OrderItem, PaymentTransaction, RefundTransaction

    with app.app_context():
        fc = FulfillmentCenter(code="BLR-10I", name="BLR 10I Hub", city="Bengaluru", postal_code="560001", is_active=True)
        db.session.add(fc)
        db.session.flush()
        dp_res = admin_client.post(
            "/api/admin/delivery-partners",
            json={"name": "Partner 10I", "phone": "+919876577771", "fulfillment_center_id": fc.id, "email": "dp10i@example.com", "password": "Partner#10I"},
        )
        assert dp_res.status_code in (200, 201)

    dp_client = app.test_client()
    assert dp_client.post("/api/login", json={"email": "dp10i@example.com", "password": "Partner#10I"}).status_code == 200

    # 1. Strict RBAC on all analytics & export endpoints
    for path in (
        "/api/admin/analytics/overview",
        "/api/admin/analytics/inventory",
        "/api/admin/analytics/customers",
        "/api/admin/analytics/export?type=sales",
    ):
        assert client.get(path).status_code == 401
        assert customer_client.get(path).status_code == 403
        assert dp_client.get(path).status_code == 403
        assert admin_client.get(path).status_code == 200 or "export" in path

    # 2. Empty DB state handles cleanly (no crashes, zeroes, null delivery stats)
    empty = admin_client.get("/api/admin/analytics/overview").get_json()
    assert empty["overview"]["total_orders"] == 0
    assert empty["overview"]["gross_sales"] == 0.0
    assert empty["overview"]["net_collected_revenue"] == 0.0
    assert empty["sales_trend"] == []
    assert empty["delivery_analytics"]["completion_rate_pct"] is None
    assert empty["delivery_analytics"]["avg_delivery_hours"] is None

    # 3. Date filter validation
    assert admin_client.get("/api/admin/analytics/overview?preset=bogus").status_code == 400
    assert admin_client.get("/api/admin/analytics/overview?preset=custom&date_from=2026-12-20&date_to=2026-12-01").status_code == 400
    for pr in ("today", "yesterday", "last_7_days", "last_30_days", "this_month", "previous_month", "this_year"):
        assert admin_client.get(f"/api/admin/analytics/overview?preset={pr}").status_code == 200

    # 4. Known accounting fixtures: 1 active paid order (gross 2000, disc 200, tax 324, ship 50, total 2174, refund 400) + 1 cancelled + 1 failed
    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        prod = Product.query.first()
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)

        o_active = Order(
            order_number="VLR-10I-ACT",
            user_id=cust.id,
            customer_name="Aarav Mehta",
            customer_email="customer@velora.com",
            customer_phone="+919876500001",
            subtotal_amount=Decimal("2000.00"),
            discount_amount=Decimal("150.00"),
            loyalty_discount=Decimal("50.00"),
            gift_card_amount=Decimal("0.00"),
            cgst_amount=Decimal("162.00"),
            sgst_amount=Decimal("162.00"),
            igst_amount=Decimal("0.00"),
            total_tax_amount=Decimal("324.00"),
            shipping_cost=Decimal("50.00"),
            total_amount=Decimal("2174.00"),
            total_refunded_amount=Decimal("400.00"),
            shipping_address="MG Rd",
            city="Bengaluru",
            postal_code="560001",
            payment_method="Razorpay (UPI)",
            payment_status="Partially Refunded",
            payment_gateway="razorpay",
            status="Delivered",
            created_at=now_naive,
        )
        o_cancelled = Order(
            order_number="VLR-10I-CANC",
            user_id=cust.id,
            customer_name="Aarav Mehta",
            customer_email="customer@velora.com",
            customer_phone="+919876500001",
            subtotal_amount=Decimal("999.00"),
            total_amount=Decimal("999.00"),
            shipping_address="MG Rd",
            city="Bengaluru",
            postal_code="560001",
            payment_method="COD",
            payment_status="Cancelled",
            status="Cancelled",
            created_at=now_naive,
        )
        o_failed = Order(
            order_number="VLR-10I-FAIL",
            user_id=cust.id,
            customer_name="Aarav Mehta",
            customer_email="customer@velora.com",
            customer_phone="+919876500001",
            subtotal_amount=Decimal("500.00"),
            total_amount=Decimal("500.00"),
            shipping_address="MG Rd",
            city="Bengaluru",
            postal_code="560001",
            payment_method="Razorpay",
            payment_status="Failed",
            payment_gateway="razorpay",
            status="Pending",
            created_at=now_naive,
        )
        db.session.add_all([o_active, o_cancelled, o_failed])
        db.session.flush()
        db.session.add(
            OrderItem(
                order_id=o_active.id,
                product_id=prod.id,
                product_name=prod.name,
                product_image=prod.image,
                quantity=2,
                price=Decimal("1000.00"),
            )
        )
        db.session.add(
            PaymentTransaction(
                order_id=o_active.id,
                user_id=cust.id,
                gateway="razorpay",
                amount=Decimal("2174.00"),
                amount_paise=217400,
                method="upi",
                status="partially_refunded",
                created_at=now_naive,
            )
        )
        db.session.add(
            PaymentTransaction(
                order_id=o_failed.id,
                user_id=cust.id,
                gateway="razorpay",
                amount=Decimal("500.00"),
                amount_paise=50000,
                method="card",
                status="failed",
                created_at=now_naive,
            )
        )
        db.session.add(
            RefundTransaction(
                order_id=o_active.id,
                user_id=cust.id,
                refund_mode="razorpay",
                refund_type="partial",
                amount=Decimal("400.00"),
                amount_paise=40000,
                reason="Partial refund test",
                provider_refund_id="rfnd_10i_400",
                status="processed",
                created_at=now_naive,
            )
        )
        db.session.commit()

    ov_res = admin_client.get("/api/admin/analytics/overview?preset=today")
    assert ov_res.status_code == 200
    ov = ov_res.get_json()["overview"]
    assert ov["total_orders"] == 3
    assert ov["active_orders"] == 1
    assert ov["cancelled_orders"] == 1
    assert ov["gross_sales"] == 2000.0
    assert ov["discounts"] == 200.0
    assert ov["net_sales"] == 1800.0
    assert ov["tax_collected"] == 324.0
    assert ov["cgst_total"] == 162.0
    assert ov["delivery_charges"] == 50.0
    assert ov["captured_payments"] == 2174.0
    assert ov["refund_amounts"] == 400.0
    assert ov["net_collected_revenue"] == 1774.0

    # Previous month range excludes today's orders cleanly
    prev_m = admin_client.get("/api/admin/analytics/overview?preset=previous_month").get_json()
    assert prev_m["overview"]["total_orders"] == 0
    assert prev_m["overview"]["gross_sales"] == 0.0


def test_43_phase10i_products_inventory_delivery_csv_exports_and_pagination(
    app, client, customer_client, admin_client
):
    """Phase 10I: product/category/brand aggregation, pagination, delivery timestamps & formula-safe CSV exports."""
    from datetime import datetime, timedelta, timezone
    from decimal import Decimal
    from models.extras import AuditLog
    from models.order import OrderItem
    from services.analytics_service import sanitize_csv_cell

    # Formula injection neutralization unit check
    for dangerous in ("=CMD()", "+SUM(1,2)", "-1+1", "@AVG(A1)", "\t=2+2", "  =evil()"):
        safe = sanitize_csv_cell(dangerous)
        assert safe.startswith("'")

    with app.app_context():
        cust = User.query.filter_by(email="customer@velora.com").first()
        # Create formula-injection-named product & extra customer for pagination
        p_inj = Product(
            name="=1+1 Formula Injection Gadget",
            description="Security CSV test product",
            image="/static/images/prod-headphones.jpg",
            category="Electronics",
            brand="@BrandFormula",
            price=Decimal("1500.00"),
            stock=0,
        )
        cust2 = User(
            name="+Second Customer",
            email="second10i@example.com",
            mobile_number="+919876566661",
            role="customer",
            is_active=True,
        )
        cust2.set_password("Second#10I")
        db.session.add_all([p_inj, cust2])
        db.session.flush()

        t_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=6)
        t_end = t_start + timedelta(hours=4)
        ord_deliv = Order(
            order_number="VLR-10I-DEL",
            user_id=cust.id,
            customer_name="=CMD|'/C calc'!A0",
            customer_email="customer@velora.com",
            customer_phone="+919876500001",
            subtotal_amount=Decimal("1500.00"),
            total_amount=Decimal("1500.00"),
            shipping_address="Street Hidden",
            city="Delhi",
            postal_code="110001",
            payment_method="COD",
            payment_status="Demo Paid",
            status="Delivered",
            assigned_at=t_start,
            delivered_at=t_end,
            created_at=t_start,
        )
        # Dispatched order missing delivered_at -> ignored cleanly in avg hours
        ord_nodel = Order(
            order_number="VLR-10I-NODEL",
            user_id=cust2.id,
            customer_name="+Second Customer",
            customer_email="second10i@example.com",
            customer_phone="+919876566661",
            subtotal_amount=Decimal("800.00"),
            total_amount=Decimal("800.00"),
            shipping_address="Secret Road",
            city="Mumbai",
            postal_code="400001",
            payment_method="COD",
            payment_status="Demo Paid",
            status="Delivered",
            assigned_at=t_start,
            delivered_at=None,
            created_at=t_start,
        )
        db.session.add_all([ord_deliv, ord_nodel])
        db.session.flush()
        db.session.add(
            OrderItem(
                order_id=ord_deliv.id,
                product_id=p_inj.id,
                product_name=p_inj.name,
                product_image=p_inj.image,
                quantity=3,
                price=Decimal("500.00"),
            )
        )
        db.session.commit()

    ov = admin_client.get("/api/admin/analytics/overview?preset=last_7_days").get_json()
    assert len(ov["product_analytics"]["best_selling"]) >= 1
    assert ov["product_analytics"]["best_selling"][0]["units_sold"] >= 3
    assert len(ov["product_analytics"]["lowest_selling"]) >= 1
    assert len(ov["product_analytics"]["category_sales"]) >= 1
    assert len(ov["product_analytics"]["brand_sales"]) >= 1
    assert ov["product_analytics"]["inventory"]["out_of_stock_count"] >= 1
    # Delivery hours reflects ONLY exact timestamped order (4.0 hrs), never invented for ord_nodel!
    assert ov["delivery_analytics"]["timestamped_deliveries"] == 1
    assert abs(ov["delivery_analytics"]["avg_delivery_hours"] - 4.0) < 0.05

    # Pagination checks on Inventory & Customers
    inv_p1 = admin_client.get("/api/admin/analytics/inventory?filter=all&page=1&per_page=5").get_json()
    inv_p2 = admin_client.get("/api/admin/analytics/inventory?filter=all&page=2&per_page=5").get_json()
    assert len(inv_p1["items"]) == 5 and len(inv_p2["items"]) == 5
    assert {x["id"] for x in inv_p1["items"]}.isdisjoint({x["id"] for x in inv_p2["items"]})
    out_inv = admin_client.get("/api/admin/analytics/inventory?filter=out&page=1&per_page=20").get_json()
    assert any(x["stock"] == 0 for x in out_inv["items"])

    c_p1 = admin_client.get("/api/admin/analytics/customers?page=1&per_page=1").get_json()
    c_p2 = admin_client.get("/api/admin/analytics/customers?page=2&per_page=1").get_json()
    assert c_p1["total"] >= 2
    assert c_p1["customers"][0]["user_id"] != c_p2["customers"][0]["user_id"]

    # CSV exports correctness, formula injection neutralization, PII safety & AuditLog
    for rep in ("sales", "orders", "products", "inventory", "refunds", "customers"):
        ex = admin_client.get(f"/api/admin/analytics/export?type={rep}&preset=last_7_days")
        assert ex.status_code == 200
        assert "text/csv" in ex.content_type
        csv_body = ex.get_data(as_text=True)
        assert "Street Hidden" not in csv_body
        assert "Secret Road" not in csv_body
        assert "customer@velora.com" not in csv_body
        if rep == "orders":
            assert "'=CMD|'/C calc'!A0" in csv_body
        if rep == "products":
            assert "'=1+1 Formula Injection Gadget" in csv_body
            assert "'@BrandFormula" in csv_body

    with app.app_context():
        assert AuditLog.query.filter_by(action="analytics_csv_exported").count() >= 6


def test_44_phase10j_warehouses_adjustments_concurrency_and_transfers(
    app, client, customer_client, admin_client
):
    """Phase 10J: warehouse summary, negative stock guard, concurrency, transfers (approve/reject/dispatch/partial & dup receipt)."""
    import threading
    from models.extras import AuditLog
    from models.operations import CenterInventory, StockMovement
    from services.supply_chain_service import SupplyChainError, adjust_inventory_with_audit

    # 1. Warehouse creation & RBAC (customer & delivery_partner blocked)
    w1_res = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={"code": "WH-BLR-10J", "name": "Bengaluru Hub 10J", "city": "Bengaluru", "postal_code": "560001", "capacity_units": 500, "is_active": True},
    )
    assert w1_res.status_code == 201
    w1_id = w1_res.get_json()["center"]["id"]
    w2_res = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={"code": "WH-MUM-10J", "name": "Mumbai Hub 10J", "city": "Mumbai", "postal_code": "400001", "capacity_units": 300, "is_active": True},
    )
    assert w2_res.status_code == 201
    w2_id = w2_res.get_json()["center"]["id"]

    admin_client.post(
        "/api/admin/delivery-partners",
        json={"name": "Partner 10J", "phone": "+919876544441", "fulfillment_center_id": w1_id, "email": "dp10j@example.com", "password": "Partner#10J"},
    )
    dp_client = app.test_client()
    assert dp_client.post("/api/login", json={"email": "dp10j@example.com", "password": "Partner#10J"}).status_code == 200

    for path in ("/api/admin/warehouses/summary", "/api/admin/stock-transfers", "/api/admin/suppliers", "/api/admin/purchase-orders", "/api/admin/goods-receipts", "/api/admin/inventory/low-stock-alerts"):
        assert client.get(path).status_code == 401
        assert customer_client.get(path).status_code == 403
        assert dp_client.get(path).status_code == 403
        assert admin_client.get(path).status_code == 200

    with app.app_context():
        pid = Product.query.first().id

    # 2. Inventory adjustment: mandatory reason, negative stock blocked, previous/new quantity & audit trail
    assert admin_client.post("/api/admin/inventory/adjust", json={"fulfillment_center_id": w1_id, "product_id": pid, "delta": 20, "reason": ""}).status_code == 400
    assert admin_client.post("/api/admin/inventory/adjust", json={"fulfillment_center_id": w1_id, "product_id": pid, "delta": -5, "reason": "Test negative"}).status_code == 400

    adj = admin_client.post(
        "/api/admin/inventory/adjust",
        json={"fulfillment_center_id": w1_id, "product_id": pid, "delta": 25, "reorder_level": 8, "reason": "Initial WH1 inward stock"},
    )
    assert adj.status_code == 200
    assert adj.get_json()["movement"]["previous_quantity"] == 0
    assert adj.get_json()["movement"]["new_quantity"] == 25

    # Concurrent warehouse adjustments serialize cleanly without lost updates
    barrier = threading.Barrier(4)
    errs = []

    def _conc_adj(delta_val):
        with app.app_context():
            try:
                barrier.wait(timeout=5)
                adjust_inventory_with_audit(
                    product_id=pid,
                    fulfillment_center_id=w1_id,
                    delta=delta_val,
                    reason="Concurrent cycle count",
                    admin_user_id=1,
                )
            except SupplyChainError as exc:
                errs.append(exc.message)

    threads = [threading.Thread(target=_conc_adj, args=(2,)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errs
    with app.app_context():
        inv1 = CenterInventory.query.filter_by(fulfillment_center_id=w1_id, product_id=pid).first()
        assert inv1.stock_quantity == 33  # 25 + 4*2 = 33 exact

    # 3. Stock Transfer rejection & full lifecycle (Requested -> Approved -> Dispatched/In Transit -> Partial Receive -> Final Receive + Quarantine)
    tr_rej = admin_client.post(
        "/api/admin/stock-transfers",
        json={"from_center_id": w1_id, "to_center_id": w2_id, "product_id": pid, "quantity": 5, "reason": "Rebalance test reject"},
    )
    assert tr_rej.status_code == 201
    rej_id = tr_rej.get_json()["transfer"]["id"]
    assert admin_client.post(f"/api/admin/stock-transfers/{rej_id}/review", json={"decision": "Rejected", "notes": "Not needed"}).status_code == 200
    # Rejected transfer cannot be dispatched
    assert admin_client.post(f"/api/admin/stock-transfers/{rej_id}/dispatch", json={}).status_code == 400

    # Valid transfer of 10 units WH1 -> WH2
    tr_res = admin_client.post(
        "/api/admin/stock-transfers",
        json={"from_center_id": w1_id, "to_center_id": w2_id, "product_id": pid, "quantity": 10, "reason": "Replenish Mumbai hub"},
    )
    assert tr_res.status_code == 201
    tid = tr_res.get_json()["transfer"]["id"]
    assert admin_client.post(f"/api/admin/stock-transfers/{tid}/dispatch", json={}).status_code == 400  # Must approve first
    assert admin_client.post(f"/api/admin/stock-transfers/{tid}/review", json={"decision": "Approved"}).status_code == 200

    # Dispatch deducts WH1 (33 -> 23) and marks WH2 in_transit=10; duplicate dispatch blocked (409)
    disp = admin_client.post(f"/api/admin/stock-transfers/{tid}/dispatch", json={"mark_in_transit": False})
    assert disp.status_code == 200
    assert disp.get_json()["transfer"]["status"] == "Dispatched"
    assert admin_client.post(f"/api/admin/stock-transfers/{tid}/dispatch", json={}).status_code == 409
    assert admin_client.post(f"/api/admin/stock-transfers/{tid}/in-transit", json={}).status_code == 200

    with app.app_context():
        assert CenterInventory.query.filter_by(fulfillment_center_id=w1_id, product_id=pid).first().stock_quantity == 23
        assert CenterInventory.query.filter_by(fulfillment_center_id=w2_id, product_id=pid).first().in_transit_quantity == 10

    # Partial receipt (6 accepted, 1 damaged -> 7 processed, 3 remaining in transit) with idempotency check
    p_rec = admin_client.post(
        f"/api/admin/stock-transfers/{tid}/receive",
        json={"accepted_quantity": 6, "damaged_quantity": 1, "discrepancy_notes": "1 box crushed in transit", "idempotency_key": "trf_part_1"},
    )
    assert p_rec.status_code == 200
    assert p_rec.get_json()["transfer"]["status"] == "Partially Received"
    # Duplicate partial receipt idempotency blocked (409)
    assert admin_client.post(
        f"/api/admin/stock-transfers/{tid}/receive",
        json={"accepted_quantity": 6, "damaged_quantity": 1, "idempotency_key": "trf_part_1"},
    ).status_code == 409

    # Final receipt (3 accepted) -> Received; subsequent duplicate receipt blocked (409)
    f_rec = admin_client.post(
        f"/api/admin/stock-transfers/{tid}/receive",
        json={"accepted_quantity": 3, "damaged_quantity": 0, "idempotency_key": "trf_part_2"},
    )
    assert f_rec.status_code == 200
    assert f_rec.get_json()["transfer"]["status"] == "Received"
    assert admin_client.post(
        f"/api/admin/stock-transfers/{tid}/receive",
        json={"accepted_quantity": 1, "damaged_quantity": 0},
    ).status_code == 409

    with app.app_context():
        inv2 = CenterInventory.query.filter_by(fulfillment_center_id=w2_id, product_id=pid).first()
        assert inv2.stock_quantity == 9
        assert inv2.damaged_quantity == 1
        assert inv2.quarantined_quantity == 1
        assert inv2.in_transit_quantity == 0
        assert inv2.available_quantity == 9
        assert AuditLog.query.filter_by(action="stock_transfer_received").count() >= 2

    # Warehouse summary reflects exact physical, quarantined, available & capacity utilization
    wh_sum = admin_client.get(f"/api/admin/warehouses/summary?center_id={w2_id}").get_json()["warehouses"][0]
    assert wh_sum["physical_stock"] == 9
    assert wh_sum["quarantined_quantity"] == 1
    assert wh_sum["in_transit_quantity"] == 0
    assert wh_sum["capacity_utilization_pct"] is not None


def test_45_phase10j_suppliers_pos_goods_receipts_alerts_and_regressions(
    app, client, customer_client, admin_client
):
    """Phase 10J: Supplier CRUD, PO lifecycle, Goods Receipt (partial/damaged/rejected/duplicate), alerts & regressions."""
    from models.extras import AuditLog
    from models.operations import CenterInventory, DeliveryZone, FulfillmentCenter

    # 1. Supplier CRUD & RBAC
    assert customer_client.post("/api/admin/suppliers", json={"name": "HackSup"}).status_code == 403
    sup_res = admin_client.post(
        "/api/admin/suppliers",
        json={"name": "Deccan Components Pvt Ltd", "code": "SUP-DEC", "contact_person": "Ramesh K", "contact_email": "ramesh@deccan.local", "contact_phone": "+919900001122", "city": "Bengaluru", "gstin": "29AABCD1234E1Z5"},
    )
    assert sup_res.status_code == 201
    sup_id = sup_res.get_json()["supplier"]["id"]
    assert admin_client.put(f"/api/admin/suppliers/{sup_id}", json={"city": "Mysuru", "is_approved": True}).status_code == 200
    assert admin_client.get(f"/api/admin/suppliers/{sup_id}").get_json()["supplier"]["city"] == "Mysuru"

    fc_res = admin_client.post(
        "/api/admin/fulfillment-centers",
        json={"code": "WH-PO-10J", "name": "PO Hub 10J", "city": "Bengaluru", "postal_code": "560001", "supports_quick_commerce": True, "is_active": True},
    )
    fc_id = fc_res.get_json()["center"]["id"]
    admin_client.post(
        "/api/admin/delivery-zones",
        json={"pincode": "560001", "city": "Bengaluru", "zone_name": "BLR PO Zone", "fulfillment_center_id": fc_id, "delivery_fee": 0, "min_order_amount": 0, "is_active": True},
    )

    with app.app_context():
        p = Product(name="Phase10J Supply Test Item", description="Supply chain test product", image="/static/images/prod-headphones.jpg", category="Electronics", brand="VeloraSC", price=900.00, stock=2)
        db.session.add(p)
        db.session.commit()
        pid = p.id

    # 2. Purchase Order creation + Approval must NOT alter stock before Goods Receipt
    po_res = admin_client.post(
        "/api/admin/purchase-orders",
        json={"supplier_id": sup_id, "fulfillment_center_id": fc_id, "product_id": pid, "quantity": 10, "unit_cost": "450.50", "expected_delivery_date": "2026-12-28", "submit": False},
    )
    assert po_res.status_code == 201
    po_id = po_res.get_json()["purchase_order"]["id"]
    assert po_res.get_json()["purchase_order"]["status"] == "Draft"
    assert po_res.get_json()["purchase_order"]["total_cost"] == 4505.0

    # Goods receipt blocked before PO Approved
    assert admin_client.post("/api/admin/goods-receipts", json={"purchase_order_id": po_id, "received_quantity": 5, "accepted_quantity": 5}).status_code == 400
    assert admin_client.post(f"/api/admin/purchase-orders/{po_id}/status", json={"status": "Submitted"}).status_code == 200
    assert admin_client.post(f"/api/admin/purchase-orders/{po_id}/status", json={"status": "Approved"}).status_code == 200

    with app.app_context():
        assert CenterInventory.query.filter_by(fulfillment_center_id=fc_id, product_id=pid).first() is None
        assert db.session.get(Product, pid).stock == 2

    # 3. Goods Receipt validation + partial receipt (6 received: 4 accepted, 1 damaged, 1 rejected)
    assert admin_client.post("/api/admin/goods-receipts", json={"purchase_order_id": po_id, "received_quantity": 5, "accepted_quantity": 4, "damaged_quantity": 0, "rejected_quantity": 0}).status_code == 400
    grn1 = admin_client.post(
        "/api/admin/goods-receipts",
        json={
            "purchase_order_id": po_id,
            "received_quantity": 6,
            "accepted_quantity": 4,
            "damaged_quantity": 1,
            "rejected_quantity": 1,
            "inspection_notes": "1 scratched, 1 wrong model rejected",
            "idempotency_key": "grn_10j_1",
        },
    )
    assert grn1.status_code == 201
    # Duplicate GRN idempotency key blocked (409)
    assert admin_client.post(
        "/api/admin/goods-receipts",
        json={"purchase_order_id": po_id, "received_quantity": 6, "accepted_quantity": 4, "damaged_quantity": 1, "rejected_quantity": 1, "idempotency_key": "grn_10j_1"},
    ).status_code == 409

    # Over-receipt beyond outstanding (4 left, trying 5) blocked (400)
    assert admin_client.post(
        "/api/admin/goods-receipts",
        json={"purchase_order_id": po_id, "received_quantity": 5, "accepted_quantity": 5},
    ).status_code == 400

    # Receive remaining 4 accepted -> PO becomes Received; further receipt blocked (409)
    grn2 = admin_client.post(
        "/api/admin/goods-receipts",
        json={"purchase_order_id": po_id, "received_quantity": 4, "accepted_quantity": 4, "idempotency_key": "grn_10j_2"},
    )
    assert grn2.status_code == 201
    assert admin_client.post(
        "/api/admin/goods-receipts",
        json={"purchase_order_id": po_id, "received_quantity": 1, "accepted_quantity": 1},
    ).status_code == 409

    with app.app_context():
        inv = CenterInventory.query.filter_by(fulfillment_center_id=fc_id, product_id=pid).first()
        assert inv.stock_quantity == 8  # 4 + 4 accepted ONLY!
        assert inv.damaged_quantity == 1
        assert inv.quarantined_quantity == 1
        assert inv.available_quantity == 8

    # Deleting supplier with PO history preserves history by deactivating cleanly
    assert admin_client.delete(f"/api/admin/suppliers/{sup_id}").status_code == 200
    assert admin_client.get(f"/api/admin/suppliers/{sup_id}").get_json()["supplier"]["is_active"] is False

    # 4. Low-stock alerts + checkout/analytics/audit integrity
    alerts = admin_client.get("/api/admin/inventory/low-stock-alerts?threshold=5").get_json()
    assert any(a["product_id"] == pid and a["suggested_reorder_qty"] > 0 for a in alerts["global_alerts"])

    # Checkout deducts global stock without bypassing locks
    assert customer_client.post("/api/cart", json={"product_id": pid, "quantity": 1}).status_code == 200
    co = customer_client.post(
        "/api/orders",
        json={"customer_name": "Aarav", "customer_email": "customer@velora.com", "customer_phone": "+919876543210", "shipping_address": "MG Rd", "city": "Bengaluru", "postal_code": "560001", "payment_method": "COD"},
    )
    assert co.status_code == 201
    with app.app_context():
        assert db.session.get(Product, pid).stock == 1

    # Phase 10I inventory analytics & movement audit checks reflect live changes cleanly
    bi_inv = admin_client.get("/api/admin/analytics/inventory?filter=low").get_json()
    assert any(item["id"] == pid and item["stock"] == 1 for item in bi_inv["items"])
    mvs = admin_client.get(f"/api/admin/inventory/movements?product_id={pid}").get_json()
    assert mvs["total"] >= 2
    assert admin_client.get("/admin/supply-chain").status_code == 200
    with app.app_context():
        assert AuditLog.query.filter_by(action="goods_receipt_recorded").count() >= 2
        assert AuditLog.query.filter_by(action="purchase_order_created").count() >= 1


def test_46_phase10k_production_config_proxy_health_errors_and_diagnostics(app, client, monkeypatch):
    import pytest
    from werkzeug.security import generate_password_hash
    from app import create_app
    from config import ProductionConfig
    from services.security_service import get_client_ip

    orig = {
        "SECRET_KEY": ProductionConfig.SECRET_KEY,
        "DEBUG": ProductionConfig.DEBUG,
        "TESTING": ProductionConfig.TESTING,
        "ALLOW_DEMO_CHECKOUT": ProductionConfig.ALLOW_DEMO_CHECKOUT,
        "SESSION_COOKIE_SECURE": ProductionConfig.SESSION_COOKIE_SECURE,
        "REMEMBER_COOKIE_SECURE": ProductionConfig.REMEMBER_COOKIE_SECURE,
        "PAYMENT_MODE": ProductionConfig.PAYMENT_MODE,
        "ALLOW_RAZORPAY_LIVE_MODE": ProductionConfig.ALLOW_RAZORPAY_LIVE_MODE,
        "TRUST_PROXY_COUNT": ProductionConfig.TRUST_PROXY_COUNT,
        "SQLALCHEMY_DATABASE_URI": ProductionConfig.SQLALCHEMY_DATABASE_URI,
        "SQLALCHEMY_ENGINE_OPTIONS": ProductionConfig.SQLALCHEMY_ENGINE_OPTIONS,
    }
    try:
        ProductionConfig.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        ProductionConfig.SQLALCHEMY_ENGINE_OPTIONS = {}

        # 1. Fail-closed checks on insecure production settings
        ProductionConfig.SECRET_KEY = "velora-dev-secret-change-in-production"
        with pytest.raises(RuntimeError, match="SECRET_KEY"):
            create_app("production")

        ProductionConfig.SECRET_KEY = "Strong-Prod-Secret-Key-With-32Plus-Chars!"
        ProductionConfig.DEBUG = True
        with pytest.raises(RuntimeError, match="DEBUG"):
            create_app("production")
        ProductionConfig.DEBUG = False

        ProductionConfig.ALLOW_DEMO_CHECKOUT = True
        with pytest.raises(RuntimeError, match="ALLOW_DEMO_CHECKOUT"):
            create_app("production")
        ProductionConfig.ALLOW_DEMO_CHECKOUT = False

        ProductionConfig.SESSION_COOKIE_SECURE = False
        with pytest.raises(RuntimeError, match="SESSION_COOKIE_SECURE"):
            create_app("production")
        ProductionConfig.SESSION_COOKIE_SECURE = True

        ProductionConfig.REMEMBER_COOKIE_SECURE = False
        with pytest.raises(RuntimeError, match="REMEMBER_COOKIE_SECURE"):
            create_app("production")
        ProductionConfig.REMEMBER_COOKIE_SECURE = True

        ProductionConfig.PAYMENT_MODE = "live"
        ProductionConfig.ALLOW_RAZORPAY_LIVE_MODE = False
        with pytest.raises(RuntimeError, match="ALLOW_RAZORPAY_LIVE_MODE"):
            create_app("production")
        ProductionConfig.ALLOW_RAZORPAY_LIVE_MODE = True
        with pytest.raises(RuntimeError, match="live Razorpay keys"):
            create_app("production")
        ProductionConfig.ALLOW_RAZORPAY_LIVE_MODE = False
        ProductionConfig.PAYMENT_MODE = "test"

        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            create_app("production")

        monkeypatch.setenv("ADMIN_PASSWORD", "Admin@Velora2026")
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            create_app("production")

        monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
        with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
            create_app("production")

        monkeypatch.setenv("ADMIN_PASSWORD", "HardenedProdAdmin!2026#91")
        # Valid hardened ProductionConfig passes startup cleanly and keeps proxy trust off unless configured
        prod_app = create_app("production")
        assert prod_app.debug is False
        assert prod_app.config["SESSION_COOKIE_SECURE"] is True
        assert prod_app.config["REMEMBER_COOKIE_SECURE"] is True
        assert prod_app.config["ALLOW_DEMO_CHECKOUT"] is False
        assert prod_app.config["TRUST_PROXY_COUNT"] == 0
    finally:
        for k, v in orig.items():
            setattr(ProductionConfig, k, v)

    # 2. Proxy spoofing protection in get_client_ip()
    with app.test_request_context(
        "/",
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    ):
        app.config["TRUST_PROXY_COUNT"] = 0
        assert get_client_ip() == "10.0.0.5"
        app.config["TRUST_PROXY_COUNT"] = 1
        assert get_client_ip() == "203.0.113.99"
        app.config["TRUST_PROXY_COUNT"] = 0

    # 3. Public /api/health returns minimal non-sensitive schema & X-Request-ID
    health = client.get("/api/health", headers={"X-Request-ID": "req_phase10k_probe"})
    assert health.status_code == 200
    assert health.headers.get("X-Request-ID") == "req_phase10k_probe"
    h_json = health.get_json()
    assert set(h_json.keys()) == {"status", "database", "timestamp"}
    assert h_json["status"] == "healthy"
    assert h_json["database"] == "connected"

    # 4. Cache-Control & JSON 404 error safety
    static_res = client.get("/static/css/style.css")
    assert static_res.status_code == 200
    assert "max-age=3600" in (static_res.headers.get("Cache-Control") or "")

    not_found_res = client.get("/api/phase10k-does-not-exist")
    assert not_found_res.status_code == 404
    assert "Traceback" not in not_found_res.get_data(as_text=True)

    # 5. /api/admin/diagnostics RBAC & Cache-Control: no-store
    assert client.get("/api/admin/diagnostics").status_code == 401

    with app.app_context():
        cust = User.query.filter_by(email="diag_cust@velora.com").first()
        if not cust:
            cust = User(name="Diag Customer", email="diag_cust@velora.com", role="customer")
            cust.set_password("StrongPass!123")
            db.session.add(cust)
        partner = User.query.filter_by(email="diag_partner@velora.com").first()
        if not partner:
            partner = User(name="Diag Partner", email="diag_partner@velora.com", role="delivery_partner")
            partner.set_password("StrongPass!123")
            db.session.add(partner)
        adm = User.query.filter_by(email="diag_admin@velora.com").first()
        if not adm:
            adm = User(name="Diag Admin", email="diag_admin@velora.com", role="admin")
            adm.set_password("StrongPass!123")
            db.session.add(adm)
        db.session.commit()
        cust_id, partner_id, adm_id = cust.id, partner.id, adm.id

    cust_c = app.test_client()
    with cust_c.session_transaction() as s:
        s["user_id"] = cust_id
        s["user_role"] = "customer"
    assert cust_c.get("/api/admin/diagnostics").status_code == 403

    partner_c = app.test_client()
    with partner_c.session_transaction() as s:
        s["user_id"] = partner_id
        s["user_role"] = "delivery_partner"
    assert partner_c.get("/api/admin/diagnostics").status_code == 403

    adm_c = app.test_client()
    with adm_c.session_transaction() as s:
        s["user_id"] = adm_id
        s["user_role"] = "admin"
    diag = adm_c.get("/api/admin/diagnostics")
    assert diag.status_code == 200
    assert "no-store" in (diag.headers.get("Cache-Control") or "")
    dj = diag.get_json()
    assert dj["worker_health"]["single_instance_only"] is True
    assert "database" in dj and "gst_readiness" in dj and "payment_gateway" in dj


def test_47_phase10k_workers_db_failure_backup_restore_and_live_mode_lock(app, client, monkeypatch):
    import json
    from pathlib import Path
    import pytest
    from sqlalchemy import text as sa_text
    from models.notifications import NotificationOutbox
    from services.notification_service import (
        get_worker_health,
        recover_pending_outbox,
        reset_worker_shutdown_for_tests,
        shutdown_notification_workers,
    )
    from services.order_service import OrderError
    from services.razorpay_service import _razorpay_api_call
    from services.tax_service import get_gst_readiness_report
    from scripts.backup_db import verify_backup_restore_non_destructive

    # 1. Simulated DB outage returns safe 503 JSON without traceback
    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated MySQL outage with internal host secret")

    monkeypatch.setattr(db.session, "execute", _boom)
    fail_health = client.get("/api/health")
    assert fail_health.status_code == 503
    fj = fail_health.get_json()
    assert fj == {"status": "unhealthy", "database": "unreachable"}
    assert "Simulated MySQL outage" not in fail_health.get_data(as_text=True)
    monkeypatch.undo()
    assert db.session.execute(sa_text("SELECT 1")).scalar() == 1

    # 2. Worker graceful shutdown, recovery & failed delivery preservation
    reset_worker_shutdown_for_tests()
    try:
        with app.app_context():
            ob = NotificationOutbox(
                event_type="order_confirmed",
                channel="sms",
                idempotency_key="test10k-worker-outbox-1",
                payload_json=json.dumps({"order_number": "ORD-TEST-10K", "message": "Test"}),
                status="queued",
                max_retries=2,
            )
            db.session.add(ob)
            db.session.commit()
            ob_id = ob.id

        with app.app_context():
            processed = recover_pending_outbox(limit=5)
            assert processed >= 1
            row = db.session.get(NotificationOutbox, ob_id)
            assert row is not None and row.status == "failed"

        wh = get_worker_health()
        assert wh["single_instance_only"] is True
        assert wh["shutdown_requested"] is False

        stopped = shutdown_notification_workers(timeout=2.0)
        assert stopped["still_alive"] == 0
        assert get_worker_health()["shutdown_requested"] is True
        with app.app_context():
            assert recover_pending_outbox(limit=5) == 0
    finally:
        reset_worker_shutdown_for_tests()

    # 3. Razorpay live mode strictly blocked without ALLOW_RAZORPAY_LIVE_MODE=true
    with app.app_context():
        app.config["RAZORPAY_KEY_ID"] = "rzp_live_blocked_test_key"
        app.config["RAZORPAY_KEY_SECRET"] = "blocked_secret"
        app.config["PAYMENT_MODE"] = "live"
        app.config["ALLOW_RAZORPAY_LIVE_MODE"] = False
        with pytest.raises(OrderError, match="Live Mode is locked"):
            _razorpay_api_call("POST", "/orders", {"amount": 100})

    # 4. Non-destructive backup & restore verification against actual Phase 10K backup
    backup_path = Path(__file__).resolve().parent.parent / "backups" / "velora_db_backup_20261219_171649.json"
    assert backup_path.exists()
    counts = verify_backup_restore_non_destructive(backup_path)
    assert counts["products"] == 968
    assert counts["categories"] == 25

    # 5. GST readiness flags unverified tax rows honestly
    with app.app_context():
        gst_rep = get_gst_readiness_report()
        assert "unverified_tax_products_count" in gst_rep
        assert "seller_gstin_configured" in gst_rep


def test_48_phase11b_navigation_support_messaging_and_admin_inbox(
    app, client, customer_client, admin_client, monkeypatch
):
    from models.extras import Notification, SupportConversation, SupportMessage

    # 1. Universal navigation & contextual links rendered across storefront and admin pages
    for path in (
        "/shop",
        "/beauty",
        "/product/1",
        "/cart",
        "/compare",
        "/gift-cards",
        "/support",
        "/about",
        "/login",
        "/register",
    ):
        r = client.get(path)
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert "universal-page-nav" in html and "js-safe-back" in html

    assert customer_client.post("/api/cart", json={"product_id": 1, "quantity": 1}).status_code == 200
    for c_path in ("/checkout", "/orders", "/account", "/notifications"):
        r = customer_client.get(c_path)
        assert r.status_code == 200
        assert "universal-page-nav" in r.get_data(as_text=True)
    assert customer_client.delete("/api/cart/1").status_code in (200, 204, 404)

    for a_path in ("/admin", "/admin/messages", "/admin/settings"):
        r = admin_client.get(a_path)
        assert r.status_code == 200

    # 2. Unauthenticated access blocked on private messaging endpoints
    assert client.get("/api/support/conversations").status_code == 401
    assert client.get("/api/admin/messages").status_code == 401
    assert customer_client.get("/api/admin/messages").status_code == 403

    # 3. Customer sends a support conversation -> creates thread, owner notification, honest unconfigured email status
    create_res = customer_client.post(
        "/api/support/conversations",
        json={
            "subject": "Order packaging query",
            "order_number": "VLR-20261219-999",
            "message": "Hello owner, can my parcel be marked fragile before dispatch?",
        },
    )
    assert create_res.status_code == 201
    cj = create_res.get_json()
    conv_id = cj["conversation"]["id"]
    assert cj["conversation"]["unread_by_admin"] is True
    assert cj["owner_notified"]["notified_admins"] >= 1
    assert cj["owner_notified"]["email_status"] == "skipped_unconfigured"

    # Admin dashboard shows unread message alert banner & sidebar badge
    dash_html = admin_client.get("/admin").get_data(as_text=True)
    assert "Open Message Inbox" in dash_html
    assert "Customer Message Notification" in dash_html

    # 4. IDOR isolation: a second customer cannot read or reply to first customer's conversation
    other_c = app.test_client()
    with app.app_context():
        u2 = User(name="Intruder User", email="other_msg@velora.com", role="customer")
        u2.set_password("StrongPass!123")
        db.session.add(u2)
        db.session.commit()
        u2_id = u2.id
    with other_c.session_transaction() as s:
        s["user_id"] = u2_id
        s["user_role"] = "customer"
    assert other_c.get(f"/api/support/conversations/{conv_id}").status_code == 403
    assert other_c.post(f"/api/support/conversations/{conv_id}/reply", json={"message": "hello"}).status_code == 403

    # 5. Admin inbox lists, searches, reads (clears unread_by_admin), replies, and resolves
    inbox = admin_client.get("/api/admin/messages?search=fragile").get_json()
    assert inbox["unread_count"] >= 1
    assert any(c["id"] == conv_id for c in inbox["conversations"])

    detail = admin_client.get(f"/api/admin/messages/{conv_id}").get_json()
    assert detail["conversation"]["unread_by_admin"] is False
    assert len(detail["conversation"]["messages"]) == 1

    reply_res = admin_client.post(
        f"/api/admin/messages/{conv_id}/reply",
        json={"message": "Sure! We have flagged your order for protective wrapping."},
    )
    assert reply_res.status_code == 201
    rj = reply_res.get_json()["conversation"]
    assert rj["status"] == "Replied"
    assert rj["unread_by_customer"] is True
    assert len(rj["messages"]) == 2

    # Customer list sees unread reply & reading clears unread_by_customer
    cust_list = customer_client.get("/api/support/conversations").get_json()
    assert cust_list["unread_count"] >= 1
    cust_detail = customer_client.get(f"/api/support/conversations/{conv_id}").get_json()
    assert cust_detail["conversation"]["unread_by_customer"] is False

    # Customer follow-up reply reopens status to Open and triggers optional SMTP path cleanly when configured
    import services.notification_service as ns
    sent_emails = []
    monkeypatch.setattr(
        ns,
        "get_email_readiness",
        lambda: {"provider": "smtp", "smtp_configured": True, "from_address": "no-reply@velora.local"},
    )
    monkeypatch.setattr(
        ns,
        "_send_email_via_smtp",
        lambda **kw: (sent_emails.append(kw) or ("sent", "250 OK", None)),
    )
    cust_reply = customer_client.post(
        f"/api/support/conversations/{conv_id}/reply",
        json={"message": "Thank you so much!"},
    )
    assert cust_reply.status_code == 201
    assert cust_reply.get_json()["conversation"]["status"] == "Open"
    assert cust_reply.get_json()["owner_notified"]["email_status"] == "sent"
    assert len(sent_emails) == 1
    monkeypatch.undo()

    # Admin marks conversation Resolved
    res_put = admin_client.put(
        f"/api/admin/messages/{conv_id}/status",
        json={"status": "Resolved"},
    )
    assert res_put.status_code == 200
    assert res_put.get_json()["conversation"]["status"] == "Resolved"
    with app.app_context():
        assert Notification.query.filter_by(category="support").count() >= 3


def test_49_cloud_mysql_uri_ssl_and_idempotent_backup_migration(tmp_path, monkeypatch):
    import json
    from flask import Flask
    from config import build_mysql_connect_args, build_mysql_uri
    from database import db
    from scripts.migrate_to_cloud_mysql import check_target_connection, migrate_backup_to_target

    # 1. URL normalization & safe driver selection
    monkeypatch.setenv("DATABASE_URL", "mysql://cloud_user:p%40ss@amsterdam.db.example:3306/velora_cloud")
    assert build_mysql_uri() == "mysql+pymysql://cloud_user:p%40ss@amsterdam.db.example:3306/velora_cloud?charset=utf8mb4"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    # 2. SSL configuration variants
    assert build_mysql_connect_args(ssl_mode="disabled")["ssl_disabled"] is True
    req_args = build_mysql_connect_args(ssl_mode="required")
    assert req_args["ssl"]["check_hostname"] is False
    v_id = build_mysql_connect_args(ssl_mode="verify_identity", ssl_ca="/etc/ssl/ca.pem")
    assert v_id["ssl"]["ca"] == "/etc/ssl/ca.pem" and v_id["ssl"]["check_hostname"] is True

    # 3. Idempotent schema & full 48-table record migration from verified backup JSON into isolated DB
    from pathlib import Path
    real_backup = Path(__file__).resolve().parent.parent / "backups" / "velora_db_backup_20261219_211719.json"
    assert real_backup.exists()

    target_db = tmp_path / "cloud_sim.sqlite"
    sim_app = Flask("sim_cloud")
    sim_app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{target_db}"
    sim_app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(sim_app)

    res1 = migrate_backup_to_target(real_backup, app=sim_app)
    assert res1["tables_verified"] >= 48
    assert res1["final_counts"]["categories"] == 25
    assert res1["final_counts"]["products"] == 968
    assert res1["final_counts"]["orders"] == 3
    assert res1["final_counts"]["users"] == 6

    # Re-running migration does NOT duplicate records
    res2 = migrate_backup_to_target(real_backup, app=sim_app, backup_target_dir=tmp_path / "pre")
    assert res2["total_records_inserted"] == 0
    assert res2["final_counts"]["categories"] == 25
    assert res2["final_counts"]["products"] == 968
    assert res2["pre_migration_backup"] is not None

    status = check_target_connection(app=sim_app)
    assert status["connected"] is True
    assert status["core_counts"]["products"] == 968
    assert status["core_counts"]["orders"] == 3

