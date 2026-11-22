import logging
import sys
from flask import jsonify, request, session
from flask_login import current_user, login_required
from pathlib import Path
from flask import Flask, render_template
from flask_cors import CORS
from config import Config
from database.db import get_db, close_db, init_db
from database.seed import seed_database
from routes.dashboard import dashboard_bp
from routes.api import api_bp
from routes.rooms import rooms_bp
from routes.reports import reports_bp
from routes.settings import settings_bp
from routes.ai_insights import ai_bp
from auth import auth_bp, login_manager, csrf_token
from routes.oauth import oauth_bp
from services.oauth_service import init_oauth
from realtime import init_realtime, socketio
from ai.assistant import set_assistant_config


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    production = app.config.get("FLASK_ENV") == "production"
    app.secret_key = app.config.get("SESSION_SECRET") or app.config.get("SECRET_KEY")
    if production:
        missing = [
            name for name, value in (
                ("DATABASE_URL", app.config.get("DATABASE_URL")),
                ("SESSION_SECRET", app.secret_key),
                ("ADMIN_USERNAME", app.config.get("ADMIN_USERNAME")),
                ("ADMIN_PASSWORD", app.config.get("ADMIN_PASSWORD")),
            ) if not value
        ]
        if str(app.config.get("DATABASE_URL", "")).startswith("sqlite"):
            missing.append("DATABASE_URL (PostgreSQL required)")
        if missing:
            raise RuntimeError(
                "Missing required production environment variables: " + ", ".join(missing)
            )
        insecure = {"change-me", "admin", "password", "development-only", ""}
        if (str(app.config.get("SESSION_SECRET", "")).lower() in insecure
                or str(app.config.get("ADMIN_PASSWORD", "")).lower() in insecure
                or str(app.config.get("ADMIN_USERNAME", "")).lower() in {"admin", "root", ""}):
            raise RuntimeError("Refusing to start with default production secrets")
    else:
        app.secret_key = app.secret_key or "development-only-session-secret"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = production
    CORS(app, resources={
        r"/api/*": {
            "origins": [
                "http://127.0.0.1:5000",
                "http://localhost:5000",
            ]
        }
    })
    @app.before_request
    def csrf_protect():
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.path.startswith("/api/") and not current_user.is_authenticated:
                return jsonify({"error": "Authentication required"}), 401
            if request.path in {"/login", "/register", "/verify-email", "/forgot-password", "/reset-password", "/auth/apple/callback"}:
                return None
            supplied = request.headers.get("X-CSRF-Token")
            if not supplied:
                payload = request.get_json(silent=True) or {}
                supplied = payload.get("_csrf_token") if isinstance(payload, dict) else None
            if not supplied:
                supplied = request.form.get("csrf_token") or request.form.get("_csrf_token")
            if supplied != session.get("_csrf_token"):
                return jsonify({"error": "Invalid CSRF token"}), 403

    app.config["LOG_FILE"].parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(rooms_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(ai_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(oauth_bp)
    init_oauth(app)
    @app.route("/audit")
    @login_required
    def audit_page():
        return render_template("audit.html")

    @app.route("/system-health")
    @login_required
    def system_health_page():
        return render_template("system_health.html")
    set_assistant_config(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    init_realtime(app)
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()
        seed_database(get_db())

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=app.config.get("DEBUG", False))
