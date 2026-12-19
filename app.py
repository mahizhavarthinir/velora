import logging
from logging.handlers import RotatingFileHandler
import os
from flask import Flask, jsonify, render_template, request, session
from sqlalchemy import text
from config import config_by_name
from database import bcrypt, db, init_db_and_seed
from services.auth_service import get_current_user
from services.cart_service import get_cart_summary
from services.currency_service import (
    format_price,
    get_active_currency,
    get_inr_to_usd_info,
)
from services.security_service import (
    apply_security_headers,
    get_or_create_csrf_token,
    validate_csrf_request,
)


def create_app(config_name: str | None = None) -> Flask:
    """Application factory for the VELORA e-commerce platform."""
    env_name = config_name or os.getenv("FLASK_ENV", "development")
    cfg = config_by_name.get(env_name, config_by_name["development"])

    app = Flask(__name__)
    app.config.from_object(cfg)

    if env_name == "production":
        sk = str(app.config.get("SECRET_KEY") or "").strip()
        if not sk or sk == "velora-dev-secret-change-in-production" or len(sk) < 24:
            raise RuntimeError(
                "Production startup blocked: configure a strong SECRET_KEY (>= 24 chars) in .env."
            )

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    os.makedirs(log_dir, exist_ok=True)
    if not any(isinstance(h, RotatingFileHandler) for h in app.logger.handlers):
        fh = RotatingFileHandler(
            os.path.join(log_dir, "velora.log"),
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        app.logger.addHandler(fh)
        app.logger.setLevel(logging.INFO)

    db.init_app(app)
    bcrypt.init_app(app)

    # Register blueprints
    from routes.auth import auth_bp
    from routes.products import products_bp
    from routes.cart import cart_bp
    from routes.orders import orders_bp
    from routes.admin import admin_bp
    from routes.features import features_bp
    from routes.operations import operations_bp
    from routes.beauty import beauty_bp
    from routes.supply_chain import supply_chain_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(cart_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(features_bp)
    app.register_blueprint(operations_bp)
    app.register_blueprint(beauty_bp)
    app.register_blueprint(supply_chain_bp)

    @app.before_request
    def enforce_csrf_protection():
        ok, err_msg = validate_csrf_request()
        if not ok:
            if request.path.startswith("/api/"):
                return jsonify({"error": err_msg}), 403
            return render_template(
                "error.html",
                code=403,
                title="Security Check Failed",
                message=err_msg,
            ), 403

    @app.after_request
    def add_security_headers(response):
        return apply_security_headers(response)

    @app.route("/api/health", methods=["GET"])
    def api_health():
        try:
            db.session.execute(text("SELECT 1"))
            db_ok = True
        except Exception as exc:
            app.logger.error("Health check DB error: %s", type(exc).__name__)
            return jsonify({"status": "unhealthy", "database": "unreachable"}), 503

        from services.razorpay_service import get_razorpay_config

        rzp = get_razorpay_config()
        return jsonify(
            {
                "status": "healthy",
                "database": "connected" if db_ok else "error",
                "dialect": db.engine.dialect.name,
                "payment_mode": rzp["mode"],
                "razorpay_key_type": rzp["key_type"],
            }
        ), 200

    @app.context_processor
    def inject_globals():
        user = None
        cart_count = 0
        categories = []
        unread_notifications = 0
        active_currency = "INR"
        fx_info = {"rate": 0.011, "source": "live-cache", "fetched_at": ""}
        try:
            active_currency = get_active_currency()
            fx_info = get_inr_to_usd_info()
            user = get_current_user()
            summary = get_cart_summary(user.id if user else None)
            cart_count = summary["item_count"]
            from models.product import Category
            from models.extras import Notification

            categories = Category.query.order_by(Category.id.asc()).all()
            if user:
                unread_notifications = Notification.query.filter_by(
                    user_id=user.id, is_read=False
                ).count()
        except Exception:
            pass
        return {
            "current_user": user,
            "cart_count": cart_count,
            "nav_categories": categories,
            "unread_notifications": unread_notifications,
            "active_currency": active_currency,
            "fx_rate_usd": fx_info.get("rate", 0.011),
            "fx_source": fx_info.get("source", ""),
            "format_price": format_price,
            "csrf_token": get_or_create_csrf_token(),
            "delivery_pincode": session.get("delivery_pincode") or (user.delivery_pincode if user and user.delivery_pincode else ""),
        }

    @app.errorhandler(403)
    def forbidden(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Access denied."}), 403
        return render_template("error.html", code=403, title="Access Denied", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("error.html", code=404, title="Page Not Found", message="The page you are looking for does not exist."), 404

    @app.errorhandler(500)
    def server_error(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "An internal server error occurred."}), 500
        return render_template("error.html", code=500, title="Server Error", message="Something went wrong on our end. Please try again."), 500

    @app.cli.command("init-db")
    def init_db_command():
        """Create/upgrade tables and seed initial VELORA data in MySQL."""
        init_db_and_seed()
        print("VELORA database initialized and seeded successfully.")

    return app


app = create_app()


if __name__ == "__main__":
    with app.app_context():
        try:
            init_db_and_seed()
            print("Database connected and verified.")
        except Exception as exc:
            print(
                "\n[WARNING] Could not connect to MySQL on startup.\n"
                "Ensure MySQL is running and credentials in .env are valid.\n"
                f"Details: {exc}\n"
            )
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=app.config.get("DEBUG", True))
