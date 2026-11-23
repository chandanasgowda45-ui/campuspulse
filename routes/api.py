import csv
import importlib
import importlib.util
import io
import threading
import time
from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request, Response

from ai_engine.anomaly_detection import detect_anomalies, anomaly_status
from ai_engine.demand_forecast import train_and_forecast
from ai_engine.decision_engine import decide
from database.db import get_db, write_audit_log
from database.settings import load_settings
from simulator.energy_simulator import reading_from_snapshot
from simulator.room_simulator import generate_room_snapshot
from config import BASE_DIR, Config
from simulator.timetable import timetable_status
from automation.telegram_service import telegram_status
from flask_login import login_required, current_user
from auth import require_role, audit_username
from realtime import emit_update
from sqlalchemy.exc import SQLAlchemyError
from ai import assistant as assistant_module
ALERT_TEXT = "Potential energy waste (verify)"

api_bp = Blueprint("api", __name__, url_prefix="/api")
_simulation = {"running": False, "thread": None, "speed": 1.0}
_lock = threading.Lock()
_room_controls = {}
_room11_vision = {
    "count": 0,
    "confidence": 0.0,
    "camera_ok": False,
    "ts": 0.0,
}


@api_bp.before_request
def require_api_authentication():
    if request.path == "/api/health":
        return None
    if not current_user.is_authenticated:
        return jsonify({"error": "Authentication required"}), 401


def _connection():
    return get_db()


def _tick():
    with current_app.app_context():
        db = _connection()
        try:
            runtime_settings = load_settings(db)
            rooms = db.execute("SELECT * FROM rooms ORDER BY room_code").fetchall()
            timestamp = datetime.now().isoformat(timespec="seconds")
            for room in rooms:
                snapshot = generate_room_snapshot(dict(room), datetime.now())
                if room["room_code"] == "R11":
                    heartbeat = _room11_vision
                    heartbeat_age = time.time() - heartbeat["ts"] if heartbeat["ts"] else float("inf")
                    camera_ok = bool(heartbeat["camera_ok"]) and heartbeat_age <= Config.VISION_STALE_SEC
                    snapshot["occupied"] = camera_ok and heartbeat["count"] > 0
                    snapshot["occupant_count"] = heartbeat["count"] if camera_ok else 0
                    snapshot["confidence"] = heartbeat["confidence"] if camera_ok else 0.0
                    snapshot["camera_ok"] = camera_ok
                control = _room_controls.get(room["room_code"], {})
                if "pir" in control:
                    snapshot["occupied"] = bool(control["pir"])
                    snapshot["occupant_count"] = 1 if snapshot["occupied"] else 0
                if "scheduled_now" in control:
                    snapshot["scheduled"] = bool(control["scheduled_now"])
                if control.get("fault"):
                    snapshot["confidence"] = 0.0
                snapshot["timestamp"] = timestamp
                reading = reading_from_snapshot(room["id"], snapshot)
                appliance = reading["appliance_kwh"]
                wasted = {name: appliance[name] if not reading["occupied"] else 0.0
                          for name in ("lights", "fans", "projector")}
                db.execute("""INSERT INTO occupancy_readings
                    (room_id, occupied, occupant_count, confidence, timestamp)
                    VALUES (?, ?, ?, ?, ?)""",
                    (room["id"], reading["occupied"], reading["occupant_count"],
                     1.0, timestamp))
                db.execute("""INSERT INTO energy_readings
                    (room_id, power_kw, estimated_kwh, scheduled, timestamp,
                     lights_kwh, fans_kwh, projector_kwh,
                     lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh,
                     lights_saved_kwh, fans_saved_kwh, projector_saved_kwh)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (room["id"], reading["power_kw"], reading["estimated_kwh"],
                     reading["scheduled"], timestamp,
                     appliance["lights"], appliance["fans"], appliance["projector"],
                     wasted["lights"], wasted["fans"], wasted["projector"],
                     0, 0, 0))
                db.execute("""INSERT INTO solar_generation_estimates
                    (room_id, generation_kw, timestamp) VALUES (?, ?, ?)""",
                    (room["id"], reading["solar_kw"], timestamp))
                db.execute("""UPDATE rooms SET occupied=?, operating_status=?,
                    estimated_power_kw=?, estimated_solar_kw=?, updated_at=CURRENT_TIMESTAMP
                    WHERE id=?""",
                    (reading["occupied"], snapshot["operating_status"],
                     reading["power_kw"], reading["solar_kw"], room["id"]))
                previous = db.execute("""SELECT state FROM decision_events
                    WHERE room_id=? ORDER BY id DESC LIMIT 1""", (room["id"],)).fetchone()
                last_occupied = db.execute("""
                    SELECT timestamp FROM occupancy_readings
                    WHERE room_id=:room_id AND occupied=true ORDER BY id DESC LIMIT 1
                """, {"room_id": room["id"]}).fetchone()
                if last_occupied:
                    first_empty = db.execute("""
                        SELECT MIN(timestamp) AS timestamp FROM occupancy_readings
                        WHERE room_id=:room_id AND occupied=false
                          AND timestamp > :last_timestamp
                    """, {
                        "room_id": room["id"],
                        "last_timestamp": last_occupied["timestamp"],
                    }).fetchone()
                else:
                    first_empty = db.execute("""
                        SELECT MIN(timestamp) AS timestamp FROM occupancy_readings
                        WHERE room_id=:room_id AND occupied=false
                    """, {"room_id": room["id"]}).fetchone()
                vacancy_seconds = 0
                if not reading["occupied"] and first_empty and first_empty["timestamp"]:
                    try:
                        vacancy_seconds = max(
                            0,
                            (datetime.fromisoformat(timestamp)
                             - datetime.fromisoformat(first_empty["timestamp"])).total_seconds(),
                        )
                    except ValueError:
                        vacancy_seconds = 0
                override = db.execute("""
                    SELECT mode FROM overrides
                    WHERE room_id=:room_id AND active=true ORDER BY id DESC LIMIT 1
                """, {"room_id": room["id"]}).fetchone()
                state = decide(
                    snapshot,
                    previous["state"] if previous else None,
                    vacancy_seconds=vacancy_seconds,
                    override=override["mode"] if override else None,
                    vacancy_threshold=runtime_settings["vacancy_timeout_minutes"] * 60,
                    warning_duration=runtime_settings["warning_minutes_before_cutoff"] * 60,
                    occupancy_threshold=runtime_settings["occupancy_threshold"],
                )
                if not previous or previous["state"] != state["state"]:
                    db.execute("""INSERT INTO decision_events
                        (room_id, previous_state, state, relay_state, reason, confidence)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (room["id"], previous["state"] if previous else None,
                         state["state"], state["relay"], state["reason"], 1.0))
                    db.execute("""INSERT INTO events
                        (room_id, event_type, message) VALUES (?, ?, ?)""",
                               (room["id"], state["state"], state["reason"]))
                db.execute("UPDATE rooms SET operating_status=? WHERE id=?",
                           (state["relay"], room["id"]))
                if state["state"] == "WARNING":
                    db.execute("""INSERT INTO alerts
                        (room_id, severity, category, message)
                        SELECT ?, 'WARNING', 'VACANCY', ?
                        WHERE NOT EXISTS (SELECT 1 FROM alerts WHERE room_id=?
                          AND category='VACANCY' AND status='OPEN')                          """,
                        (room["id"], ALERT_TEXT,
                         room["id"]))
                if state["relay"] == "OFF":
                    db.execute("""UPDATE energy_readings SET
                        lights_saved_kwh=lights_wasted_kwh,
                        fans_saved_kwh=fans_wasted_kwh,
                        projector_saved_kwh=projector_wasted_kwh,
                        lights_wasted_kwh=0, fans_wasted_kwh=0, projector_wasted_kwh=0
                        WHERE room_id=? AND timestamp=?""", (room["id"], timestamp))
            db.commit()
            emit_update("room_status", {"source": "simulator"})
        finally:
            db.close()


def _worker(app):
    while True:
        with _lock:
            running = _simulation["running"]
            speed = _simulation["speed"]
        if not running:
            return
        with app.app_context():
            _tick()
        time.sleep(max(1.0, 30.0 / max(speed, 0.1)))


@api_bp.route("/health")
def health():
    services = {}
    try:
        get_db().execute("SELECT 1").fetchone()
        services["database"] = {"status": "ok", "message": "Database query succeeded"}
    except SQLAlchemyError:
        services["database"] = {"status": "down", "message": "Database query failed"}

    with _lock:
        simulation_running = bool(_simulation["running"])
    services["simulator"] = {
        "status": "ok" if simulation_running else "disabled",
        "message": "Simulator is running" if simulation_running else "Simulator is paused",
    }

    try:
        if not current_app.config.get("ENABLE_WEBCAM", True):
            raise ImportError("Webcam disabled by configuration")
        importlib.import_module("vision.webcam")
        importlib.import_module("vision.person_detector")
        yolo_available = importlib.util.find_spec("ultralytics") is not None
        model_available = (BASE_DIR / "yolov8n.pt").exists()
        vision_ready = yolo_available and model_available
        services["webcam_yolo"] = {
            "status": "ok" if vision_ready else "disabled",
            "message": (
                "Webcam and YOLO modules available"
                if vision_ready else
                "Webcam module available; YOLO validation is pending"
            ),
        }
    except (ImportError, ModuleNotFoundError, ValueError):
        services["webcam_yolo"] = {
            "status": "disabled",
            "message": "Webcam/YOLO module is unavailable",
        }

    telegram = telegram_status(
        current_app.config.get("TELEGRAM_BOT_TOKEN", ""),
        current_app.config.get("TELEGRAM_CHAT_ID", ""),
    )
    services["telegram"] = {
        "status": "ok" if telegram["configured"] else "disabled",
        "message": "Telegram is configured" if telegram["configured"]
        else "Telegram credentials are not configured",
    }
    ai_key = current_app.config.get("AI_API_KEY", "")
    services["assistant"] = {
        "status": "ok" if ai_key else "disabled",
        "message": "AI assistant configured" if ai_key else "AI_API_KEY is not configured",
    }

    from services.email_service import get_email_status
    email_stat = get_email_status()

    db_url = str(current_app.config.get("DATABASE_URL", ""))
    is_sqlite = db_url.startswith("sqlite")
    deploy_stat = {
        "status": "ok" if not is_sqlite else "degraded",
        "mode": "SQLite" if is_sqlite else "PostgreSQL",
        "message": "Single-worker SQLite mode" if is_sqlite else "PostgreSQL multi-worker ready",
        "advice": "SQLite is suited for development and demo mode. For production scale, configure PostgreSQL." if is_sqlite else "Production PostgreSQL database connected."
    }

    if services["database"]["status"] == "down":
        overall_status = "down"
        overall_message = "Database is unavailable"
    elif services["simulator"]["status"] != "ok":
        overall_status = "degraded"
        overall_message = "Simulator is paused"
    else:
        overall_status = "ok"
        overall_message = "Core services are available"

    return jsonify({
        "status": overall_status,
        "message": overall_message,
        "services": services,
        "email": email_stat,
        "deployment": deploy_stat,
        "phase": "integrated",
        "hardware": "none",
        "simulation_running": simulation_running,
    })


@api_bp.get("/state")
def state():
    db = get_db()
    room_rows = db.execute("""
        SELECT r.*, d.state, d.relay_state, d.reason
        FROM rooms r LEFT JOIN decision_events d ON d.id=(
            SELECT id FROM decision_events WHERE room_id=r.id ORDER BY id DESC LIMIT 1)
        ORDER BY r.room_code
    """).fetchall()
    events = db.execute("""
        SELECT timestamp, room_id AS room, event_type AS type, message
        FROM events ORDER BY id DESC LIMIT 30
    """).fetchall()
    room_data = []
    now = datetime.now()
    for row in room_rows:
        item = dict(row)
        scheduled, next_soon = timetable_status(now, item["room_code"]) if Config.MODE == "REAL" else (False, False)
        item["scheduled_now"] = scheduled
        item["next_class_within_10"] = next_soon
        room_data.append(item)
    return jsonify({"rooms": room_data,
                    "summary": summary().get_json(),
                    "events": [dict(row) for row in events],
                    "mode": Config.MODE,
                    "timings": Config.timing_for_mode()})


@api_bp.route("/rooms")
def rooms():
    db = get_db()
    records = db.execute("""
        SELECT r.*, d.state, d.relay_state, d.reason, d.created_at AS state_at,
          o.occupant_count, o.confidence, e.scheduled, e.timestamp AS reading_at
        FROM rooms r LEFT JOIN decision_events d ON d.id = (
            SELECT id FROM decision_events WHERE room_id=r.id ORDER BY id DESC LIMIT 1)
        LEFT JOIN occupancy_readings o ON o.id = (
            SELECT id FROM occupancy_readings WHERE room_id=r.id ORDER BY id DESC LIMIT 1)
        LEFT JOIN energy_readings e ON e.id = (
            SELECT id FROM energy_readings WHERE room_id=r.id ORDER BY id DESC LIMIT 1)
        ORDER BY r.room_code
    """).fetchall()
    now = datetime.now()
    result = []
    for row in records:
        item = dict(row)
        scheduled, next_soon = timetable_status(now, item["room_code"]) if Config.MODE == "REAL" else (bool(item["scheduled"]), False)
        item["scheduled_now"] = scheduled
        item["next_class_within_10"] = next_soon
        result.append(item)
    return jsonify(result)


@api_bp.route("/summary")
def summary():
    period = request.args.get("period")
    if period:
        if period not in {"daily", "weekly", "monthly"}:
            return jsonify({"error": "period must be daily, weekly, or monthly"}), 400
        days = {"daily": 1, "weekly": 7, "monthly": 30}[period]
        db = get_db()
        settings = load_settings(db)
        rows = db.execute("""
            SELECT r.room_code,
                   COALESCE(SUM(e.estimated_kwh), 0) AS total_kwh,
                   COALESCE(SUM(e.lights_saved_kwh + e.fans_saved_kwh + e.projector_saved_kwh), 0)
                       AS estimated_savings
            FROM rooms r
            LEFT JOIN energy_readings e ON e.room_id=r.id
              AND e.timestamp >= :cutoff
            GROUP BY r.id, r.room_code
            ORDER BY r.room_code
        """, {"cutoff": datetime.now() - timedelta(days=days)}).fetchall()
        result = []
        for row in rows:
            savings = float(row["estimated_savings"])
            result.append({
                "room": row["room_code"],
                "room_code": row["room_code"],
                "total_kwh": round(float(row["total_kwh"]), 3),
                "estimated_savings": round(savings, 3),
                "cost_saved": round(savings * settings["tariff_per_kwh"], 2),
                "co2_avoided": round(savings * settings["co2_kg_per_kwh"], 2),
            })
        return jsonify({"period": period, "rooms": result,
                        "tariff_per_kwh": settings["tariff_per_kwh"],
                        "co2_kg_per_kwh": settings["co2_kg_per_kwh"]})
    db = get_db()
    rooms = db.execute("""SELECT r.*, d.state
        FROM rooms r LEFT JOIN decision_events d ON d.id=(
          SELECT id FROM decision_events WHERE room_id=r.id ORDER BY id DESC LIMIT 1)""").fetchall()
    energy = db.execute("SELECT COALESCE(SUM(estimated_kwh), 0) FROM energy_readings").fetchone()[0]
    saved = db.execute("""SELECT COALESCE(SUM(CASE WHEN e.power_kw - 0.12 > 0
                          THEN (e.power_kw - 0.12) / 60.0 ELSE 0 END), 0)
                          FROM energy_readings e
                          WHERE (SELECT d.relay_state FROM decision_events d
                                 WHERE d.room_id=e.room_id
                                   AND d.created_at <= e.timestamp
                                 ORDER BY d.id DESC LIMIT 1) = 'OFF'""").fetchone()[0]
    breakdown = {}
    for appliance in ("lights", "fans", "projector"):
        wasted = db.execute(f"SELECT COALESCE(SUM({appliance}_wasted_kwh),0) FROM energy_readings").fetchone()[0]
        appliance_saved = db.execute(f"SELECT COALESCE(SUM({appliance}_saved_kwh),0) FROM energy_readings").fetchone()[0]
        breakdown[appliance] = {"wasted_kwh": round(float(wasted), 3),
                                "saved_kwh": round(float(appliance_saved), 3),
                                "estimated": True}
    return jsonify({
        "total_rooms": len(rooms),
        "occupied_rooms": sum(row["occupied"] for row in rooms),
        "empty_scheduled_rooms": sum(not row["occupied"] and row["state"] != "CAMERA_UNAVAILABLE"
                                     and bool(row["room_code"] != "R11") for row in rooms),
        "empty_unscheduled_rooms": sum(not row["occupied"] and row["state"] != "CAMERA_UNAVAILABLE"
                                       and row["room_code"] == "R11" for row in rooms),
        "camera_unavailable_rooms": sum(row["state"] == "CAMERA_UNAVAILABLE" for row in rooms),
        "estimated_kwh": round(float(energy), 3),
        "estimated_saved_kwh": round(float(saved), 3),
        "solar_kw": round(sum(row["estimated_solar_kw"] for row in rooms), 3),
        "active_alerts": db.execute("SELECT COUNT(*) FROM alerts WHERE status='OPEN'").fetchone()[0],
        "ai": anomaly_status(),
        "estimated_appliance_breakdown": breakdown,
    })


@api_bp.post("/simulation/start")
@require_role("admin")
def start_simulation():
    with _lock:
        requested_speed = float(request.json.get("speed", 1)) if request.is_json else 1.0
        if requested_speed <= 0:
            return jsonify({"error": "speed must be greater than zero"}), 400
        _simulation["speed"] = requested_speed
        if not _simulation["running"]:
            _simulation["running"] = True
            app = current_app._get_current_object()
            _simulation["thread"] = threading.Thread(target=_worker, args=(app,), daemon=True)
            _simulation["thread"].start()
    db = get_db()
    write_audit_log(
        db, "simulator_started", old_value="stopped", new_value="running",
        source="api", details=f"speed={_simulation['speed']}",
        username=audit_username(),
    )
    db.commit()
    emit_update("health_update", {"simulation_running": True})
    return jsonify({"status": "running", "speed": _simulation["speed"]})


@api_bp.post("/mode")
@require_role("admin")
def mode():
    payload = request.get_json(silent=True) or {}
    selected = str(payload.get("mode", "")).upper()
    if selected not in {"DEMO", "REAL"}:
        return jsonify({"error": "mode must be DEMO or REAL"}), 400
    Config.MODE = selected
    return jsonify({"mode": selected, "timings": Config.timing_for_mode(selected)})


@api_bp.post("/simulation/stop")
@require_role("admin")
def stop_simulation():
    with _lock:
        _simulation["running"] = False
    db = get_db()
    write_audit_log(
        db, "simulator_stopped", old_value="running", new_value="stopped",
        source="api", username=audit_username(),
    )
    db.commit()
    emit_update("health_update", {"simulation_running": False})
    return jsonify({"status": "paused"})


@api_bp.post("/health/send-test-email")
@login_required
@require_role("admin")
def send_test_email_route():
    payload = request.get_json(silent=True) or {}
    target_email = payload.get("email", "").strip()
    if not target_email:
        return jsonify({"error": "Target email address is required"}), 400

    from services.email_service import is_smtp_configured, send_email
    if not is_smtp_configured():
        return jsonify({"error": "SMTP credentials are not configured in .env."}), 400

    text_msg = "This is a test email sent from CampusPulse System Health to verify your SMTP configuration."
    html_msg = f"""
    <div style="background:#08111e;color:#edf5f7;padding:28px;font-family:sans-serif;border-radius:10px;">
      <h2 style="color:#36d7bd;">CampusPulse Email Test</h2>
      <p>This email confirms that your SMTP service is operational and correctly connected.</p>
      <div style="font-size:12px;color:#8fa0b5;margin-top:16px;">Triggered by admin: {current_user.username}</div>
    </div>
    """
    success, err = send_email(target_email, "CampusPulse SMTP Test Email", text_msg, html_msg)
    if not success:
        return jsonify({"error": f"Failed to send email: {err}"}), 500

    db = get_db()
    write_audit_log(db, "test_email_sent", source="web", details=f"to={target_email}", username=audit_username())
    db.commit()
    return jsonify({"status": "sent", "message": f"Test email dispatched to {target_email}"})


@api_bp.post("/simulation/demo-reset")
@login_required
@require_role("admin")
def demo_reset():
    with _lock:
        _simulation["running"] = False
    db = get_db()
    db.execute("DELETE FROM occupancy_readings")
    db.execute("DELETE FROM energy_readings")
    db.execute("DELETE FROM solar_generation_estimates")
    db.execute("DELETE FROM decision_events")

    # Restore settings to defaults
    from database.settings import SETTING_DEFAULTS
    for key, value in SETTING_DEFAULTS.items():
        db.execute(
            "UPDATE settings SET value=?, updated_at=CURRENT_TIMESTAMP WHERE key=?",
            (str(value), key)
        )

    # Clear active overrides
    db.execute("UPDATE overrides SET active=0, cleared_at=CURRENT_TIMESTAMP WHERE active=1")

    write_audit_log(
        db, "demo_reset", old_value="custom_state",
        new_value="restored_defaults", source="web", username=audit_username(),
    )
    db.commit()
    emit_update("room_status", {"source": "demo_reset"})
    return jsonify({"status": "demo_reset_complete", "message": "Demo data and settings restored to defaults."})


@api_bp.post("/simulation/reset")
@require_role("admin")
def reset_simulation():
    with _lock:
        _simulation["running"] = False
    db = get_db()
    db.execute("DELETE FROM occupancy_readings")
    db.execute("DELETE FROM energy_readings")
    db.execute("DELETE FROM solar_generation_estimates")
    db.execute("DELETE FROM decision_events")
    write_audit_log(
        db, "simulator_reset", old_value="generated readings",
        new_value="reset", source="api", username=audit_username(),
    )
    db.commit()
    emit_update("room_status", {"source": "reset"})
    return jsonify({"status": "reset"})


@api_bp.get("/ai")
def ai():
    db = get_db()
    forecast = train_and_forecast(db)
    anomalies = detect_anomalies(db)
    return jsonify({"forecast": forecast, "anomalies": anomalies,
                    "anomaly_model": anomaly_status()})


@api_bp.post("/assistant/chat")
def assistant_chat():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question", "")).strip()
    if not question:
        return jsonify({"error": "question is required"}), 400
    if len(question) > 2000:
        return jsonify({"error": "question must be 2000 characters or fewer"}), 400
    username = current_user.username
    user_id = getattr(current_user, "id", username)
    if not assistant_module.rate_limiter.allow(username):
        return jsonify({
            "status": "rate_limited",
            "message": "Rate limit exceeded: 20 requests per minute",
            "fallback": True,
            "answer": "Please wait a moment before asking another question (rate limit exceeded).",
        }), 429

    db = get_db()
    write_audit_log(
        db,
        "assistant_request",
        source="api",
        details=f"question_length={len(question)}",
        username=username,
    )
    db.commit()

    # Get server-side conversation history for this user (up to 10 turns)
    history = assistant_module.get_conversation_history(user_id)

    client = assistant_module.assistant_client
    is_conf = getattr(client, "is_configured", lambda: bool(getattr(client, "api_key", False)))()
    if hasattr(client, "chat"):
        answer, tools_used, is_fallback, provider_error = client.chat(
            db=db,
            user_id=user_id,
            question=question,
            conversation_history=history,
        )
    else:
        # Legacy/Mock client support
        context = assistant_module.build_assistant_context(db)
        ans, err = client.generate(question, context)
        if ans:
            answer, tools_used, is_fallback, provider_error = ans, ["campus context"], False, None
        else:
            answer, tools_used = assistant_module.basic_mode_response(db, question)
            is_fallback, provider_error = True, err

    # Save to history if an answer was generated
    if answer:
        assistant_module.append_conversation(user_id, "user", question)
        assistant_module.append_conversation(user_id, "assistant", answer)

    status_str = "fallback" if is_fallback else "ok"
    model_name = getattr(client, "model", "Advisory Model") if is_conf else "Basic Mode (Local)"
    return jsonify({
        "status": status_str,
        "answer": answer or "No response could be generated.",
        "tools_used": tools_used,
        "provider": getattr(client, "provider", "openai"),
        "model": model_name,
        "fallback": is_fallback,
        "advisory_only": True,
        "message": provider_error if is_fallback else None,
    }), 200


@api_bp.post("/assistant/clear")
def assistant_clear():
    user_id = getattr(current_user, "id", current_user.username)
    assistant_module.clear_conversation(user_id)
    return jsonify({"status": "ok", "message": "Conversation history cleared."})


@api_bp.get("/assistant/insights")
def assistant_insights():
    def build():
        db = get_db()
        client = assistant_module.assistant_client
        # If client has is_configured, check it; else if it has generate/chat and is not AssistantClient, consider configured
        if hasattr(client, "is_configured"):
            is_conf = client.is_configured()
        else:
            is_conf = bool(getattr(client, "api_key", True))

        # Derive insights from tool calls rather than full text dump
        summary_data = assistant_module.get_campus_summary(db)
        anomalies_data = assistant_module.get_anomalies(db)
        alerts_data = assistant_module.get_alerts(db, status="OPEN", limit=5)
        
        prompt = (
            f"Provide a 2-sentence executive advisory summary for the campus operator. "
            f"Data: {summary_data['occupied_rooms']}/{summary_data['total_rooms']} rooms occupied, "
            f"{summary_data['total_saved_kwh']:.2f} kWh estimated saved today, "
            f"{alerts_data['count']} active alerts, "
            f"anomaly status: {anomalies_data.get('model_status')}."
        )
        
        if is_conf:
            if hasattr(client, "chat"):
                ans, tools, is_fb, err = client.chat(db, "system_insights", prompt)
            else:
                context = assistant_module.build_assistant_context(db)
                ans, err = client.generate(prompt, context)
                is_fb = ans is None

            if ans and not is_fb:
                return {
                    "status": "ok",
                    "summary": ans,
                    "provider": getattr(client, "provider", "Advisory"),
                    "advisory_only": True,
                    "fallback": False,
                    "cached": True,
                }
            if ans and not is_fb:
                return {
                    "status": "ok",
                    "summary": ans,
                    "provider": client.provider,
                    "advisory_only": True,
                    "fallback": False,
                    "cached": True,
                }
        
        # Rule-based fallback insight summary
        fallback_text = (
            f"Campus advisory summary (Basic Mode): {summary_data['occupied_rooms']} of "
            f"{summary_data['total_rooms']} rooms occupied. Estimated {summary_data['total_saved_kwh']:.2f} kWh "
            f"saved today. {alerts_data['count']} active alert(s) requiring attention."
        )
        return {
            "status": "fallback",
            "summary": fallback_text,
            "message": "AI assistant operating in basic mode or provider unavailable",
            "fallback": True,
            "advisory_only": True,
            "cached": True,
        }

    value = assistant_module.get_cached_insights(build)
    return jsonify(value)


@api_bp.post("/rooms/<room_code>/relay")
@require_role("admin")
def relay(room_code):
    payload = request.get_json(silent=True) or {}
    state = str(payload.get("state", "")).upper()
    if state not in {"ON", "OFF"}:
        return jsonify({"error": "state must be ON or OFF"}), 400
    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if room is None:
        return jsonify({"error": "room not found"}), 404
    reason = payload.get("reason", "Faculty manual override")
    previous = db.execute("""
        SELECT mode FROM overrides WHERE room_id=:room_id AND active=true
        ORDER BY id DESC LIMIT 1
    """, {"room_id": room["id"]}).fetchone()
    db.execute("INSERT INTO virtual_relay_events (room_id, state, reason) VALUES (?, ?, ?)",
               (room["id"], state, reason))
    db.execute("INSERT INTO overrides (room_id, mode, reason) VALUES (?, ?, ?)",
               (room["id"], "KEEP_ON" if state == "ON" else "FORCE_OFF", reason))
    write_audit_log(
        db, "relay_override", room_id=room["id"],
        old_value=previous["mode"] if previous else "AUTOMATIC",
        new_value=state, source="api", details=reason,
        username=audit_username(),
    )
    db.commit()
    emit_update("room_status", {"source": "relay"})
    return jsonify({"room": room_code, "relay": state, "mode": "MANUAL_OVERRIDE"})


@api_bp.post("/rooms/<room_code>/automatic")
@require_role("admin")
def automatic(room_code):
    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if room is None:
        return jsonify({"error": "room not found"}), 404
    previous = db.execute("""
        SELECT mode FROM overrides WHERE room_id=:room_id AND active=true
        ORDER BY id DESC LIMIT 1
    """, {"room_id": room["id"]}).fetchone()
    db.execute("""UPDATE overrides SET active=false, cleared_at=CURRENT_TIMESTAMP
                  WHERE room_id=:room_id AND active=true""", {"room_id": room["id"]})
    write_audit_log(
        db, "relay_restored_auto", room_id=room["id"],
        old_value=previous["mode"] if previous else "AUTOMATIC",
        new_value="AUTOMATIC", source="api", username=audit_username(),
    )
    db.commit()
    emit_update("room_status", {"source": "relay_auto"})
    return jsonify({"room": room_code, "mode": "AUTOMATIC"})


@api_bp.post("/vision")
@require_role("admin")
def vision():
    payload = request.get_json(silent=True) or {}
    try:
        room_code = str(payload["room"])
        count = int(payload["count"])
        confidence = float(payload.get("confidence", 0))
        camera_ok = bool(payload["camera_ok"])
        timestamp = float(payload.get("ts", time.time()))
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "room, count, camera_ok, and valid numeric fields are required"}), 400
    if count < 0 or not 0 <= confidence <= 1:
        return jsonify({"error": "count must be non-negative and confidence must be between 0 and 1"}), 400
    room = get_db().execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if room is None or room_code != "R11":
        return jsonify({"error": "vision updates are supported only for R11"}), 400
    db = get_db()
    global _room11_vision
    _room11_vision = {
        "count": count,
        "confidence": confidence,
        "camera_ok": camera_ok,
        "ts": timestamp,
    }
    db.execute("""INSERT INTO occupancy_readings
                 (room_id, occupied, occupant_count, confidence, timestamp)
                 VALUES (?, ?, ?, ?, ?)""",
               (room["id"], int(count > 0), count, confidence,
                datetime.fromtimestamp(timestamp)))
    occupied = int(camera_ok and count > 0)
    operating_status = "CAMERA_UNAVAILABLE" if not camera_ok else ("ON" if occupied else "STANDBY")
    db.execute("""UPDATE rooms SET occupied=?, operating_status=?, updated_at=CURRENT_TIMESTAMP
                  WHERE id=?""",
               (occupied, operating_status, room["id"]))
    db.commit()
    emit_update("room_status", {"source": "vision"})
    return jsonify({"status": "updated", "camera_ok": camera_ok, "timestamp": timestamp})


@api_bp.post("/sim")
@require_role("admin")
def simulation_controls():
    payload = request.get_json(silent=True) or {}
    room_value = payload.get("room")
    room_code = f"R{int(room_value):02d}" if isinstance(room_value, int) else str(room_value)
    if room_code not in {f"R{i:02d}" for i in range(1, 12)}:
        return jsonify({"error": "room must identify R01 through R11"}), 400
    controls = _room_controls.setdefault(room_code, {})
    if "pir" in payload:
        controls["pir"] = bool(payload["pir"])
    if "scheduled_now" in payload:
        controls["scheduled_now"] = bool(payload["scheduled_now"])
    if "fault" in payload:
        controls["fault"] = bool(payload["fault"])
    return jsonify({"room": room_code, "controls": controls})


@api_bp.get("/history")
def history():
    room = request.args.get("room")
    range_value = request.args.get("range")
    bucket = request.args.get("bucket")
    if room not in {f"R{i:02d}" for i in range(1, 12)}:
        return jsonify({"error": "room must be R01 through R11"}), 400
    if range_value not in {"1d", "7d", "30d"}:
        return jsonify({"error": "range must be 1d, 7d, or 30d"}), 400
    if bucket not in {"hour", "day"}:
        return jsonify({"error": "bucket must be hour or day"}), 400

    days = {"1d": 1, "7d": 7, "30d": 30}[range_value]
    db = get_db()
    room_row = db.execute("SELECT id FROM rooms WHERE room_code=?", (room,)).fetchone()
    if room_row is None:
        return jsonify({"error": "room not found"}), 404
    cutoff = datetime.now() - timedelta(days=days)
    energy_rows = db.execute("""
        SELECT timestamp, estimated_kwh
        FROM energy_readings
        WHERE room_id=? AND timestamp>=?
        ORDER BY timestamp
    """, (room_row["id"], cutoff)).fetchall()
    occupancy_rows = db.execute("""
        SELECT timestamp, occupied
        FROM occupancy_readings
        WHERE room_id=? AND timestamp>=?
        ORDER BY timestamp
    """, (room_row["id"], cutoff)).fetchall()
    buckets = {}

    def key_for(value):
        parsed = value if hasattr(value, "year") else datetime.fromisoformat(str(value).replace("Z", "+00"))
        if bucket == "hour":
            return parsed.replace(minute=0, second=0, microsecond=0)
        return parsed.replace(hour=0, minute=0, second=0, microsecond=0)

    for row in energy_rows:
        key = key_for(row["timestamp"])
        bucket_data = buckets.setdefault(key, {"energy": 0.0, "occupancy": []})
        bucket_data["energy"] += float(row["estimated_kwh"])
    for row in occupancy_rows:
        key = key_for(row["timestamp"])
        bucket_data = buckets.setdefault(key, {"energy": 0.0, "occupancy": []})
        bucket_data["occupancy"].append(bool(row["occupied"]))
    items = []
    for key in sorted(buckets):
        values = buckets[key]["occupancy"]
        occupancy = sum(values) / len(values) if values else 0.0
        items.append({
            "timestamp": key.isoformat(timespec="seconds"),
            "energy_kwh": round(buckets[key]["energy"], 4),
            "occupancy": round(occupancy, 3),
        })
    return jsonify({
        "room": room,
        "range": range_value,
        "bucket": bucket,
        "items": items,
    })


@api_bp.get("/export.csv")
def export_csv():
    db = get_db()
    rows = db.execute("""SELECT e.timestamp, r.room_code, e.power_kw, e.estimated_kwh,
        e.scheduled, o.occupied, s.generation_kw,
        e.lights_kwh, e.fans_kwh, e.projector_kwh,
        e.lights_wasted_kwh, e.fans_wasted_kwh, e.projector_wasted_kwh,
        e.lights_saved_kwh, e.fans_saved_kwh, e.projector_saved_kwh
        FROM energy_readings e JOIN rooms r ON r.id=e.room_id
        LEFT JOIN occupancy_readings o ON o.room_id=e.room_id AND o.timestamp=e.timestamp
        LEFT JOIN solar_generation_estimates s ON s.room_id=e.room_id AND s.timestamp=e.timestamp
        ORDER BY e.timestamp, r.room_code""").fetchall()
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["timestamp", "room_code", "power_kw", "estimated_kwh",
                     "scheduled", "occupied", "solar_kw",
                     "lights_kwh", "fans_kwh", "projector_kwh",
                     "lights_wasted_kwh", "fans_wasted_kwh", "projector_wasted_kwh",
                     "lights_saved_kwh", "fans_saved_kwh", "projector_saved_kwh"])
    writer.writerows([tuple(row) for row in rows])
    return Response(stream.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=campuspulse.csv"})


@api_bp.get("/audit")
def audit():
    db = get_db()
    clauses = []
    params = []
    room = request.args.get("room")
    action = request.args.get("action")
    since = request.args.get("since")
    try:
        limit = int(request.args.get("limit", 100))
    except ValueError:
        return jsonify({"error": "limit must be an integer"}), 400
    if not 1 <= limit <= 500:
        return jsonify({"error": "limit must be between 1 and 500"}), 400
    if room:
        clauses.append("a.room_id=?" if room.isdigit() else "r.room_code=?")
        params.append(room)
    if action:
        clauses.append("a.action=?")
        params.append(action)
    if since:
        clauses.append("a.timestamp >= ?")
        params.append(since)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.execute(f"""
        SELECT a.id, a.timestamp, a.action, a.room_id, r.room_code,
               a.old_value, a.new_value, a.source, a.details, a.username
        FROM audit_log a LEFT JOIN rooms r ON r.id=a.room_id
        {where}
        ORDER BY a.id DESC LIMIT ?
    """, (*params, limit)).fetchall()
    return jsonify([dict(row) for row in rows])


@api_bp.get("/alerts")
def alerts():
    db = get_db()
    return jsonify([dict(row) for row in db.execute("""
        SELECT a.*, r.room_code FROM alerts a LEFT JOIN rooms r ON r.id=a.room_id
        ORDER BY a.timestamp DESC LIMIT 100
    """)])


@api_bp.post("/alerts/<int:alert_id>/respond")
@require_role("admin", "faculty")
def respond_alert(alert_id):
    payload = request.get_json(silent=True) or {}
    response = str(payload.get("response", "ACKNOWLEDGED")).upper()
    if response not in {"ACKNOWLEDGED", "RESOLVED", "KEEP_ON"}:
        return jsonify({"error": "Unsupported response"}), 400
    db = get_db()
    alert = db.execute("SELECT id, room_id, status FROM alerts WHERE id=?",
                       (alert_id,)).fetchone()
    if alert is None:
        return jsonify({"error": "alert not found"}), 404
    db.execute("INSERT INTO alert_responses (alert_id, response) VALUES (?, ?)",
               (alert_id, response))
    db.execute("UPDATE alerts SET status=? WHERE id=?",
               ("RESOLVED" if response == "RESOLVED" else "ACKNOWLEDGED", alert_id))
    new_status = "RESOLVED" if response == "RESOLVED" else "ACKNOWLEDGED"
    write_audit_log(
        db,
        "alert_resolved" if new_status == "RESOLVED" else "alert_acknowledged",
        room_id=alert["room_id"], old_value=alert["status"],
        new_value=new_status, source="api", details=f"alert_id={alert_id}",
        username=audit_username(),
    )
    db.commit()
    return jsonify({"alert_id": alert_id, "status": response})
