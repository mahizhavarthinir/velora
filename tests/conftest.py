import os
import pytest
from app import create_app
from database import db, init_db_and_seed
from services.security_service import reset_rate_limits


@pytest.fixture()
def app(monkeypatch):
    # Ensure test isolation regardless of local .env admin credentials
    reset_rate_limits()
    monkeypatch.setenv("ADMIN_EMAIL", "admin@velora.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin@Velora2026")
    application = create_app("testing")
    with application.app_context():
        init_db_and_seed()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def customer_client(app):
    client = app.test_client()
    res = client.post(
        "/api/login",
        json={"email": "customer@velora.com", "password": "Customer@2026"},
    )
    assert res.status_code == 200
    return client


@pytest.fixture()
def admin_client(app):
    client = app.test_client()
    res = client.post(
        "/api/login",
        json={
            "email": os.environ["ADMIN_EMAIL"],
            "password": os.environ["ADMIN_PASSWORD"],
        },
    )
    assert res.status_code == 200
    return client
