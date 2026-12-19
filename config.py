import os
from datetime import timedelta
from urllib.parse import quote_plus
from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, ".env"))


def build_mysql_uri() -> str:
    """Build the MySQL SQLAlchemy connection URI from environment variables."""
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url:
        return explicit_url

    db_user = quote_plus(os.getenv("DB_USER", "root"))
    db_password = quote_plus(os.getenv("DB_PASSWORD", ""))
    db_host = os.getenv("DB_HOST", "127.0.0.1")
    db_port = os.getenv("DB_PORT", "3306")
    db_name = os.getenv("DB_NAME", "velora_db")

    auth = f"{db_user}:{db_password}" if db_password else db_user
    return f"mysql+pymysql://{auth}@{db_host}:{db_port}/{db_name}?charset=utf8mb4"


class Config:
    """Base application configuration using MySQL."""

    SECRET_KEY = os.getenv("SECRET_KEY", "velora-dev-secret-change-in-production")
    SQLALCHEMY_DATABASE_URI = build_mysql_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {
            "pool_pre_ping": True,
            "pool_recycle": 280,
            "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
            "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
            "connect_args": {
                "connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
                "read_timeout": int(os.getenv("DB_READ_TIMEOUT", "30")),
                "write_timeout": int(os.getenv("DB_WRITE_TIMEOUT", "30")),
            },
        }
        if SQLALCHEMY_DATABASE_URI.startswith("mysql")
        else {"pool_pre_ping": True}
    )

    # Session, Proxy & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("FLASK_ENV") == "production"
    REMEMBER_COOKIE_SECURE = os.getenv("FLASK_ENV") == "production"
    TRUST_PROXY_COUNT = int(os.getenv("TRUST_PROXY_COUNT", "0"))
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Uploads
    UPLOAD_FOLDER = os.path.join(basedir, "static", "images", "uploads")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

    # Commerce Rules (Base Currency: INR)
    FREE_SHIPPING_THRESHOLD = 999.00
    STANDARD_SHIPPING_FEE = 79.00
    DEFAULT_PAGE_SIZE = 25

    # SMS / OTP & Indian TRAI DLT Configuration
    SMS_PROVIDER = os.getenv("SMS_PROVIDER", "development").strip().lower()
    SMS_MODE = os.getenv("SMS_MODE", "development").strip().lower()
    MSG91_AUTH_KEY = os.getenv("MSG91_AUTH_KEY", "").strip()
    MSG91_SENDER_ID = os.getenv("MSG91_SENDER_ID", "VELORA").strip()
    MSG91_DLT_PE_ID = (os.getenv("MSG91_DLT_PE_ID") or os.getenv("SMS_ENTITY_ID", "")).strip()
    SMS_ENTITY_ID = MSG91_DLT_PE_ID
    MSG91_WEBHOOK_SECRET = os.getenv("MSG91_WEBHOOK_SECRET", "").strip()
    # Per-event TRAI DLT Template IDs
    MSG91_DLT_TE_ID_OTP_REGISTER = (os.getenv("MSG91_DLT_TE_ID_OTP_REGISTER") or os.getenv("MSG91_DLT_TE_ID_OTP", "")).strip()
    MSG91_DLT_TE_ID_OTP_LOGIN = (os.getenv("MSG91_DLT_TE_ID_OTP_LOGIN") or os.getenv("MSG91_DLT_TE_ID_OTP", "")).strip()
    MSG91_DLT_TE_ID_ORDER_CONFIRMED = (os.getenv("MSG91_DLT_TE_ID_ORDER_CONFIRMED") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    MSG91_DLT_TE_ID_PAYMENT_CONFIRMED = (os.getenv("MSG91_DLT_TE_ID_PAYMENT_CONFIRMED") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    MSG91_DLT_TE_ID_PAYMENT_FAILED = (os.getenv("MSG91_DLT_TE_ID_PAYMENT_FAILED") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    MSG91_DLT_TE_ID_ORDER_PROCESSING = (os.getenv("MSG91_DLT_TE_ID_ORDER_PROCESSING") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    MSG91_DLT_TE_ID_ORDER_SHIPPED = (os.getenv("MSG91_DLT_TE_ID_ORDER_SHIPPED") or os.getenv("MSG91_DLT_TE_ID_SHIPPING", "")).strip()
    MSG91_DLT_TE_ID_OUT_FOR_DELIVERY = (os.getenv("MSG91_DLT_TE_ID_OUT_FOR_DELIVERY") or os.getenv("MSG91_DLT_TE_ID_SHIPPING", "")).strip()
    MSG91_DLT_TE_ID_ORDER_DELIVERED = (os.getenv("MSG91_DLT_TE_ID_ORDER_DELIVERED") or os.getenv("MSG91_DLT_TE_ID_SHIPPING", "")).strip()
    MSG91_DLT_TE_ID_ORDER_CANCELLED = (os.getenv("MSG91_DLT_TE_ID_ORDER_CANCELLED") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    MSG91_DLT_TE_ID_REFUND_UPDATE = (os.getenv("MSG91_DLT_TE_ID_REFUND_UPDATE") or os.getenv("MSG91_DLT_TE_ID_ORDER", "")).strip()
    # Legacy grouped keys preserved
    MSG91_DLT_TE_ID_OTP = MSG91_DLT_TE_ID_OTP_LOGIN
    MSG91_DLT_TE_ID_ORDER = MSG91_DLT_TE_ID_ORDER_CONFIRMED
    MSG91_DLT_TE_ID_SHIPPING = MSG91_DLT_TE_ID_ORDER_SHIPPED
    OTP_EXPIRY_MINUTES = int(os.getenv("OTP_EXPIRY_MINUTES", "10"))
    OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "30"))
    OTP_MAX_RESENDS_PER_WINDOW = int(os.getenv("OTP_MAX_RESENDS_PER_WINDOW", "5"))

    # Email Notification Configuration (Provider-independent; never claimed delivered if logged locally)
    EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "development").strip().lower()
    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
    SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").strip().lower() in ("1", "true", "yes")
    EMAIL_FROM_ADDRESS = os.getenv("EMAIL_FROM_ADDRESS", "no-reply@velora.local").strip()
    EMAIL_FROM_NAME = os.getenv("EMAIL_FROM_NAME", "VELORA Commerce").strip()

    # Razorpay Payment Gateway Configuration (Base Currency: INR)
    PAYMENT_MODE = os.getenv("PAYMENT_MODE", "development").strip().lower()
    RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
    RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
    ALLOW_RAZORPAY_LIVE_MODE = os.getenv("ALLOW_RAZORPAY_LIVE_MODE", "false").strip().lower() == "true"
    ALLOW_DEMO_CHECKOUT = os.getenv("FLASK_ENV", "development").strip().lower() != "production"
    STRICT_GST_REQUIRED = os.getenv("STRICT_GST_REQUIRED", "false").strip().lower() == "true"


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False
    TESTING = False
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"
    SEND_FILE_MAX_AGE_DEFAULT = 3600
    TRUST_PROXY_COUNT = int(os.getenv("TRUST_PROXY_COUNT", "1"))
    ALLOW_DEMO_CHECKOUT = False
    ALLOW_RAZORPAY_LIVE_MODE = os.getenv("ALLOW_RAZORPAY_LIVE_MODE", "false").strip().lower() == "true"


class TestingConfig(Config):
    DEBUG = False
    TESTING = True
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_ENGINE_OPTIONS = {}
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URI", "sqlite:///:memory:")


config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
