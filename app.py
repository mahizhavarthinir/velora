import os
from flask import Flask, jsonify, render_template, request
from config import config_by_name
from database import bcrypt, db, init_db_and_seed
from services.auth_service import get_current_user
from services.cart_service import get_cart_summary


def create_app(config_name: str | None = None) -> Flask:
    """Application factory for the VELORA e-commerce platform."""
    env_name = config_name or os.getenv("FLASK_ENV", "development")
    cfg = config_by_name.get(env_name, config_by_name["development"])

    app = Flask(__name__)
    app.config.from_object(cfg)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    bcrypt.init_app(app)

    # Register blueprints
    from routes.auth import auth_bp
    from routes.products import products_bp
    from routes.cart import cart_bp
    from routes.orders import orders_bp
    from routes.admin import admin_bp
    from routes.features import features_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(cart_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(features_bp)

    @app.context_processor
    def inject_globals():
        user = None
        cart_count = 0
        categories = []
        unread_notifications = 0
        try:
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
