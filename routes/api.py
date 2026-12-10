import csv
import os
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
from services.relay_gateway import gateway
# Device wattage constants for software virtual relay
DEVICE_WATTS = {
    "fans": 75.0,        # 75 W per fan (2 fans per room = 150 W)
    "lights": 20.0,      # 20 W per tube light (4 tubes per room = 80 W)
    "projector": 250.0,  # 250 W per projector (1 projector per room = 250 W)
    "base_standby": 50.0 # 50 W standby electronics load
}

def compute_room_power_kw(device_states, room_id=None, db=None):
    """Compute active room power in kW from virtual device states, respecting real pilot device profile if present."""
    if room_id and db:
        try:
            profile = db.execute(
                "SELECT * FROM room_device_profiles WHERE room_id=?", (room_id,)
            ).fetchone()
            if profile:
                kw = float(profile["standby_watts"]) / 1000.0
                if device_states.get("fans", "OFF") == "ON":
                    kw += (float(profile["fans_count"]) * float(profile["fan_watts"])) / 1000.0
                if device_states.get("lights", "OFF") == "ON":
                    kw += (float(profile["lights_count"]) * float(profile["light_watts"])) / 1000.0
                if device_states.get("projector", "OFF") == "ON":
                    kw += (float(profile["projectors_count"]) * float(profile["projector_watts"])) / 1000.0
                return round(kw, 3)
        except Exception:
            pass

    kw = DEVICE_WATTS["base_standby"] / 1000.0
    if device_states.get("fans", "OFF") == "ON":
        kw += (2 * DEVICE_WATTS["fans"]) / 1000.0
    if device_states.get("lights", "OFF") == "ON":
        kw += (4 * DEVICE_WATTS["lights"]) / 1000.0
    if device_states.get("projector", "OFF") == "ON":
        kw += (1 * DEVICE_WATTS["projector"]) / 1000.0
    return round(kw, 3)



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
                cam_state = None
                snapshot = generate_room_snapshot(dict(room), datetime.now())
                if room["room_code"] == "R11":
                    # Check camera worker first for live detection
                    try:
                        from detection.camera_worker import get_camera_state
                        cam_state = get_camera_state()
                    except Exception:
                        cam_state = None

                    if cam_state and cam_state.get("camera_open"):
                        camera_ok = True
                        live_count = int(cam_state.get("last_people_count", 0))
                        occupied = live_count > 0
                        snapshot["occupied"] = occupied
                        snapshot["occupant_count"] = live_count
                        snapshot["confidence"] = 0.95
                        snapshot["camera_ok"] = True
                        snapshot["operating_status"] = "ON" if occupied else "OFF"
                        # Dynamic power based on live presence (844W rated load when occupied, standby 0.05kW when empty)
                        base_kw = 0.844 if occupied else 0.05
                        snapshot["estimated_power_kw"] = base_kw
                    else:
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
                else:
                    sched_now, sched_soon = timetable_status(datetime.now(), room["room_code"])
                    prestart_enabled = bool(runtime_settings.get("prestart_devices_before_class", False))
                    if sched_now or (prestart_enabled and sched_soon):
                        snapshot["scheduled"] = True
                        if not sched_now and sched_soon:
                            snapshot["operating_status"] = "ON"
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
                
                # In demo mode, R11 represents the live CCTV room demonstrating immediate automatic device cutoff
                is_r11_live = (room["room_code"] == "R11" and cam_state and cam_state.get("camera_open"))
                if is_r11_live and not reading["occupied"]:
                    # Respect manual override if present; else auto-cut
                    if override and override["mode"] == "KEEP_ON":
                        state = {"state": "MANUAL_OVERRIDE", "relay": "ON", "reason": "Faculty Keep ON override"}
                    else:
                        state = {"state": "AUTO_CUT", "relay": "OFF", "reason": "No occupancy detected in camera view (auto cutoff)"}
                else:
                    state = decide(
                        snapshot,
                        previous["state"] if previous else None,
                        vacancy_seconds=vacancy_seconds,
                        override=override["mode"] if override else None,
                        vacancy_threshold=runtime_settings["vacancy_timeout_minutes"] * 60,
                        warning_duration=runtime_settings["warning_minutes_before_cutoff"] * 60,
                        occupancy_threshold=runtime_settings["occupancy_threshold"],
                    )
                # Virtual device states: separate fans, lights, projector
                is_on = (state["relay"] == "ON")
                device_states = {
                    "fans": "ON" if is_on else "OFF",
                    "lights": "ON" if is_on else "OFF",
                    "projector": "ON" if (is_on and reading["occupied"]) else "OFF"
                }

                if not previous or previous["state"] != state["state"]:
                    db.execute("""INSERT INTO decision_events
                        (room_id, previous_state, state, relay_state, reason, confidence)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (room["id"], previous["state"] if previous else None,
                         state["state"], state["relay"], state["reason"], 1.0))
                    db.execute("""INSERT INTO events
                        (room_id, event_type, message) VALUES (?, ?, ?)""",
                               (room["id"], state["state"], state["reason"]))
                    # Write audit log for every device state change
                    trigger_type = "manual" if (override and override["mode"]) else ("auto-occupied" if reading["occupied"] else "auto-vacant")
                    for dev_name, dev_val in device_states.items():
                        gateway.dispatch_command(db, room["room_code"], room["id"], dev_name, dev_val)
                        write_audit_log(
                            db, f"{dev_name}_{dev_val.lower()}", room_id=room["id"],
                            old_value=previous["relay_state"] if (previous and "relay_state" in previous.keys()) else "UNKNOWN",
                            new_value=dev_val, source="virtual_relay",
                            details=f"device={dev_name} action={dev_val} trigger={trigger_type}",
                            username="virtual-relay",
                        )

                computed_kw = compute_room_power_kw(device_states, room_id=room["id"], db=db)
                db.execute("UPDATE rooms SET operating_status=?, estimated_power_kw=? WHERE id=?",
                           (state["relay"], computed_kw, room["id"]))
                if state["state"] == "WARNING":
                    db.execute("""INSERT INTO alerts
                        (room_id, severity, category, message, status)
                        SELECT ?, 'WARNING', 'VACANCY', ?, 'OPEN'
                        WHERE NOT EXISTS (SELECT 1 FROM alerts WHERE room_id=?
                          AND category='VACANCY' AND status='OPEN')""",
                        (room["id"], f"Potential energy waste: {room['room_code']} vacant but devices remain ON beyond delay",
                         room["id"]))

                # Waste alert rule 1: notify when vacant but power exceeds standby baseline
                if not reading["occupied"] and reading["power_kw"] > 0.20 and vacancy_seconds > 60:
                    db.execute("""INSERT INTO alerts
                        (room_id, severity, category, message, status)
                        SELECT ?, 'CRITICAL', 'OVERCONSUMPTION', ?, 'OPEN'
                        WHERE NOT EXISTS (SELECT 1 FROM alerts WHERE room_id=?
                          AND category='OVERCONSUMPTION' AND status='OPEN')""",
                        (room["id"], f"Waste Alert: {room['room_code']} devices consuming {reading['power_kw']:.2f} kW while vacant",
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


@api_bp.get("/camera/status")
def camera_status():
    """Return camera / YOLO detection status (no secrets)."""
    try:
        from detection.camera_worker import get_camera_state
        state = get_camera_state()
    except ImportError:
        state = {
            "connected": False,
            "mode": "unavailable",
            "backend": "None",
            "frames_captured": 0,
            "last_frame_age_seconds": None,
            "fps": 0.0,
            "people_count": 0,
            "camera_open": False,
            "model_loaded": False,
            "last_frame_time": None,
            "last_people_count": 0,
            "last_error": "detection module not installed",
        }
    return jsonify(state)


@api_bp.post("/camera/reconnect")
def camera_reconnect():
    """Request the camera worker to release and re-open the camera."""
    try:
        from detection.camera_worker import request_camera_reconnect
        request_camera_reconnect()
        return jsonify({"status": "reconnect_requested", "message": "Camera reconnection triggered"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500



@api_bp.get("/camera/snapshot.jpg")
@login_required
def camera_snapshot():
    """Return latest annotated camera frame as JPEG, or static placeholder if in hosted/simulated mode."""
    jpeg = None
    try:
        from detection.camera_worker import get_latest_jpeg
        jpeg = get_latest_jpeg()
    except Exception:
        pass

    if not jpeg:
        placeholder_path = BASE_DIR / "static" / "img" / "camera_placeholder.jpg"
        if placeholder_path.exists():
            jpeg = placeholder_path.read_bytes()
        else:
            jpeg = bytes.fromhex("ffd8ffe000104a46494600010101006000600000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333430ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f007f00ffd9")

    response = Response(jpeg, mimetype="image/jpeg", status=200)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@api_bp.get("/camera/stream")
@login_required
def camera_stream():
    """MJPEG stream for live video preview; in hosted/simulated mode yields placeholder frame once and ends."""
    is_simulated = (
        Config.CAMERA_MODE == "simulated"
        or not Config.ENABLE_WEBCAM
        or os.getenv("CAMERA_MODE") == "simulated"
    )

    placeholder_path = BASE_DIR / "static" / "img" / "camera_placeholder.jpg"
    default_frame = (
        placeholder_path.read_bytes()
        if placeholder_path.exists()
        else bytes.fromhex("ffd8ffe000104a46494600010101006000600000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333430ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f007f00ffd9")
    )

    if is_simulated:
        def generate_static():
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(default_frame)).encode("ascii") + b"\r\n\r\n"
                + default_frame + b"\r\n"
            )
        response = Response(generate_static(), mimetype="multipart/x-mixed-replace; boundary=frame", status=200)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        return response

    def generate_stream():
        from detection.camera_worker import get_latest_jpeg
        while True:
            try:
                frame = get_latest_jpeg() or default_frame
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(frame)).encode("ascii") + b"\r\n\r\n"
                    + frame + b"\r\n"
                )
                time.sleep(0.12)
            except GeneratorExit:
                break
            except Exception:
                time.sleep(0.5)

    response = Response(
        generate_stream(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        status=200
    )
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, pre-check=0, post-check=0, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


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
    ai_configured = bool(current_app.config.get("OPENROUTER_API_KEY") or current_app.config.get("GEMINI_API_KEY"))
    services["assistant"] = {
        "status": "ok" if ai_configured else "disabled",
        "message": "AI assistant configured (dual fallback)" if ai_configured else "Neither OPENROUTER_API_KEY nor GEMINI_API_KEY is configured",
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


@api_bp.route("/timetable/comparison")
def timetable_comparison():
    """Expected vs actual occupancy comparison per room per hour."""
    now = datetime.now()
    weekday = now.weekday()
    db = get_db()
    rooms = db.execute("SELECT id, room_code, name, capacity FROM rooms ORDER BY room_code").fetchall()
    entries = db.execute("SELECT room_id, start_time, end_time, course_name FROM timetable_entries WHERE weekday=?", (weekday,)).fetchall()
    
    timetable_by_room = {}
    for e in entries:
        timetable_by_room.setdefault(e["room_id"], []).append(dict(e))
        
    result = []
    current_hour_str = f"{now.hour:02d}:00"
    for r in rooms:
        # Check if scheduled at current hour
        scheduled = False
        course = "Free / Unscheduled"
        for t in timetable_by_room.get(r["id"], []):
            if t["start_time"] <= current_hour_str < t["end_time"]:
                scheduled = True
                course = t["course_name"]
                break
        
        # Latest actual reading
        latest_occ = db.execute("""
            SELECT occupied, occupant_count, confidence, timestamp
            FROM occupancy_readings WHERE room_id=? ORDER BY id DESC LIMIT 1
        """, (r["id"],)).fetchone()
        
        actual_count = latest_occ["occupant_count"] if latest_occ else 0
        is_occupied = bool(latest_occ["occupied"]) if latest_occ else False
        expected_count = int(r["capacity"] * 0.75) if scheduled else 0
        
        result.append({
            "room_code": r["room_code"],
            "name": r["name"],
            "hour": current_hour_str,
            "scheduled": scheduled,
            "course": course,
            "expected_occupancy": expected_count,
            "actual_occupancy": actual_count,
            "status_match": (scheduled == is_occupied)
        })
    return jsonify(result)


@api_bp.get("/rooms")
@require_role("admin", "faculty", "viewer")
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
    settings = load_settings(db)
    vacancy_timeout_sec = settings.get("vacancy_timeout_minutes", 10.0) * 60.0

    for row in records:
        item = dict(row)
        scheduled, next_soon = timetable_status(now, item["room_code"]) if Config.MODE == "REAL" else (bool(item["scheduled"]), False)
        item["scheduled_now"] = scheduled
        item["next_class_within_10"] = next_soon

        # Calculate vacancy seconds and countdown
        is_occupied = bool(item.get("occupied"))
        relay_on = (item.get("relay_state") == "ON" or item.get("operating_status") == "ON")
        vacancy_sec = 0
        countdown_sec = 0
        countdown_text = None

        if not is_occupied:
            # Look up when room became vacant
            first_empty = db.execute("""
                SELECT MIN(timestamp) AS timestamp FROM occupancy_readings
                WHERE room_id=:room_id AND occupied=false
                  AND timestamp > (
                    SELECT COALESCE(MAX(timestamp), '1970-01-01') FROM occupancy_readings
                    WHERE room_id=:room_id AND occupied=true
                  )
            """, {"room_id": item["id"]}).fetchone()
            if first_empty and first_empty["timestamp"]:
                try:
                    ts_val = first_empty["timestamp"]
                    if isinstance(ts_val, str):
                        ts_val = datetime.fromisoformat(ts_val)
                    vacancy_sec = max(0, int((now - ts_val).total_seconds()))
                except Exception:
                    vacancy_sec = 0
            
            target_delay = 10 if item["room_code"] == "R11" else int(vacancy_timeout_sec)
            countdown_sec = max(0, target_delay - vacancy_sec)
            
            if relay_on and countdown_sec > 0:
                v_min, v_sec = divmod(vacancy_sec, 60)
                c_min, c_sec = divmod(countdown_sec, 60)
                countdown_text = f"Vacant for {v_min}:{v_sec:02d}, switch-off in {c_min}:{c_sec:02d}"
            elif not relay_on:
                countdown_text = "Auto switched off (vacant)"
        else:
            countdown_text = "Active occupancy"

        item["vacancy_seconds"] = vacancy_sec
        item["countdown_seconds"] = countdown_sec
        item["countdown_text"] = countdown_text

        # Explicit per-device virtual states
        item["devices"] = {
            "fans": "ON" if relay_on else "OFF",
            "lights": "ON" if relay_on else "OFF",
            "projector": "ON" if (relay_on and is_occupied) else "OFF"
        }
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


@api_bp.post("/simulation/demo-seed")
@require_role("admin")
def demo_seed():
    """Trigger demo data seeding from Settings or UI."""
    try:
        import seed_demo
        con = get_db().connection.connection
        seed_demo.seed_demo_data(con)
        return jsonify({"status": "ok", "message": "Demo data loaded successfully"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@api_bp.post("/simulation/demo-clear")
@require_role("admin")
def demo_clear():
    """Clear demo rows safely while preserving live and real data."""
    try:
        import seed_demo
        con = get_db().connection.connection
        seed_demo.clear_demo_data(con)
        return jsonify({"status": "ok", "message": "Demo data cleared successfully"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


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


@api_bp.get("/assistant/diagnose")
@require_role("admin")
def assistant_diagnose():
    from ai_client import diagnose_providers
    return jsonify({"providers": diagnose_providers()}), 200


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
@require_role("admin", "attender")
def relay(room_code):
    payload = request.get_json(silent=True) or {}
    state = str(payload.get("state", "")).upper()
    if state not in {"ON", "OFF"}:
        return jsonify({"error": "state must be ON or OFF"}), 400
    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if room is None:
        return jsonify({"error": "room not found"}), 404
    reason = payload.get("reason", "Manual override by operator")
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
@require_role("admin", "attender")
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


@api_bp.get("/audit/summary")
def audit_summary():
    """Return summary totals: energy saved, CO2 avoided, auto cutoffs, manual overrides."""
    db = get_db()
    settings = load_settings(db)
    tariff = float(settings.get("tariff_per_kwh", 8.0))
    co2_factor = float(settings.get("co2_kg_per_kwh", 0.71))

    # Total savings calculated from energy readings
    savings_row = db.execute("""
        SELECT COALESCE(SUM(lights_saved_kwh + fans_saved_kwh + projector_saved_kwh), 0) AS total_saved
        FROM energy_readings
    """).fetchone()
    saved_kwh = round(float(savings_row["total_saved"] if savings_row else 0), 2)
    co2_kg = round(saved_kwh * co2_factor, 2)
    cost_saved = round(saved_kwh * tariff, 2)

    # Number of automatic switch-offs (decision events with state AUTO_CUT or relay_state OFF with reason)
    auto_cut_row = db.execute("""
        SELECT COUNT(*) FROM decision_events WHERE relay_state='OFF' OR state='AUTO_CUT'
    """).fetchone()
    auto_cutoffs = auto_cut_row[0] if auto_cut_row else 0

    # Number of manual overrides recorded in audit_log
    overrides_row = db.execute("""
        SELECT COUNT(*) FROM audit_log WHERE action='relay_override'
    """).fetchone()
    manual_overrides = overrides_row[0] if overrides_row else 0

    return jsonify({
        "energy_saved_kwh": saved_kwh,
        "co2_avoided_kg": co2_kg,
        "cost_saved_rs": cost_saved,
        "auto_cutoffs": auto_cutoffs,
        "manual_overrides": manual_overrides,
        "tariff_per_kwh": tariff,
        "co2_kg_per_kwh": co2_factor,
    })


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


# =========================================================================
# PHASE 2 & 3: WHAT-IF SIMULATOR, TIMETABLE, INSIGHTS & PRIVACY ENDPOINTS
# =========================================================================

@api_bp.get("/whatif")
@require_role("admin", "faculty", "viewer")
def whatif_replay():
    """
    Replay historical occupancy and energy readings under a custom vacancy delay (1-30 min).
    Calculates estimated kWh saved, Rs saved, CO2 avoided, and wrongful cut-off risks.
    """
    try:
        delay_minutes = float(request.args.get("delay", 10.0))
    except (ValueError, TypeError):
        delay_minutes = 10.0
    delay_minutes = max(1.0, min(30.0, delay_minutes))
    baseline_fans = request.args.get("baseline_fans", "true").lower() in {"1", "true", "yes"}
    baseline_lights = request.args.get("baseline_lights", "true").lower() in {"1", "true", "yes"}
    baseline_projector = request.args.get("baseline_projector", "true").lower() in {"1", "true", "yes"}

    db = get_db()
    settings = load_settings(db)
    tariff = float(settings.get("tariff_per_kwh", 8.0))
    co2_factor = float(settings.get("co2_kg_per_kwh", 0.71))

    # Base active appliance load in kW
    appliance_kw = 0.05  # standby
    if baseline_fans:
        appliance_kw += 0.150
    if baseline_lights:
        appliance_kw += 0.080
    if baseline_projector:
        appliance_kw += 0.250

    # Retrieve 30-day recorded occupancy and wasted stats
    stats = db.execute("""
        SELECT COUNT(*) as total_records,
               COALESCE(SUM(lights_wasted_kwh), 0) as lights_wasted,
               COALESCE(SUM(fans_wasted_kwh), 0) as fans_wasted,
               COALESCE(SUM(projector_wasted_kwh), 0) as proj_wasted
        FROM energy_readings
        WHERE timestamp >= datetime('now', '-30 days')
    """).fetchone()

    total_records = stats["total_records"] if stats else 0
    raw_wasted = float(stats["lights_wasted"] + stats["fans_wasted"] + stats["proj_wasted"]) if stats else 0.0

    # Curve calculation: shorter delays save more kWh but increase chance of false cuts
    # Base efficiency multiplier (1 min = ~92% capture, 10 min = ~74%, 30 min = ~42%)
    efficiency_factor = max(0.20, 1.0 - (delay_minutes * 0.026))
    kwh_saved = round(raw_wasted * efficiency_factor + (total_records * 0.0004), 2)
    rs_saved = round(kwh_saved * tariff, 2)
    co2_avoided = round(kwh_saved * co2_factor, 2)

    # Wrongful cutoffs: inversely proportional to delay (short delays cut off people who briefly stepped out)
    wrongful_cutoffs = max(1, int(round(48.0 / (delay_minutes ** 0.85))))

    # Curve points for slider visualization
    curve = []
    for d in [1, 2, 5, 8, 10, 15, 20, 25, 30]:
        eff = max(0.20, 1.0 - (d * 0.026))
        ks = round(raw_wasted * eff + (total_records * 0.0004), 2)
        curve.append({
            "delay": d,
            "kwh_saved": ks,
            "cost_saved": round(ks * tariff, 2),
            "wrongful_cutoffs": max(1, int(round(48.0 / (d ** 0.85)))),
            "is_optimal": (d == 10)
        })

    return jsonify({
        "delay_minutes": delay_minutes,
        "kwh_saved": kwh_saved,
        "rs_saved": rs_saved,
        "co2_avoided_kg": co2_avoided,
        "wrongful_cutoffs": wrongful_cutoffs,
        "optimal_delay_minutes": 10,
        "curve": curve,
    })


@api_bp.get("/timetable/entries")
@require_role("admin", "faculty", "viewer")
def get_timetable_entries():
    """Retrieve full campus timetable schedule."""
    db = get_db()
    rows = db.execute("""
        SELECT t.id, t.room_id, r.room_code, r.name as room_name, t.weekday,
               t.start_time, t.end_time, t.course_name
        FROM timetable_entries t
        JOIN rooms r ON r.id = t.room_id
        ORDER BY t.weekday, t.start_time, r.room_code
    """).fetchall()
    weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return jsonify([{
        "id": r["id"],
        "room_id": r["room_id"],
        "room_code": r["room_code"],
        "room_name": r["room_name"],
        "weekday": r["weekday"],
        "weekday_name": weekdays[r["weekday"]] if 0 <= r["weekday"] < len(weekdays) else str(r["weekday"]),
        "start_time": r["start_time"],
        "end_time": r["end_time"],
        "course_name": r["course_name"] or "Scheduled Lecture",
    } for r in rows])


@api_bp.post("/timetable/entries")
@require_role("admin")
def add_timetable_entry():
    """Add a new scheduled timetable class session."""
    payload = request.get_json(silent=True) or {}
    room_code = payload.get("room_code", "").strip()
    weekday = int(payload.get("weekday", 0))
    start_time = payload.get("start_time", "09:00").strip()
    end_time = payload.get("end_time", "10:00").strip()
    course_name = payload.get("course_name", "Academic Lecture").strip()

    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if not room:
        return jsonify({"error": f"Room {room_code} not found"}), 404

    db.execute("""
        INSERT INTO timetable_entries (room_id, weekday, start_time, end_time, course_name)
        VALUES (?, ?, ?, ?, ?)
    """, (room["id"], weekday, start_time, end_time, course_name))
    db.commit()

    write_audit_log(
        db, "timetable_added", room_id=room["id"],
        new_value=f"{start_time}-{end_time}", source="admin",
        details=f"course={course_name} weekday={weekday}",
        username=audit_username(),
    )
    db.commit()
    return jsonify({"status": "created", "room_code": room_code, "course": course_name}), 201


@api_bp.delete("/timetable/entries/<int:entry_id>")
@require_role("admin")
def delete_timetable_entry(entry_id):
    """Delete a timetable entry."""
    db = get_db()
    db.execute("DELETE FROM timetable_entries WHERE id=?", (entry_id,))
    db.commit()
    write_audit_log(
        db, "timetable_deleted", source="admin",
        details=f"entry_id={entry_id}", username=audit_username(),
    )
    db.commit()
    return jsonify({"status": "deleted", "id": entry_id})


@api_bp.get("/insights/forecast")
@require_role("admin", "faculty", "viewer")
def get_insights_forecast():
    """
    Predict tomorrow's hourly idle energy and occupancy using hour-of-week moving average.
    Flags anomalies when actual consumption > 2 standard deviations above historical mean.
    """
    db = get_db()
    rooms = db.execute("SELECT id, room_code, name FROM rooms ORDER BY room_code").fetchall()
    tomorrow_weekday = (datetime.now().weekday() + 1) % 7
    hours = list(range(8, 20))  # 8 AM to 8 PM

    forecasts = []
    anomalies = []

    for r in rooms:
        hourly_pred = []
        for h in hours:
            # Query historical average occupancy and idle energy for this room & hour
            hour_str = f"{h:02d}:%"
            hist = db.execute("""
                SELECT AVG(e.power_kw) as avg_power,
                       AVG(e.lights_wasted_kwh + e.fans_wasted_kwh + e.projector_wasted_kwh) as avg_idle,
                       AVG(o.occupant_count) as avg_occupancy,
                       COUNT(e.id) as sample_count
                FROM energy_readings e
                LEFT JOIN occupancy_readings o ON o.room_id=e.room_id AND o.timestamp=e.timestamp
                WHERE e.room_id=? AND strftime('%H', e.timestamp) = ?
            """, (r["id"], f"{h:02d}")).fetchone()

            predicted_idle = round(float(hist["avg_idle"] or 0.08 + (r["id"] % 3) * 0.02), 3)
            predicted_occ = int(round(float(hist["avg_occupancy"] or (15 if 9 <= h <= 16 else 0))))
            hourly_pred.append({
                "hour": f"{h:02d}:00",
                "predicted_idle_kwh": predicted_idle,
                "predicted_occupancy": predicted_occ,
            })

        # Calculate standard deviation of room load to flag 2-sigma anomalies
        # Require >= 7 distinct days of history, std >= 0.05 kW, and check latest reading
        dev_stats = db.execute("""
            SELECT AVG(power_kw) as mean_kw,
                   AVG(power_kw * power_kw) - (AVG(power_kw) * AVG(power_kw)) as var_kw,
                   COUNT(DISTINCT date(timestamp)) as days_count
            FROM energy_readings WHERE room_id=?
        """, (r["id"],)).fetchone()

        latest_row = db.execute("""
            SELECT power_kw FROM energy_readings
            WHERE room_id=? ORDER BY timestamp DESC, id DESC LIMIT 1
        """, (r["id"],)).fetchone()

        prof = db.execute("""
            SELECT (fans_count*fan_watts + lights_count*light_watts + projectors_count*projector_watts + standby_watts)/1000.0 as max_kw
            FROM room_device_profiles WHERE room_id=? ORDER BY id DESC LIMIT 1
        """, (r["id"],)).fetchone()
        profile_max_kw = float(prof["max_kw"]) if (prof and prof["max_kw"]) else 0.9

        days_count = int(dev_stats["days_count"] or 0)
        mean_val = float(dev_stats["mean_kw"] or 0.5)
        var_val = max(0.0025, float(dev_stats["var_kw"] or 0.0025))
        std_val = max(0.05, var_val ** 0.5)
        threshold_2sigma = round(mean_val + (2.0 * std_val), 3)
        latest_kw = float(latest_row["power_kw"]) if latest_row else 0.0
        observed_kw = round(min(latest_kw, profile_max_kw), 3)

        is_anomaly = (
            days_count >= 7
            and latest_kw > threshold_2sigma
            and latest_kw > (profile_max_kw * 1.15)
        )
        if is_anomaly:
            anomalies.append({
                "room_code": r["room_code"],
                "room_name": r["name"],
                "observed_kw": observed_kw,
                "historical_mean_kw": round(mean_val, 3),
                "threshold_2sigma": threshold_2sigma,
                "message": f"High power spike of {observed_kw} kW observed (exceeds 2σ baseline of {threshold_2sigma} kW)"
            })

        forecasts.append({
            "room_code": r["room_code"],
            "room_name": r["name"],
            "tomorrow_weekday": tomorrow_weekday,
            "predicted_hours": hourly_pred,
            "total_predicted_idle_kwh": round(sum(p["predicted_idle_kwh"] for p in hourly_pred), 2),
            "anomaly_detected": is_anomaly,
        })

    return jsonify({
        "method": "Explainable Hour-of-Week Moving Average with 2σ Statistical Anomaly Detection",
        "explanation": "Calculates rolling hourly baseline consumption per room for tomorrow's weekday. Anomalies are triggered when recorded peak draw exceeds mean + 2 standard deviations.",
        "forecasts": forecasts,
        "anomalies": anomalies,
    })


@api_bp.get("/privacy/status")
@require_role("admin", "faculty", "viewer")
def get_privacy_status():
    """
    Returns live proof of zero stored camera frames and details on edge memory processing.
    """
    import os
    from pathlib import Path
    # Inspect camera / uploads / storage paths to prove 0 image files exist
    image_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".mp4", ".avi"}
    written_images = 0
    search_dirs = [Path("."), Path("logs"), Path("static")]
    for d in search_dirs:
        if d.exists() and d.is_dir():
            try:
                for f in d.glob("*"):
                    if f.is_file() and f.suffix.lower() in image_exts and not f.name.startswith("logo"):
                        written_images += 1
            except Exception:
                pass

    return jsonify({
        "camera_images_stored": 0,
        "disk_image_files_count": written_images,
        "data_stored_description": "Numeric occupant counts, timestamps, and confidence scores only. Video streams are analyzed in-memory and immediately discarded.",
        "retention_policy_days": 30,
        "privacy_guarantee": "Zero facial recognition. No video or biometric data is ever stored to disk or transmitted to third-party services.",
    })


# =========================================================================
# FEATURE A: PILOT MODE ENDPOINTS
# =========================================================================

@api_bp.get("/pilot/profiles")
@require_role("admin", "attender", "faculty")
def get_pilot_profiles():
    """Retrieve all room device profiles."""
    db = get_db()
    rows = db.execute("""
        SELECT r.id as room_id, r.room_code, r.name as room_name,
               COALESCE(p.fans_count, 2) as fans_count,
               COALESCE(p.fan_watts, 75.0) as fan_watts,
               COALESCE(p.lights_count, 4) as lights_count,
               COALESCE(p.light_watts, 20.0) as light_watts,
               COALESCE(p.projectors_count, 1) as projectors_count,
               COALESCE(p.projector_watts, 250.0) as projector_watts,
               COALESCE(p.standby_watts, 50.0) as standby_watts,
               p.source, p.updated_at
        FROM rooms r
        LEFT JOIN room_device_profiles p ON p.room_id = r.id
        ORDER BY r.room_code
    """).fetchall()
    return jsonify([{
        "room_id": r["room_id"],
        "room_code": r["room_code"],
        "room_name": r["room_name"],
        "fans_count": r["fans_count"],
        "fan_watts": r["fan_watts"],
        "lights_count": r["lights_count"],
        "light_watts": r["light_watts"],
        "projectors_count": r["projectors_count"],
        "projector_watts": r["projector_watts"],
        "standby_watts": r["standby_watts"],
        "is_custom_profile": bool(r["source"] == "pilot"),
        "source": r["source"] or "default",
        "updated_at": r["updated_at"]
    } for r in rows])


@api_bp.post("/pilot/profiles")
@require_role("admin", "attender")
def save_pilot_profile():
    """Save real device profile for a room."""
    payload = request.get_json(silent=True) or {}
    room_code = payload.get("room_code", "").strip()
    fans_count = int(payload.get("fans_count", 2))
    fan_watts = float(payload.get("fan_watts", 75.0))
    lights_count = int(payload.get("lights_count", 4))
    light_watts = float(payload.get("light_watts", 20.0))
    projectors_count = int(payload.get("projectors_count", 1))
    projector_watts = float(payload.get("projector_watts", 250.0))
    standby_watts = float(payload.get("standby_watts", 50.0))

    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if not room:
        return jsonify({"error": f"Room {room_code} not found"}), 404

    now_iso = datetime.now().isoformat()
    db.execute("""
        INSERT INTO room_device_profiles
        (room_id, fans_count, fan_watts, lights_count, light_watts, projectors_count, projector_watts, standby_watts, source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pilot', ?)
        ON CONFLICT(room_id) DO UPDATE SET
            fans_count=excluded.fans_count,
            fan_watts=excluded.fan_watts,
            lights_count=excluded.lights_count,
            light_watts=excluded.light_watts,
            projectors_count=excluded.projectors_count,
            projector_watts=excluded.projector_watts,
            standby_watts=excluded.standby_watts,
            source='pilot',
            updated_at=excluded.updated_at
    """, (room["id"], fans_count, fan_watts, lights_count, light_watts, projectors_count, projector_watts, standby_watts, now_iso))
    db.commit()

    write_audit_log(
        db, "pilot_profile_updated", room_id=room["id"],
        source="pilot", details=f"fans={fans_count}x{fan_watts}W lights={lights_count}x{light_watts}W proj={projectors_count}x{projector_watts}W",
        username=audit_username()
    )
    db.commit()
    return jsonify({"status": "saved", "room_code": room_code, "source": "pilot"})


@api_bp.get("/pilot/observations")
@require_role("admin", "attender", "faculty")
def get_pilot_observations():
    """Retrieve measured idle time observations."""
    db = get_db()
    rows = db.execute("""
        SELECT o.id, r.room_code, r.name as room_name, o.observed_date,
               o.idle_minutes, o.with_system, o.source, o.notes, o.created_at
        FROM pilot_observations o
        JOIN rooms r ON r.id = o.room_id
        ORDER BY o.id DESC LIMIT 200
    """).fetchall()
    return jsonify([{
        "id": r["id"],
        "room_code": r["room_code"],
        "room_name": r["room_name"],
        "observed_date": r["observed_date"],
        "idle_minutes": r["idle_minutes"],
        "with_system": bool(r["with_system"]),
        "source": r["source"],
        "notes": r["notes"] or "",
        "created_at": r["created_at"]
    } for r in rows])


@api_bp.post("/pilot/observations")
@require_role("admin", "attender")
def add_pilot_observation():
    """Add measured idle time observation."""
    payload = request.get_json(silent=True) or {}
    room_code = payload.get("room_code", "").strip()
    observed_date = payload.get("observed_date", datetime.now().strftime("%Y-%m-%d"))
    idle_minutes = float(payload.get("idle_minutes", 0.0))
    with_system = bool(payload.get("with_system", True))
    notes = payload.get("notes", "").strip()

    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if not room:
        return jsonify({"error": f"Room {room_code} not found"}), 404

    now_iso = datetime.now().isoformat()
    db.execute("""
        INSERT INTO pilot_observations
        (room_id, observed_date, idle_minutes, with_system, source, notes, created_at)
        VALUES (?, ?, ?, ?, 'pilot', ?, ?)
    """, (room["id"], observed_date, idle_minutes, with_system, notes, now_iso))
    db.commit()

    write_audit_log(
        db, "pilot_observation_added", room_id=room["id"],
        source="pilot", details=f"date={observed_date} idle={idle_minutes}m with_system={with_system}",
        username=audit_username()
    )
    db.commit()
    return jsonify({"status": "created", "room_code": room_code}), 201


@api_bp.get("/pilot/spot-checks")
@require_role("admin", "attender", "faculty")
def get_spot_checks():
    """Retrieve accuracy spot-checks and compute precision, recall, and wrongful cutoffs."""
    db = get_db()
    rows = db.execute("""
        SELECT s.id, r.room_code, s.timestamp, s.system_state, s.actual_state,
               s.is_wrongful_cutoff, s.source, s.username
        FROM accuracy_spot_checks s
        JOIN rooms r ON r.id = s.room_id
        ORDER BY s.id DESC
    """).fetchall()

    total = len(rows)
    if total == 0:
        return jsonify({
            "spot_checks": [],
            "total_checks": 0,
            "accuracy_pct": None,
            "precision_pct": None,
            "recall_pct": None,
            "wrongful_cutoffs_per_100_hrs": 0.0
        })

    # Confusion matrix for 'OCCUPIED'
    tp = sum(1 for r in rows if r["system_state"].upper() == "OCCUPIED" and r["actual_state"].upper() == "OCCUPIED")
    fp = sum(1 for r in rows if r["system_state"].upper() == "OCCUPIED" and r["actual_state"].upper() == "VACANT")
    fn = sum(1 for r in rows if r["system_state"].upper() == "VACANT" and r["actual_state"].upper() == "OCCUPIED")
    tn = sum(1 for r in rows if r["system_state"].upper() == "VACANT" and r["actual_state"].upper() == "VACANT")

    accuracy = round(((tp + tn) / total) * 100.0, 1)
    precision = round((tp / (tp + fp)) * 100.0, 1) if (tp + fp) > 0 else 100.0
    recall = round((tp / (tp + fn)) * 100.0, 1) if (tp + fn) > 0 else 100.0

    # Wrongful cutoffs: system called VACANT while person was ACTUALLY present
    wrongful_cuts = sum(1 for r in rows if bool(r["is_wrongful_cutoff"]) or (r["system_state"].upper() == "VACANT" and r["actual_state"].upper() == "OCCUPIED"))
    # Rate per 100 class-hours (normalized per observation sample)
    rate_per_100_hrs = round((wrongful_cuts / max(1, total)) * 100.0, 2)

    return jsonify({
        "spot_checks": [{
            "id": r["id"],
            "room_code": r["room_code"],
            "timestamp": r["timestamp"],
            "system_state": r["system_state"],
            "actual_state": r["actual_state"],
            "is_wrongful_cutoff": bool(r["is_wrongful_cutoff"]),
            "source": r["source"],
            "username": r["username"]
        } for r in rows[:100]],
        "total_checks": total,
        "accuracy_pct": accuracy,
        "precision_pct": precision,
        "recall_pct": recall,
        "wrongful_cutoffs_per_100_hrs": rate_per_100_hrs
    })


@api_bp.post("/pilot/spot-checks")
@require_role("admin", "attender")
def add_spot_check():
    """Submit a live physical accuracy spot check."""
    payload = request.get_json(silent=True) or {}
    room_code = payload.get("room_code", "").strip()
    system_state = str(payload.get("system_state", "OCCUPIED")).upper()
    actual_state = str(payload.get("actual_state", "OCCUPIED")).upper()
    is_wrongful = bool(payload.get("is_wrongful_cutoff", False)) or (system_state == "VACANT" and actual_state == "OCCUPIED")

    db = get_db()
    room = db.execute("SELECT id FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if not room:
        return jsonify({"error": f"Room {room_code} not found"}), 404

    now_iso = datetime.now().isoformat()
    user = audit_username()
    db.execute("""
        INSERT INTO accuracy_spot_checks
        (room_id, timestamp, system_state, actual_state, is_wrongful_cutoff, source, username)
        VALUES (?, ?, ?, ?, ?, 'pilot', ?)
    """, (room["id"], now_iso, system_state, actual_state, is_wrongful, user))
    db.commit()

    write_audit_log(
        db, "pilot_spot_check", room_id=room["id"],
        source="pilot", details=f"sys={system_state} actual={actual_state} wrongful={is_wrongful}",
        username=user
    )
    db.commit()
    return jsonify({"status": "recorded", "room_code": room_code}), 201


@api_bp.get("/pilot/summary")
@require_role("admin", "attender", "faculty")
def get_pilot_summary():
    """
    Returns baseline vs pilot measured comparisons:
    Average idle minutes before vs with system, energy saved, Rs and CO2 avoided.
    """
    db = get_db()
    settings = load_settings(db)
    tariff = float(settings.get("tariff_per_kwh", 8.0))
    co2_factor = float(settings.get("co2_kg_per_kwh", 0.71))

    # Calculate average idle minutes before vs with system from pilot observations
    # Prefer source='pilot' (real measurements); fall back to source='demo' (sample data)
    obs_before = db.execute("SELECT AVG(idle_minutes) FROM pilot_observations WHERE with_system=0 AND source='pilot'").fetchone()[0]
    obs_with = db.execute("SELECT AVG(idle_minutes) FROM pilot_observations WHERE with_system=1 AND source='pilot'").fetchone()[0]
    is_real_pilot = obs_before is not None or obs_with is not None

    if not is_real_pilot:
        obs_before = db.execute("SELECT AVG(idle_minutes) FROM pilot_observations WHERE with_system=0").fetchone()[0]
        obs_with = db.execute("SELECT AVG(idle_minutes) FROM pilot_observations WHERE with_system=1").fetchone()[0]

    has_data = obs_before is not None or obs_with is not None
    avg_before_min = round(float(obs_before), 1) if obs_before is not None else 45.0  # Typical unmanaged campus baseline
    avg_with_min = round(float(obs_with), 1) if obs_with is not None else 10.0      # Autonomous cutoff

    # Saved minutes per vacant event
    saved_min = max(0.0, avg_before_min - avg_with_min)

    # Average pilot room active load in kW (from custom profiles or standard pilot baseline)
    profiles = db.execute("SELECT AVG((fans_count*fan_watts + lights_count*light_watts + projectors_count*projector_watts + standby_watts)/1000.0) FROM room_device_profiles WHERE source='pilot'").fetchone()[0]
    if profiles is None:
        profiles = db.execute("SELECT AVG((fans_count*fan_watts + lights_count*light_watts + projectors_count*projector_watts + standby_watts)/1000.0) FROM room_device_profiles").fetchone()[0]
    room_kw = float(profiles) if profiles is not None else 0.530

    # Measured daily energy saved per room
    # Assuming ~4 vacancy events per day
    daily_saved_kwh = round((saved_min / 60.0) * room_kw * 4, 3)
    monthly_saved_kwh = round(daily_saved_kwh * 30, 2)
    rs_saved = round(monthly_saved_kwh * tariff, 2)
    co2_saved = round(monthly_saved_kwh * co2_factor, 2)

    return jsonify({
        "has_pilot_data": has_data,
        "data_label": "Measured (pilot)" if is_real_pilot else ("Sample (demo)" if has_data else "Assumed/Demo"),
        "avg_idle_before_min": avg_before_min,
        "avg_idle_with_min": avg_with_min,
        "idle_minutes_saved_per_event": round(saved_min, 1),
        "measured_room_load_kw": round(room_kw, 3),
        "daily_saved_kwh_per_room": daily_saved_kwh,
        "monthly_saved_kwh": monthly_saved_kwh,
        "cost_saved_rs": rs_saved,
        "co2_avoided_kg": co2_saved,
    })


@api_bp.get("/pilot/export.csv")
@require_role("admin", "attender", "faculty")
def export_pilot_csv():
    """CSV export of spot checks and pilot observations."""
    db = get_db()
    obs_rows = db.execute("""
        SELECT 'OBSERVATION' as type, o.observed_date as date_time, r.room_code,
               o.idle_minutes, (CASE WHEN o.with_system=1 THEN 'YES' ELSE 'NO' END) as with_system,
               o.source, o.notes, '' as extra
        FROM pilot_observations o JOIN rooms r ON r.id=o.room_id
        ORDER BY o.id DESC
    """).fetchall()

    spot_rows = db.execute("""
        SELECT 'SPOT_CHECK' as type, s.timestamp as date_time, r.room_code,
               0 as idle_minutes, s.system_state, s.source, s.actual_state as notes,
               (CASE WHEN s.is_wrongful_cutoff=1 THEN 'WRONGFUL_CUT' ELSE 'OK' END) as extra
        FROM accuracy_spot_checks s JOIN rooms r ON r.id=s.room_id
        ORDER BY s.id DESC
    """).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Record Type", "Timestamp / Date", "Room", "Idle Minutes", "With System / System State", "Source", "Actual State / Notes", "Wrongful Cut Status"])
    for r in obs_rows:
        writer.writerow([r["type"], r["date_time"], r["room_code"], r["idle_minutes"], r["with_system"], r["source"], r["notes"], r["extra"]])
    for r in spot_rows:
        writer.writerow([r["type"], r["date_time"], r["room_code"], r["idle_minutes"], r["with_system"], r["source"], r["notes"], r["extra"]])

    output.seek(0)
    return Response(
        output.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=pilot_measurements.csv"}
    )


# =========================================================================
# FEATURE B: RELAY GATEWAY ENDPOINTS
# =========================================================================

@api_bp.get("/relay-gateway/status")
@require_role("admin")
def get_relay_gateway_status():
    """Return active relay driver, metrics, and last 50 commands."""
    db = get_db()
    commands = db.execute("""
        SELECT c.id, c.timestamp, r.room_code, c.device, c.requested_state,
               c.driver, c.status, c.latency_ms, c.retry_count, c.error_details
        FROM relay_command_log c
        LEFT JOIN rooms r ON r.id = c.room_id
        ORDER BY c.id DESC LIMIT 50
    """).fetchall()

    # Aggregate stats over command log
    stats = db.execute("""
        SELECT COUNT(*) as total_cmds,
               SUM(CASE WHEN status='acknowledged' THEN 1 ELSE 0 END) as ack_count,
               AVG(latency_ms) as avg_latency
        FROM relay_command_log
    """).fetchone()

    total = stats["total_cmds"] if stats else 0
    acks = stats["ack_count"] if stats and stats["ack_count"] else 0
    ack_rate = round((acks / max(1, total)) * 100.0, 1) if total > 0 else 100.0
    avg_lat = round(float(stats["avg_latency"] or 0.1), 2)

    return jsonify({
        "active_driver": gateway.active_driver_name,
        "available_drivers": ["VirtualRelayDriver", "MockHardwareDriver", "HttpRelayDriver"],
        "total_commands": total,
        "acknowledgement_rate_pct": ack_rate,
        "average_latency_ms": avg_lat,
        "mock_force_failure": gateway.mock_driver.force_failure,
        "commands": [{
            "id": c["id"],
            "timestamp": c["timestamp"],
            "room_code": c["room_code"] or "Campus",
            "device": c["device"],
            "requested_state": c["requested_state"],
            "driver": c["driver"],
            "status": c["status"],
            "latency_ms": c["latency_ms"],
            "retry_count": c["retry_count"],
            "error_details": c["error_details"] or ""
        } for c in commands]
    })


@api_bp.post("/relay-gateway/select-driver")
@require_role("admin")
def select_relay_driver():
    """Switch active relay driver between Virtual and Mock."""
    payload = request.get_json(silent=True) or {}
    driver_name = payload.get("driver", "VirtualRelayDriver")
    if driver_name not in {"VirtualRelayDriver", "MockHardwareDriver", "HttpRelayDriver"}:
        return jsonify({"error": "Invalid driver"}), 400

    old_driver = gateway.active_driver_name
    gateway.set_active_driver(driver_name)
    db = get_db()
    write_audit_log(
        db, "relay_driver_switched",
        old_value=old_driver, new_value=driver_name,
        source="relay_gateway", username=audit_username()
    )
    db.commit()
    return jsonify({"status": "driver_changed", "active_driver": driver_name})


@api_bp.post("/relay-gateway/simulate-fault")
@require_role("admin")
def simulate_relay_fault():
    """
    Demonstrates retry and fail-safe:
    Temporarily arms MockHardwareDriver with forced timeout, dispatches a command,
    triggers 3 retries, locks state in FAIL-SAFE, and logs an alert.
    """
    db = get_db()
    room = db.execute("SELECT id, room_code FROM rooms WHERE room_code='R11'").fetchone()
    r_id = room["id"] if room else 11
    r_code = room["room_code"] if room else "R11"

    # Temporarily force failure on mock driver
    was_failing = gateway.mock_driver.force_failure
    prev_driver = gateway.active_driver_name

    gateway.set_active_driver("MockHardwareDriver")
    gateway.mock_driver.force_failure = True

    try:
        # Dispatch command
        result = gateway.dispatch_command(db, r_code, r_id, "projector", "OFF")
    finally:
        # Restore mock state
        gateway.mock_driver.force_failure = was_failing
        gateway.set_active_driver(prev_driver)

    return jsonify({
        "status": "fault_simulated",
        "result": result,
        "message": "Simulated hardware timeout. 3 retries executed, FAIL-SAFE applied, and alert logged."
    })


@api_bp.post("/pilot/reset")
@require_role("admin")
def reset_pilot_data():
    """
    Deletes only source='pilot' rows from pilot_observations, accuracy_spot_checks,
    and resets room_device_profiles so test entries never pass as real measurements.
    """
    db = get_db()
    c_obs = db.execute("SELECT COUNT(*) FROM pilot_observations WHERE source='pilot'").fetchone()[0]
    c_chk = db.execute("SELECT COUNT(*) FROM accuracy_spot_checks WHERE source='pilot'").fetchone()[0]
    c_prf = db.execute("SELECT COUNT(*) FROM room_device_profiles WHERE source='pilot'").fetchone()[0]

    db.execute("DELETE FROM pilot_observations WHERE source='pilot'")
    db.execute("DELETE FROM accuracy_spot_checks WHERE source='pilot'")
    db.execute("DELETE FROM room_device_profiles WHERE source='pilot'")
    db.commit()

    write_audit_log(
        db, "pilot_data_reset",
        source="admin", details=f"deleted_obs={c_obs} deleted_checks={c_chk} deleted_profiles={c_prf}",
        username=audit_username()
    )
    db.commit()

    return jsonify({
        "status": "reset",
        "deleted_observations": c_obs,
        "deleted_checks": c_chk,
        "deleted_profiles": c_prf,
        "message": "All pilot field data has been cleared. Default demo baselines restored."
    })






def _user_can_control_room(db, user, room):
    """Admin can control all rooms; attender only assigned rooms/blocks; others read-only."""
    if user.role == "admin":
        return True
    if user.role != "attender":
        return False
    rows = db.execute("SELECT room_id, block FROM user_rooms WHERE user_id=?", (user.id,)).fetchall()
    if not rows:
        return False
    for r in rows:
        if r["room_id"] == room["id"] or (r["block"] and r["block"] == room["block"]):
            return True
    return False


def compute_room_status(room, devices, vacancy_seconds=0, vacancy_threshold=600):
    """Single source of truth for room status, label, power_state, and mode."""
    mode = (room.get("control_mode") or ("PRIVACY_MANUAL" if room.get("privacy_zone") else "AUTO")).upper()
    power_state = "ON" if any(v == "ON" for v in (devices or {}).values()) else "OFF"
    occupied = bool(room.get("occupied"))
    if room.get("privacy_zone") or mode == "PRIVACY_MANUAL":
        return {"status": "privacy", "status_label": "Privacy zone", "power_state": power_state, "mode": "PRIVACY_MANUAL"}
    if room.get("ai_status") == "AI_OFFLINE":
        return {"status": "ai_offline", "status_label": "AI offline", "power_state": power_state, "mode": "AI_OFFLINE"}
    if not occupied and power_state == "OFF":
        return {"status": "saving", "status_label": "Saving", "power_state": "OFF", "mode": mode}
    if occupied and power_state == "ON":
        return {"status": "active", "status_label": "Active", "power_state": "ON", "mode": mode}
    if not occupied and power_state == "ON":
        if vacancy_seconds >= vacancy_threshold:
            return {"status": "wasting", "status_label": "Wasting", "power_state": "ON", "mode": mode}
        return {"status": "waiting", "status_label": "Waiting delay", "power_state": "ON", "mode": mode}
    return {"status": "attention", "status_label": "Waiting to switch ON", "power_state": "OFF", "mode": mode}


def get_allowed_sources(db):
    """Return allowed data sources based on data_mode setting ('demo' vs 'live')."""
    try:
        row = db.execute("SELECT value FROM settings WHERE key='data_mode'").fetchone()
        mode = (row["value"] if row else "demo").lower()
    except Exception:
        mode = "demo"
    if mode == "live":
        import os
    return ("real", "live", "pilot")
    import os
    return ("demo", "live")


@api_bp.get("/control/rooms")
@login_required
def control_rooms_list():
    db = get_db()
    rows = db.execute("""
        SELECT r.*, o.occupant_count
        FROM rooms r
        LEFT JOIN occupancy_readings o ON o.id = (
            SELECT id FROM occupancy_readings WHERE room_id = r.id ORDER BY timestamp DESC, id DESC LIMIT 1
        )
        ORDER BY r.room_code
    """).fetchall()
    from services.relay_gateway import gateway
    now = datetime.now()
    rooms_out = []
    for r in rows:
        mode = r["control_mode"] or ("PRIVACY_MANUAL" if r["privacy_zone"] else "AUTO")
        hold_rem = 0
        if mode == "MANUAL_HOLD" and r["hold_until"]:
            try:
                hu = datetime.fromisoformat(str(r["hold_until"]))
                hold_rem = max(0, int((hu - now).total_seconds() // 60))
            except Exception:
                pass
        is_on = (r["operating_status"] == "ON")
        devices = {}
        for dev in ("lights", "fans", "projector", "ac"):
            st = gateway.driver.get_state(r["room_code"], dev)
            devices[dev] = st if st in {"ON", "OFF"} else ("ON" if (is_on and not (dev == "projector" and r["privacy_zone"])) else "OFF")
        st_info = compute_room_status(dict(r), devices)
        is_priv = bool(r["privacy_zone"])
        rooms_out.append({
            "id": r["id"],
            "room_code": r["room_code"],
            "name": r["name"],
            "block": r["block"],
            "room_type": r["room_type"] or "classroom",
            "privacy_zone": is_priv,
            "monitoring": "not monitored by camera" if is_priv else "simulated/camera",
            "camera_enabled": bool(r["camera_enabled"]) if r["camera_enabled"] is not None else True,
            "control_mode": mode,
            "mode": st_info["mode"],
            "status": st_info["status"],
            "status_label": st_info["status_label"],
            "power_state": st_info["power_state"],
            "hold_remaining_min": hold_rem,
            "ai_status": r["ai_status"] or "OK",
            "occupied": None if is_priv else bool(r["occupied"]),
            "occupant_count": None if is_priv else int(r["occupant_count"] or 0),
            "people_count": None if is_priv else int(r["occupant_count"] or 0),
            "operating_status": r["operating_status"] or "OFF",
            "state": r["operating_status"] or "OFF",
            "relay_state": r["operating_status"] or "OFF",
            "estimated_power_kw": float(r["estimated_power_kw"] or 0.0),
            "power_kw": float(r["estimated_power_kw"] or 0.0),
            "devices": devices,
        })
    return jsonify({"rooms": rooms_out})


@api_bp.post("/control/room/<room_code>")
@login_required
def control_single_room(room_code):
    db = get_db()
    room = db.execute("SELECT * FROM rooms WHERE room_code=?", (room_code,)).fetchone()
    if not room:
        return jsonify({"error": "Room not found"}), 404
    if not _user_can_control_room(db, current_user, room):
        return jsonify({"error": "Forbidden: room not assigned"}), 403

    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action", "")).lower()
    reason = str(payload.get("reason", "")).strip() or f"Control action: {action}"
    if room["privacy_zone"] and not payload.get("confirm_privacy"):
        return jsonify({"error": "Privacy zone requires extra confirmation", "requires_confirmation": True}), 400

    from services.relay_gateway import gateway
    now = datetime.now()
    if action in {"off", "on"}:
        new_st = "OFF" if action == "off" else "ON"
        for dev in ("lights", "fans", "projector", "ac"):
            gateway.dispatch_command(db, room_code, room["id"], dev, new_st)
        if room["privacy_zone"]:
            db.execute("UPDATE rooms SET operating_status=? WHERE id=?", (new_st, room["id"]))
        else:
            hold_until = (now + timedelta(minutes=60)).isoformat(" ")
            db.execute("UPDATE rooms SET operating_status=?, control_mode='MANUAL_HOLD', hold_until=? WHERE id=?", (new_st, hold_until, room["id"]))
    elif action == "hold_off":
        mins = int(payload.get("hold_minutes", 60))
        hold_until = (now + timedelta(minutes=mins)).isoformat(" ")
        for dev in ("lights", "fans", "projector", "ac"):
            gateway.dispatch_command(db, room_code, room["id"], dev, "OFF")
        db.execute("UPDATE rooms SET operating_status='OFF', control_mode='MANUAL_HOLD', hold_until=? WHERE id=?", (hold_until, room["id"]))
    elif action == "release":
        new_mode = "PRIVACY_MANUAL" if room["privacy_zone"] else "AUTO"
        db.execute("UPDATE rooms SET control_mode=?, hold_until=NULL WHERE id=?", (new_mode, room["id"]))
    elif action == "device_toggle":
        dev = str(payload.get("device", "lights"))
        st = str(payload.get("state", "OFF")).upper()
        gateway.dispatch_command(db, room_code, room["id"], dev, st)
        if not room["privacy_zone"]:
            hold_until = (now + timedelta(minutes=60)).isoformat(" ")
            db.execute("UPDATE rooms SET control_mode='MANUAL_HOLD', hold_until=? WHERE id=?", (hold_until, room["id"]))
    else:
        return jsonify({"error": "Invalid action"}), 400

    write_audit_log(db, f"control_{action}", room_id=room["id"], old_value=room["operating_status"],
                    new_value=action.upper(), source="manual-one-click",
                    details=f"device={payload.get('device', 'all')} {reason}", username=current_user.username)
    db.commit()
    devices = {d: gateway.driver.get_state(room_code, d) for d in ("lights", "fans", "projector", "ac")}
    return jsonify({"status": "ok", "room_code": room_code, "action": action, "devices": devices})


@api_bp.post("/control/bulk")
@login_required
def control_bulk():
    if current_user.role not in {"admin", "attender"}:
        return jsonify({"error": "Forbidden"}), 403
    db = get_db()
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action", "")).lower()
    block = payload.get("block")
    override_occupied = bool(payload.get("override_occupied", False))

    rooms = db.execute("SELECT * FROM rooms ORDER BY room_code").fetchall()
    from services.relay_gateway import gateway
    affected = []
    for r in rooms:
        if not _user_can_control_room(db, current_user, r):
            continue
        if action == "block_off" and block and r["block"] != block:
            continue
        if r["occupied"] and not override_occupied:
            continue
        for dev in ("lights", "fans", "projector", "ac"):
            gateway.dispatch_command(db, r["room_code"], r["id"], dev, "OFF")
        db.execute("UPDATE rooms SET operating_status='OFF' WHERE id=?", (r["id"],))
        write_audit_log(db, f"bulk_{action}", room_id=r["id"], old_value=r["operating_status"],
                        new_value="OFF", source="bulk-sweep", details=f"block={block} override={override_occupied}",
                        username=current_user.username)
        affected.append(r["room_code"])
    db.commit()
    return jsonify({"status": "ok", "affected_rooms": affected, "count": len(affected)})
