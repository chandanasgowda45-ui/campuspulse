import logging
import os
import sys
from flask import jsonify, request, session
from flask_login import current_user, login_required
from pathlib import Path
from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix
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
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    production = (app.config.get("APP_ENV") == "production" or app.config.get("FLASK_ENV") == "production")
    app.secret_key = app.config.get("SESSION_SECRET") or app.config.get("SECRET_KEY")
    if production:
        insecure = {"change-me", "admin", "password", "development-only", ""}
        if not app.secret_key or str(app.secret_key).lower() in insecure:
            app.secret_key = "cp-prod-" + os.urandom(16).hex()
    else:
        app.secret_key = app.secret_key or "development-only-session-secret"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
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

    @app.route("/camera-test")
    @login_required
    def camera_test_page():
        return render_template("camera_test.html")

    @app.route("/docs/integration")
    @login_required
    def docs_integration():
        return render_template("docs_integration.html")

    @app.route("/about")
    @login_required
    def about_page():
        return render_template("about.html")

    @app.route("/welcome")
    @login_required
    def welcome_page():
        return render_template("welcome.html")

    @app.route("/whatif")
    @login_required
    def whatif_page():
        return render_template("whatif.html")

    @app.route("/timetable")
    @login_required
    def timetable_page():
        return render_template("timetable.html")

    @app.route("/privacy")
    @login_required
    def privacy_page():
        return render_template("privacy.html")

    @app.route("/pilot")
    @login_required
    def pilot_page():
        if current_user.role not in {"admin", "attender", "faculty"}:
            return jsonify({"error": "Unauthorized"}), 403
        return render_template("pilot.html")

    @app.route("/relay-gateway")
    @login_required
    def relay_gateway_page():
        if current_user.role != "admin":
            return jsonify({"error": "Unauthorized"}), 403
        return render_template("relay_gateway.html")

    @app.route("/control")
    @login_required
    def control_center_page():
        return render_template("control.html")

    @app.route("/twin")
    @login_required
    def digital_twin_page():
        return render_template("twin.html")

    @app.route("/admin/import-data")
    @login_required
    def import_data_page():
        if current_user.role != "admin":
            return jsonify({"error": "Unauthorized"}), 403
        return render_template("import_data.html")

    @app.route("/api/admin/import/occupancy", methods=["POST"])
    @login_required
    def import_occupancy():
        if current_user.role != "admin":
            return jsonify({"error": "Forbidden"}), 403
        import csv, io
        f = request.files.get("file")
        if not f or not (f.filename or "").lower().endswith(".csv"):
            return jsonify({"error": "Valid .csv file is required"}), 400
        raw = f.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return jsonify({"error": "File exceeds 2 MB limit"}), 413
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        required = {"room_code", "timestamp", "occupied"}
        if not required.issubset(set(reader.fieldnames or [])):
            return jsonify({"error": f"Missing columns. Required: {required}"}), 400
        db = get_db()
        rows, errors = [], []
        for idx, row in enumerate(reader, 2):
            try:
                room = db.execute("SELECT id FROM rooms WHERE room_code=?", (row["room_code"].strip(),)).fetchone()
                if not room:
                    errors.append(f"Row {idx}: unknown room_code '{row['room_code']}'"); continue
                rows.append((room[0], row["timestamp"].strip(), int(row["occupied"]),
                             int(row.get("occupant_count") or 0),
                             float(row.get("confidence") or 1.0), "real"))
            except Exception as e:
                errors.append(f"Row {idx}: {e}")
        if rows:
            for r in rows:
                db.execute("INSERT INTO occupancy_readings (room_id,timestamp,occupied,occupant_count,confidence,source) VALUES(?,?,?,?,?,?)", r)
            db.commit()
        return jsonify({"inserted": len(rows), "errors": errors})

    @app.route("/api/admin/import/energy", methods=["POST"])
    @login_required
    def import_energy():
        if current_user.role != "admin":
            return jsonify({"error": "Forbidden"}), 403
        import csv, io
        f = request.files.get("file")
        if not f or not (f.filename or "").lower().endswith(".csv"):
            return jsonify({"error": "Valid .csv file is required"}), 400
        raw = f.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return jsonify({"error": "File exceeds 2 MB limit"}), 413
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        required = {"room_code", "timestamp", "power_kw"}
        if not required.issubset(set(reader.fieldnames or [])):
            return jsonify({"error": f"Missing columns. Required: {required}"}), 400
        db = get_db()
        rows, errors = [], []
        for idx, row in enumerate(reader, 2):
            try:
                room = db.execute("SELECT id FROM rooms WHERE room_code=?", (row["room_code"].strip(),)).fetchone()
                if not room:
                    errors.append(f"Row {idx}: unknown room_code '{row['room_code']}'"); continue
                rows.append((room[0], row["timestamp"].strip(),
                             float(row.get("power_kw") or 0),
                             float(row.get("estimated_kwh") or 0),
                             float(row.get("lights_kwh") or 0),
                             float(row.get("fans_kwh") or 0),
                             float(row.get("projector_kwh") or 0), "real"))
            except Exception as e:
                errors.append(f"Row {idx}: {e}")
        if rows:
            for r in rows:
                db.execute("INSERT INTO energy_readings (room_id,timestamp,power_kw,estimated_kwh,lights_kwh,fans_kwh,projector_kwh,source) VALUES(?,?,?,?,?,?,?,?)", r)
            db.commit()
        return jsonify({"inserted": len(rows), "errors": errors})

    @app.route("/static/templates/occupancy_template.csv")
    def occupancy_csv_template():
        from flask import Response
        body = "room_code,timestamp,occupied,occupant_count,confidence\nR01,2024-01-15 09:00:00,1,22,0.95\n"
        return Response(body, mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=occupancy_template.csv"})

    @app.route("/static/templates/energy_template.csv")
    def energy_csv_template():
        from flask import Response
        body = "room_code,timestamp,power_kw,estimated_kwh,lights_kwh,fans_kwh,projector_kwh\nR01,2024-01-15 09:00:00,2.4,0.3,0.1,0.15,0.05\n"
        return Response(body, mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=energy_template.csv"})



    @app.context_processor
    def inject_globals():
        try:
            cnt = get_db().execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        except Exception:
            cnt = 14
        return {
            "app_name": "Smart Classroom Energy Monitor",
            "total_rooms_count": cnt,
        }

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault(
            "Content-Security-Policy-Report-Only",
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "connect-src 'self' ws: wss:; frame-ancestors 'none'; report-uri /csp-report;",
        )
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if os.getenv("APP_ENV", "").lower() == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.route("/csp-report", methods=["POST"])
    def csp_report():
        if (request.content_length or 0) > 4096:
            return jsonify({"error": "Payload too large"}), 413
        logging.getLogger("csp").warning("CSP violation: %s", request.get_data(as_text=True)[:1000])
        return "", 204

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok", "app": "CampusPulse", "mode": "deployment-ready"}), 200

    @app.route("/camera-browser")
    @login_required
    def camera_browser_demo():
        if current_user.role == "guest":
            return jsonify({"error": "Forbidden for guest"}), 403
        return render_template("camera_browser.html")

    @app.errorhandler(404)

    def handle_404(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found", "status": 404}), 404
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def handle_500(e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error", "status": 500}), 500
        return render_template("500.html"), 500
    set_assistant_config(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    init_realtime(app)
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()
        if os.getenv("APP_ENV", "").lower() != "production":
            seed_database(get_db())

    @app.before_request
    def enforce_guest_session_and_readonly():
        if (
            request.path in {"/healthz", "/csp-report", "/login", "/guest-login", "/favicon.ico"}
            or request.path.startswith("/static/")
            or request.path.startswith("/socket.io/")
        ):
            return
        from flask import redirect, session, url_for
        from flask_login import current_user, logout_user
        import time as _t
        if os.getenv("APP_ENV", "").lower() == "production" and (
            request.path.startswith("/camera-test") or request.path.startswith("/camera-browser")
        ):
            return jsonify({"error": "Camera test disabled in production"}), 403
        if current_user.is_authenticated and getattr(current_user, "role", None) == "guest":
            exp = session.get("guest_expires_at")
            if exp and _t.time() > float(exp):
                logout_user()
                session.clear()
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Demo session ended"}), 401
                return redirect(url_for("auth.login", msg="Demo session ended"))
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.path != "/logout":
                return jsonify({"error": "Read-only guest demo"}), 403
            guest_allowed_pages = {
                "/", "/control", "/twin", "/rooms", "/rooms-3d", "/welcome", "/about",
                "/analytics", "/ai-insights", "/esg", "/alerts", "/privacy", "/timetable",
                "/whatif", "/system-health", "/docs/integration", "/logout",
            }
            guest_allowed_apis = {
                "/api/health", "/api/rooms", "/api/state", "/api/summary",
                "/api/control/rooms", "/api/camera/status", "/api/camera/snapshot.jpg",
                "/api/alerts", "/api/insights/forecast", "/api/whatif",
                "/api/timetable/entries", "/api/pilot/summary",
                "/api/relay-gateway/status", "/api/privacy/status", "/api/settings",
            }
            if request.path.startswith("/api/"):
                if request.path not in guest_allowed_apis and not request.path.startswith("/api/rooms/"):
                    return jsonify({"error": "Forbidden for guest"}), 403
            elif request.path not in guest_allowed_pages:
                return jsonify({"error": "Forbidden for guest"}), 403

    @app.before_request
    def _lazy_start_workers():
        if request.path == "/healthz":
            return
        ensure_background_workers_started(app)

    return app


_worker_start_lock = __import__("threading").Lock()
_workers_started = False


def ensure_background_workers_started(flask_app):
    """Start background seed (if production) and camera worker once, lazily."""
    global _workers_started
    with _worker_start_lock:
        if _workers_started:
            return
        _workers_started = True

    def _boot():
        try:
            if os.getenv("APP_ENV", "").lower() == "production":
                with flask_app.app_context():
                    seed_database(get_db())
        except Exception as exc:
            logging.getLogger(__name__).warning("Background seed warning: %s", exc)
        try:
            from detection.camera_worker import start_camera_worker
            start_camera_worker(flask_app, interval=2.0)
        except Exception as exc:
            logging.getLogger(__name__).warning("Camera worker could not start: %s", exc)

    if os.getenv("CAMERA_MODE", "").lower() == "simulated" or os.getenv("ENABLE_WEBCAM", "true").lower() in {"false", "0", "no", "off"}:
        # In simulated/hosted mode, run seed in background if production, no camera thread needed
        if os.getenv("APP_ENV", "").lower() == "production":
            __import__("threading").Thread(target=_boot, daemon=True, name="bg-boot").start()
        return

    _boot()


app = create_app()

if __name__ == "__main__":
    ensure_background_workers_started(app)
    app.run(host="127.0.0.1", port=5000, debug=app.config.get("DEBUG", False), use_reloader=False, threaded=True)
