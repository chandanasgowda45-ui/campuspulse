from flask import Blueprint, render_template, request, jsonify
from database.db import get_db, write_audit_log
from auth import require_role, audit_username
from flask_login import current_user, login_required
from database.settings import SETTING_DEFAULTS, SETTING_RANGES, load_settings
from realtime import emit_update

settings_bp = Blueprint("settings", __name__)


@settings_bp.before_request
def require_settings_authentication():
    if not current_user.is_authenticated:
        return jsonify({"error": "Authentication required"}), 401
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and getattr(current_user, "role", "") == "guest":
        return jsonify({"error": "Guest accounts have read-only access in demo mode"}), 403



@settings_bp.route("/settings")
@login_required
def settings():
    db = get_db()
    values = db.execute("SELECT * FROM settings ORDER BY key").fetchall()
    return render_template("settings.html", settings=values)


@settings_bp.route("/alerts")
@login_required
def alerts():
    db = get_db()
    records = db.execute("SELECT * FROM alerts ORDER BY timestamp DESC").fetchall()
    return render_template("alerts.html", alerts=records)


@settings_bp.route("/api/settings", methods=["POST"])
@require_role("admin")
def update_settings():
    return _save_settings()


@settings_bp.route("/api/settings", methods=["GET"])
def get_settings():
    return jsonify(load_settings(get_db()))


@settings_bp.route("/api/settings", methods=["PUT"])
@require_role("admin")
def put_settings():
    return _save_settings()


def _save_settings():
    values = request.get_json(silent=True)
    if not isinstance(values, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400
    invalid = sorted(set(values) - set(SETTING_DEFAULTS))
    if invalid:
        return jsonify({"error": f"Unknown setting key(s): {', '.join(invalid)}"}), 400

    parsed = {}
    for key, value in values.items():
        try:
            if isinstance(value, bool):
                raise ValueError
            numeric = float(value)
        except (TypeError, ValueError):
            return jsonify({"error": f"{key} must be a number"}), 400
        minimum, maximum = SETTING_RANGES[key]
        if not minimum <= numeric <= maximum:
            return jsonify({
                "error": f"{key} must be between {minimum} and {maximum}"
            }), 400
        parsed[key] = numeric

    db = get_db()
    current = load_settings(db)
    changed = []
    for key, numeric in parsed.items():
        old_value = current[key]
        if old_value == numeric:
            continue
        db.execute("""INSERT INTO settings (key, value) VALUES (?, ?)
                     ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                     updated_at=CURRENT_TIMESTAMP""", (key, str(numeric)))
        write_audit_log(
            db, "settings_change", old_value=str(old_value),
            new_value=str(numeric), source="api", details=key,
            username=audit_username(),
        )
        changed.append(key)
    db.commit()
    emit_update("health_update", {"settings_changed": True})
    return jsonify({"status": "updated", "changed": changed,
                    **load_settings(db)})
