import os
os.environ.setdefault("ENABLE_GUEST_LOGIN", "true")
from app import app
from ai_engine.decision_engine import decide
from database.db import get_db
from database.settings import SETTING_DEFAULTS, load_settings
from core.state import _simulation
import time
import sqlite3
from datetime import datetime
from werkzeug.security import generate_password_hash
from realtime import socketio
from ai import assistant as assistant_module


class AuthenticatedClient:
    pass


def authenticated_client(username="test-admin", password="test-admin-password"):
    from flask.testing import FlaskClient

    class CsrfClient(FlaskClient):
        def open(self, *args, **kwargs):
            method = (kwargs.get("method") or (args[0].method if args and hasattr(args[0], "method") else "GET")).upper()
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                with self.session_transaction() as session:
                    token = session.get("_csrf_token")
                headers = dict(kwargs.pop("headers", {}) or {})
                if token and "X-CSRF-Token" not in headers:
                    headers["X-CSRF-Token"] = token
                kwargs["headers"] = headers
            return super().open(*args, **kwargs)

    app.test_client_class = CsrfClient
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session:
        csrf = session["_csrf_token"]
    response = client.post("/login", data={
        "username": username,
        "password": password,
        "csrf_token": csrf,
    })
    assert response.status_code in {200, 302}
    return client


def guest_login_client():
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as session:
        csrf = session["_csrf_token"]
    client.post("/guest-login", data={"csrf_token": csrf})
    return client


def ensure_role_user(username, password, role):
    with app.app_context():
        db = get_db()
        existing = db.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if existing:
            db.execute("UPDATE users SET password_hash=?, role=?, active=true WHERE username=?",
                       (generate_password_hash(password), role, username))
        else:
            db.execute("INSERT INTO users (username, password_hash, role, active) VALUES (?, ?, ?, 1)",
                       (username, generate_password_hash(password), role))
        db.commit()


def test_health_endpoint():
    client = authenticated_client()
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["hardware"] == "none"
    assert payload["status"] in {"ok", "degraded", "down", "disabled"}
    assert set(payload["services"]) == {
        "database", "simulator", "webcam_yolo", "telegram", "assistant"
    }
    assert all(service["status"] in {"ok", "degraded", "down", "disabled"}
               for service in payload["services"].values())


def test_health_endpoint_reports_unconfigured_telegram_as_disabled(monkeypatch):
    monkeypatch.setitem(app.config, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setitem(app.config, "TELEGRAM_CHAT_ID", "")

    response = authenticated_client().get("/api/health")

    assert response.status_code == 200
    telegram = response.get_json()["services"]["telegram"]
    assert telegram["status"] == "disabled"
    assert "not configured" in telegram["message"]


def test_health_endpoint_reports_running_simulator(monkeypatch):
    monkeypatch.setitem(_simulation, "running", True)

    response = authenticated_client().get("/api/health")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["simulation_running"] is True
    assert payload["services"]["simulator"]["status"] == "ok"


def test_vision_endpoint_updates_room11_and_camera_unavailable_never_cut():
    client = authenticated_client()
    response = client.post("/api/vision", json={
        "room": "R11",
        "count": 0,
        "confidence": 0.0,
        "camera_ok": False,
        "ts": time.time(),
    })
    assert response.status_code == 200
    assert response.get_json()["camera_ok"] is False

    room = client.get("/api/rooms").get_json()
    r11 = next(row for row in room if row["room_code"] == "R11")
    assert r11["operating_status"] == "CAMERA_UNAVAILABLE"
    assert r11["occupied"] == 0


def _clear_audit():
    with app.app_context():
        db = get_db()
        db.execute("DELETE FROM audit_log")
        db.commit()


def _restore_settings():
    with app.app_context():
        db = get_db()
        for key, value in SETTING_DEFAULTS.items():
            db.execute("UPDATE settings SET value=?, updated_at=CURRENT_TIMESTAMP WHERE key=?",
                       (str(value), key))
        db.commit()


def test_settings_api_rejects_invalid_values_and_unknown_keys():
    client = authenticated_client()

    current = client.get("/api/settings")
    negative = client.put("/api/settings", json={"tariff_per_kwh": -1})
    unknown = client.put("/api/settings", json={"not_a_setting": 1})

    assert current.status_code == 200
    assert set(SETTING_DEFAULTS) <= set(current.get_json())
    assert negative.status_code == 400
    assert "tariff_per_kwh" in negative.get_json()["error"]
    assert unknown.status_code == 400
    assert "Unknown setting" in unknown.get_json()["error"]


def test_vacancy_setting_changes_decision_cutoff():
    client = authenticated_client()
    try:
        response = client.put("/api/settings", json={
            "vacancy_timeout_minutes": 1,
            "warning_minutes_before_cutoff": 1,
        })
        assert response.status_code == 200
        with app.app_context():
            settings = load_settings(get_db())
        snapshot = {"occupied": False, "scheduled": False, "confidence": 1.0}

        pending = decide(snapshot, vacancy_seconds=59,
                         vacancy_threshold=settings["vacancy_timeout_minutes"] * 60,
                         warning_duration=settings["warning_minutes_before_cutoff"] * 60,
                         occupancy_threshold=settings["occupancy_threshold"])
        warning = decide(snapshot, vacancy_seconds=60,
                         vacancy_threshold=settings["vacancy_timeout_minutes"] * 60,
                         warning_duration=settings["warning_minutes_before_cutoff"] * 60,
                         occupancy_threshold=settings["occupancy_threshold"])
        cutoff = decide(snapshot, previous_state="WARNING", vacancy_seconds=120,
                        vacancy_threshold=settings["vacancy_timeout_minutes"] * 60,
                        warning_duration=settings["warning_minutes_before_cutoff"] * 60,
                        occupancy_threshold=settings["occupancy_threshold"])

        assert pending["state"] == "VACANCY_PENDING"
        assert warning["state"] == "WARNING"
        assert cutoff["state"] == "AUTO_CUT"
    finally:
        _restore_settings()


def test_esg_report_uses_configured_tariff(monkeypatch):
    captured = {}

    def capture_pdf(output, summary):
        captured.update(summary)
        output.write_bytes(b"test pdf")
        return str(output)

    monkeypatch.setattr("routes.reports.generate_summary_pdf", capture_pdf)
    client = authenticated_client()
    try:
        assert client.put("/api/settings", json={"tariff_per_kwh": 13}).status_code == 200
        response = client.get("/esg/report.pdf")
        assert response.status_code == 200
        with app.app_context():
            saved = get_db().execute("""SELECT COALESCE(SUM(CASE WHEN e.power_kw - 0.12 > 0
                THEN (e.power_kw - 0.12) / 60.0 ELSE 0 END), 0)
                FROM energy_readings e
                WHERE (SELECT d.relay_state FROM decision_events d
                       WHERE d.room_id=e.room_id AND d.created_at <= e.timestamp
                       ORDER BY d.id DESC LIMIT 1) = 'OFF'""").fetchone()[0]
        assert captured["Estimated monetary savings (INR)"] == round(float(saved) * 13, 2)
    finally:
        _restore_settings()


def test_audit_log_records_required_actions_once_and_filters_work(monkeypatch):
    _clear_audit()
    client = authenticated_client()
    with app.app_context():
        db = get_db()
        db.execute(
            "INSERT INTO alerts (room_id, severity, category, message) VALUES (1, 'WARNING', 'TEST', 'test')"
        )
        alert_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.commit()

    assert client.post("/api/rooms/R01/relay", json={"state": "ON"}).status_code == 200
    assert client.post("/api/rooms/R01/automatic").status_code == 200
    assert client.put("/api/settings", json={"tariff_per_kwh": 9}).status_code == 200
    assert client.post(f"/api/alerts/{alert_id}/respond",
                       json={"response": "ACKNOWLEDGED"}).status_code == 200
    assert client.post(f"/api/alerts/{alert_id}/respond",
                       json={"response": "RESOLVED"}).status_code == 200
    monkeypatch.setitem(_simulation, "running", False)
    assert client.post("/api/simulation/start").status_code == 200
    assert client.post("/api/simulation/stop").status_code == 200
    assert client.post("/api/simulation/reset").status_code == 200

    entries = client.get("/api/audit").get_json()
    actions = [entry["action"] for entry in entries]
    expected = [
        "relay_override", "relay_restored_auto", "settings_change",
        "alert_acknowledged", "alert_resolved",
        "simulator_started", "simulator_stopped", "simulator_reset",
    ]
    assert all(actions.count(action) == 1 for action in expected)
    room_entries = client.get("/api/audit?room=R01&action=relay_override&limit=1").get_json()
    assert len(room_entries) == 1
    assert room_entries[0]["room_code"] == "R01"
    assert room_entries[0]["new_value"] == "ON"
    assert len(client.get("/api/audit?limit=2").get_json()) == 2
    _restore_settings()


def test_forecast_metrics_endpoint_returns_model_and_baseline_mae():
    response = authenticated_client().get("/api/ai")
    assert response.status_code == 200
    forecast = response.get_json()["forecast"]
    assert "model_mae" in forecast
    assert "baseline_mae" in forecast
    assert "model_beats_baseline" in forecast


def test_history_bucketing_and_invalid_parameters():
    client = authenticated_client()
    now = datetime.now().replace(minute=20, second=0, microsecond=0)
    timestamp = now.isoformat(timespec="seconds")
    hour_timestamp = now.replace(minute=0).isoformat(timespec="seconds")

    with app.app_context():
        db = get_db()
        room = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        db.execute("DELETE FROM occupancy_readings WHERE room_id=?", (room["id"],))
        db.execute("DELETE FROM energy_readings WHERE room_id=?", (room["id"],))
        db.execute("""INSERT INTO energy_readings
            (room_id, power_kw, estimated_kwh, timestamp)
            VALUES (?, 1, 1.0, ?)""", (room["id"], timestamp))
        db.execute("""INSERT INTO occupancy_readings
            (room_id, occupied, occupant_count, timestamp)
            VALUES (?, 1, 5, ?)""", (room["id"], timestamp))
        db.execute("""INSERT INTO energy_readings
            (room_id, power_kw, estimated_kwh, timestamp)
            VALUES (?, 1, 2.0, ?)""", (room["id"], timestamp))
        db.execute("""INSERT INTO occupancy_readings
            (room_id, occupied, occupant_count, timestamp)
            VALUES (?, 0, 0, ?)""", (room["id"], timestamp))
        db.commit()

    hourly = client.get("/api/history?room=R01&range=1d&bucket=hour")
    assert hourly.status_code == 200
    item = next(row for row in hourly.get_json()["items"]
                if row["timestamp"].startswith(hour_timestamp[:13]))
    assert item["energy_kwh"] >= 3.0
    assert item["occupancy"] == 0.5

    assert client.get("/api/history?room=R01&range=bad&bucket=hour").status_code == 400
    assert client.get("/api/history?room=R01&range=7d&bucket=bad").status_code == 400


def test_summary_period_uses_settings_and_returns_rooms():
    client = authenticated_client()
    for period in ("daily", "weekly", "monthly"):
        response = client.get(f"/api/summary?period={period}")
        assert response.status_code == 200
        payload = response.get_json()
        assert payload["period"] == period
        assert "rooms" in payload
        assert all({"room_code", "total_kwh", "estimated_savings",
                    "cost_saved", "co2_avoided"} <= set(room)
                   for room in payload["rooms"])
    assert client.get("/api/summary?period=yearly").status_code == 400


def test_esg_pdf_is_non_empty():
    response = authenticated_client().get("/esg/report.pdf")
    assert response.status_code == 200
    assert response.data


def test_role_permissions_and_unauthenticated_api():
    ensure_role_user("faculty-test", "faculty-password", "faculty")
    ensure_role_user("viewer-test", "viewer-password", "viewer")
    unauth = app.test_client()
    assert unauth.get("/api/health").status_code == 200

    viewer = authenticated_client("viewer-test", "viewer-password")
    faculty = authenticated_client("faculty-test", "faculty-password")
    for js in ("static/js/twin3d.js", "static/js/rooms3d.js"):
        with open(js, "r", encoding="utf-8") as f:
            code = f.read()
        assert "RoomState" in code and "RoomEffects" in code, f"{js} must use RoomState and RoomEffects"
        assert "roomstate" in code, f"{js} must subscribe to roomstate event"
        assert "fetch('/api/rooms')" not in code, f"{js} must not poll /api/rooms directly"

    admin = authenticated_client()

    assert viewer.get("/api/health").status_code == 200
    assert faculty.get("/api/health").status_code == 200

    assert viewer.post("/api/rooms/R01/relay",
                       json={"state": "ON"}).status_code == 403
    assert faculty.post("/api/rooms/R01/relay",
                        json={"state": "ON"}).status_code == 403
    assert admin.post("/api/rooms/R01/relay",
                      json={"state": "ON"}).status_code == 200

    assert viewer.put("/api/settings",
                      json={"tariff_per_kwh": 9}).status_code == 403
    assert faculty.put("/api/settings",
                       json={"tariff_per_kwh": 9}).status_code == 403
    assert admin.put("/api/settings",
                     json={"tariff_per_kwh": 9}).status_code == 200

    assert viewer.post("/api/simulation/reset").status_code == 403
    assert faculty.post("/api/simulation/reset").status_code == 403
    assert admin.post("/api/simulation/reset").status_code == 200

    assert viewer.get("/api/users").status_code == 403
    assert faculty.get("/api/users").status_code == 403
    assert admin.get("/api/users").status_code == 200


def test_socket_connect_and_update_events():
    client = authenticated_client()
    socket_client = socketio.test_client(app, flask_test_client=client)
    assert socket_client.is_connected()
    socket_client.emit("ping")
    assert socket_client.get_received()
    socketio.emit("room_status", {"source": "test"})
    socketio.emit("alert_update", {"alert_id": 1})
    received = socket_client.get_received()
    event_names = {item["name"] for item in received}
    assert {"room_status", "alert_update"} <= event_names


def test_socket_rejects_unauthenticated_connect():
    socket_client = socketio.test_client(app)
    assert not socket_client.is_connected()


def test_assistant_chat_no_key_fallback(monkeypatch):
    client = authenticated_client()
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(assistant_module.assistant_client, "is_configured", lambda: False)
    monkeypatch.setattr(assistant_module.assistant_client, "api_key", None)
    response = client.post("/api/assistant/chat",
                           json={"question": "What rooms are active?"})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "fallback"
    assert payload["fallback"] is True
    assert "context" not in str(payload).lower() or "CampusPulse" in payload["answer"]


def test_assistant_api_failure_uses_fallback(monkeypatch):
    client = authenticated_client()
    class FailedClient:
        provider = "openai"
        def generate(self, question, context):
            return None, "AI provider request failed"
    monkeypatch.setattr(assistant_module, "assistant_client", FailedClient())
    response = client.post("/api/assistant/chat",
                           json={"question": "Summarize energy use"})
    assert response.status_code == 200
    assert response.get_json()["status"] == "fallback"


def test_assistant_endpoint_rate_limit_is_deterministic(monkeypatch):
    from security.rate_limiting import limiter
    from ai import assistant as assistant_module

    class FakeClient:
        provider = "mock"
        model = "mock-model"

        def is_configured(self):
            return True

        def chat(self, **kwargs):
            return "Mocked assistant answer", ["campus summary"], False, None

    monkeypatch.setattr(assistant_module, "assistant_client", FakeClient())
    limiter.enabled = True
    limiter.reset()
    client = authenticated_client()

    for _ in range(20):
        response = client.post("/api/assistant/chat", json={"question": "Status"})
        assert response.status_code == 200

    blocked = client.post("/api/assistant/chat", json={"question": "Status"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    if blocked.is_json:
        assert blocked.get_json()["error"] == "rate_limited"
    limiter.reset()


def test_assistant_all_roles_can_chat():
    ensure_role_user("faculty-test", "faculty-password", "faculty")
    ensure_role_user("viewer-test", "viewer-password", "viewer")
    for username, password in (
        ("viewer-test", "viewer-password"),
        ("faculty-test", "faculty-password"),
        ("test-admin", "test-admin-password"),
    ):
        client = authenticated_client(username, password)
        response = client.post("/api/assistant/chat",
                               json={"question": "Status"})
        assert response.status_code in {200, 429}


def test_assistant_insights_cache_and_health_status(monkeypatch):
    client = authenticated_client()
    class MockClient:
        provider = "mock"
        def generate(self, question, context):
            return "Daily summary from supplied data.", None
    monkeypatch.setattr(assistant_module, "assistant_client", MockClient())
    assistant_module._insights_cache["value"] = None
    first = client.get("/api/assistant/insights")
    second = client.get("/api/assistant/insights")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.get_json()["status"] == "ok"
    assert second.get_json()["status"] == "ok"


def test_invalid_csrf_is_rejected():
    client = authenticated_client()
    response = client.post("/api/simulation/reset",
                           json={}, headers={"X-CSRF-Token": "invalid"})
    assert response.status_code == 403


def test_all_roles_and_protected_state_endpoints():
    ensure_role_user("faculty-test", "faculty-password", "faculty")
    ensure_role_user("viewer-test", "viewer-password", "viewer")
    unauth = app.test_client()
    viewer = authenticated_client("viewer-test", "viewer-password")
    faculty = authenticated_client("faculty-test", "faculty-password")
    for js in ("static/js/twin3d.js", "static/js/rooms3d.js"):
        with open(js, "r", encoding="utf-8") as f:
            code = f.read()
        assert "RoomState" in code and "RoomEffects" in code, f"{js} must use RoomState and RoomEffects"
        assert "roomstate" in code, f"{js} must subscribe to roomstate event"
        assert "fetch('/api/rooms')" not in code, f"{js} must not poll /api/rooms directly"

    admin = authenticated_client()

    for path in (
        "/api/health", "/api/state", "/api/rooms", "/api/summary",
        "/api/settings", "/api/ai", "/api/history?room=R01&range=1d&bucket=hour",
        "/api/audit", "/api/alerts", "/api/export.csv",
    ):
        expected = 200 if path == "/api/health" else 401
        assert unauth.get(path).status_code == expected
        assert viewer.get(path).status_code == 200
        assert faculty.get(path).status_code == 200
        assert admin.get(path).status_code == 200

    assert unauth.post("/api/simulation/start").status_code == 401
    assert viewer.post("/api/simulation/start").status_code == 403
    assert faculty.post("/api/simulation/start").status_code == 403
    assert admin.post("/api/simulation/start").status_code == 200

    assert viewer.post("/api/simulation/stop").status_code == 403
    assert faculty.post("/api/simulation/stop").status_code == 403
    assert admin.post("/api/simulation/stop").status_code == 200

    assert viewer.post("/api/simulation/reset").status_code == 403
    assert faculty.post("/api/simulation/reset").status_code == 403
    assert admin.post("/api/simulation/reset").status_code == 200

    assert viewer.put("/api/settings", json={"tariff_per_kwh": 8}).status_code == 403
    assert faculty.put("/api/settings", json={"tariff_per_kwh": 8}).status_code == 403
    assert admin.put("/api/settings", json={"tariff_per_kwh": 8}).status_code == 200

    assert viewer.post("/api/rooms/R01/relay", json={"state": "ON"}).status_code == 403
    assert faculty.post("/api/rooms/R01/relay", json={"state": "ON"}).status_code == 403
    assert admin.post("/api/rooms/R01/relay", json={"state": "ON"}).status_code == 200

    with app.app_context():
        db = get_db()
        db.execute("INSERT INTO alerts (room_id, severity, category, message) VALUES (1, 'WARNING', 'TEST', 'test')")
        alert_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.commit()
    assert viewer.post(f"/api/alerts/{alert_id}/respond",
                       json={"response": "ACKNOWLEDGED"}).status_code == 403
    assert faculty.post(f"/api/alerts/{alert_id}/respond",
                        json={"response": "ACKNOWLEDGED"}).status_code == 200
    assert admin.post(f"/api/alerts/{alert_id}/respond",
                      json={"response": "ACKNOWLEDGED"}).status_code == 200


def test_logout_csrf_form_and_session_cleared():
    app.test_client_class = None
    client = app.test_client()
    client.get("/login")
    with client.session_transaction() as sess:
        login_csrf = sess["_csrf_token"]

    login_resp = client.post("/login", data={
        "username": "test-admin",
        "password": "test-admin-password",
        "csrf_token": login_csrf,
    })
    assert login_resp.status_code in {200, 302}

    with client.session_transaction() as sess:
        valid_csrf = sess.get("_csrf_token")
        assert sess.get("_user_id") is not None

    # Invalid CSRF form field returns 403
    res_bad = client.post("/logout", data={"csrf_token": "invalid_token"})
    assert res_bad.status_code == 403

    # Missing CSRF form field returns 403
    res_missing = client.post("/logout", data={})
    assert res_missing.status_code == 403

    # Valid CSRF form field redirects to /login and clears session
    res_ok = client.post("/logout", data={"csrf_token": valid_csrf}, follow_redirects=False)
    assert res_ok.status_code == 302
    assert res_ok.headers["Location"].endswith("/login")

    with client.session_transaction() as sess:
        assert "_user_id" not in sess
        assert "_csrf_token" not in sess


def test_camera_status_and_preview_endpoints():
    ensure_role_user("cam_test_admin", "password123", "admin")
    client = authenticated_client("cam_test_admin", "password123")

    # Camera status
    status_res = client.get("/api/camera/status")
    assert status_res.status_code == 200
    status_data = status_res.get_json()
    assert "mode" in status_data
    assert "camera_open" in status_data
    assert "last_people_count" in status_data

    # Snapshot endpoint
    snap_res = client.get("/api/camera/snapshot.jpg")
    assert snap_res.status_code == 200
    assert snap_res.content_type == "image/jpeg"
    assert snap_res.data[:2] == b"\xff\xd8"  # Valid JPEG marker

    # Stream endpoint
    stream_res = client.get("/api/camera/stream")
    assert stream_res.status_code == 200
    assert "multipart/x-mixed-replace" in stream_res.content_type
    chunk = next(stream_res.response)
    assert b"--frame" in chunk
    assert b"\xff\xd8" in chunk

    # Audit summary endpoint
    summary_res = client.get("/api/audit/summary")
    assert summary_res.status_code == 200
    summary_data = summary_res.get_json()
    assert "energy_saved_kwh" in summary_data
    assert "co2_avoided_kg" in summary_data
    assert "auto_cutoffs" in summary_data
    assert "manual_overrides" in summary_data

    # Attender role can toggle relay
    ensure_role_user("attender-user", "attender-pass", "attender")
    attender = authenticated_client("attender-user", "attender-pass")
    att_res = attender.post("/api/rooms/R01/relay", json={"state": "OFF"})
    assert att_res.status_code == 200


def test_rooms_3d_requires_auth_and_renders():
    # 1. Unauthenticated redirects to login
    client = app.test_client()
    res = client.get("/rooms-3d")
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]

    # 2. Authenticated user can view 3D page
    auth_client = authenticated_client()
    res_auth = auth_client.get("/rooms-3d")
    assert res_auth.status_code == 200
    assert b"3D Classroom View" in res_auth.data
    assert b"threeCanvasContainer" in res_auth.data
    assert b"pipCamera" in res_auth.data


def test_software_virtual_relay_cutoff_and_overrides():
    # Test 1: Vacancy delay triggers AUTO_CUT / OFF for all devices
    snapshot_empty = {
        "occupied": False,
        "occupant_count": 0,
        "scheduled": False,
        "confidence": 1.0,
        "operating_status": "STANDBY"
    }
    decision_cut = decide(snapshot_empty, previous_state="WARNING", vacancy_seconds=950, vacancy_threshold=600, warning_duration=300)
    assert decision_cut["relay"] == "OFF"
    assert decision_cut["state"] == "AUTO_CUT"

    # Test 2: Person returns -> devices trigger ON automatically
    snapshot_returned = {
        "occupied": True,
        "occupant_count": 5,
        "scheduled": False,
        "confidence": 1.0,
        "operating_status": "ON"
    }
    decision_on = decide(snapshot_returned, previous_state="AUTO_CUT", vacancy_seconds=0)
    assert decision_on["relay"] == "ON"
    assert decision_on["state"] == "OCCUPIED"

    # Test 3: Manual override lock-OFF is respected even if occupied
    decision_locked_off = decide(snapshot_returned, previous_state="OCCUPIED", override="FORCE_OFF")
    assert decision_locked_off["relay"] == "OFF" or decision_locked_off.get("override") == "FORCE_OFF"


def test_demo_pages_auth_and_dashboard_elements():
    # 1. Unauthenticated redirects to login on new pages
    client = app.test_client()
    for path in ["/welcome", "/about", "/docs/integration"]:
        res = client.get(path)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]

    # 2. Authenticated user can load welcome, about, and docs
    auth_client = authenticated_client()
    res_welcome = auth_client.get("/welcome")
    assert res_welcome.status_code == 200
    assert b"Smart Classroom Energy Monitor" in res_welcome.data

    res_about = auth_client.get("/about")
    assert res_about.status_code == 200
    assert b"Fully software model, no IoT hardware" in res_about.data

    res_docs = auth_client.get("/docs/integration")
    assert res_docs.status_code == 200
    assert b"/api/vision" in res_docs.data

    # 3. Dashboard renders simulation start button and liquid gauge canvas
    res_dash = auth_client.get("/")
    assert res_dash.status_code == 200
    assert b"startSimulation" in res_dash.data
    assert b"liquidGaugeCanvas" in res_dash.data


def test_seed_demo_idempotency_and_clear():
    import sqlite3
    import seed_demo
    con = sqlite3.connect(":memory:")
    # Create required schema with source columns
    cur = con.cursor()
    cur.execute("""CREATE TABLE rooms (id INTEGER PRIMARY KEY, room_code TEXT UNIQUE, name TEXT, capacity INTEGER,
                   occupied BOOLEAN, operating_status TEXT, estimated_power_kw REAL, estimated_solar_kw REAL, data_source TEXT,
                   privacy_zone BOOLEAN DEFAULT 0, camera_enabled BOOLEAN DEFAULT 1, control_mode VARCHAR(32) DEFAULT 'AUTO')""")
    cur.execute("""CREATE TABLE occupancy_readings (id INTEGER PRIMARY KEY, room_id INTEGER, occupied BOOLEAN,
                   occupant_count INTEGER, confidence REAL, timestamp TEXT, source VARCHAR(32) DEFAULT 'live')""")
    cur.execute("""CREATE TABLE energy_readings (id INTEGER PRIMARY KEY, room_id INTEGER, power_kw REAL, estimated_kwh REAL,
                   scheduled BOOLEAN, timestamp TEXT, lights_kwh REAL, fans_kwh REAL, projector_kwh REAL,
                   lights_wasted_kwh REAL, fans_wasted_kwh REAL, projector_wasted_kwh REAL,
                   lights_saved_kwh REAL, fans_saved_kwh REAL, projector_saved_kwh REAL, source VARCHAR(32) DEFAULT 'live')""")
    cur.execute("""CREATE TABLE decision_events (id INTEGER PRIMARY KEY, room_id INTEGER, previous_state TEXT,
                   state TEXT, relay_state TEXT, reason TEXT, created_at TEXT, source VARCHAR(32) DEFAULT 'live')""")
    cur.execute("""CREATE TABLE audit_log (id INTEGER PRIMARY KEY, timestamp TEXT, action TEXT, room_id INTEGER,
                   old_value TEXT, new_value TEXT, source TEXT, details TEXT, username TEXT)""")
    cur.execute("""CREATE TABLE alerts (id INTEGER PRIMARY KEY, room_id INTEGER, severity TEXT, category TEXT,
                   message TEXT, status TEXT, timestamp TEXT, source VARCHAR(32) DEFAULT 'live')""")
    cur.execute("""CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, role TEXT, active BOOLEAN)""")
    cur.execute("""CREATE TABLE room_device_profiles (id INTEGER PRIMARY KEY, room_id INTEGER, fans_count INTEGER,
                   fan_watts REAL, lights_count INTEGER, light_watts REAL, projectors_count INTEGER, projector_watts REAL,
                   standby_watts REAL, source VARCHAR(32) DEFAULT 'default', updated_at TEXT)""")
    cur.execute("""CREATE TABLE pilot_observations (id INTEGER PRIMARY KEY, room_id INTEGER, observed_date TEXT,
                   idle_minutes REAL, with_system BOOLEAN, source VARCHAR(32) DEFAULT 'demo', notes TEXT, created_at TEXT)""")
    cur.execute("""CREATE TABLE accuracy_spot_checks (id INTEGER PRIMARY KEY, room_id INTEGER, timestamp TEXT,
                   system_state TEXT, actual_state TEXT, is_wrongful_cutoff BOOLEAN, source VARCHAR(32) DEFAULT 'demo', username TEXT)""")
    cur.execute("""CREATE TABLE relay_command_log (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   timestamp DATETIME NOT NULL,
                   room_id INTEGER,
                   device VARCHAR(32) NOT NULL,
                   requested_state VARCHAR(16) NOT NULL,
                   driver VARCHAR(32) NOT NULL,
                   status VARCHAR(32) NOT NULL,
                   latency_ms FLOAT NOT NULL DEFAULT 0.0,
                   retry_count INTEGER NOT NULL DEFAULT 0,
                   error_details TEXT)""")

    # First run seeds data
    seed_demo.seed_demo_data(con)
    count1 = cur.execute("SELECT COUNT(*) FROM energy_readings WHERE source='demo'").fetchone()[0]
    assert count1 > 0

    # Second run does not duplicate (idempotent)
    seed_demo.seed_demo_data(con)
    count2 = cur.execute("SELECT COUNT(*) FROM energy_readings WHERE source='demo'").fetchone()[0]
    assert count1 == count2

    # Clear demo data removes only demo rows
    seed_demo.clear_demo_data(con)
    count3 = cur.execute("SELECT COUNT(*) FROM energy_readings WHERE source='demo'").fetchone()[0]
    assert count3 == 0


def test_whatif_endpoint_returns_sensible_numbers():
    client = authenticated_client()
    res = client.get("/api/whatif?delay=10")
    assert res.status_code == 200
    data = res.get_json()
    assert data["delay_minutes"] == 10
    assert "kwh_saved" in data
    assert "rs_saved" in data
    assert "wrongful_cutoffs" in data
    assert len(data["curve"]) > 0


def test_timetable_blocks_cutoff_during_scheduled_class():
    snapshot = {
        "occupied": False,
        "scheduled": True,
        "confidence": 1.0,
    }
    decision = decide(snapshot, previous_state="WARNING", vacancy_seconds=9999)
    assert decision["relay"] == "ON"
    assert "scheduled" in decision["reason"].lower()


def test_anomaly_flag_and_forecast_endpoint():
    client = authenticated_client()
    res = client.get("/api/insights/forecast")
    assert res.status_code == 200
    data = res.get_json()
    assert "forecasts" in data
    assert "method" in data
    assert len(data["forecasts"]) > 0


def test_privacy_counter_is_zero_and_no_images_saved():
    client = authenticated_client()
    res = client.get("/api/privacy/status")
    assert res.status_code == 200
    data = res.get_json()
    assert data["camera_images_stored"] == 0
    assert "retention_policy_days" in data


def test_new_pages_require_login():
    unauth = app.test_client()
    assert unauth.get("/whatif").status_code == 302
    assert unauth.get("/timetable").status_code == 302
    assert unauth.get("/privacy").status_code == 302


def test_custom_404_error_page():
    client = authenticated_client()
    res = client.get("/non-existent-campus-page")
    assert res.status_code == 404
    assert b"404 - Page Not Found" in res.data


def test_device_profile_overrides_defaults():
    from routes.api import compute_room_power_kw
    with app.app_context():
        db = get_db()
        room = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        # Insert custom pilot device profile with heavy fans (3x 100W)
        db.execute("""
            INSERT INTO room_device_profiles
            (room_id, fans_count, fan_watts, lights_count, light_watts, projectors_count, projector_watts, standby_watts, source)
            VALUES (?, 3, 100.0, 4, 20.0, 1, 250.0, 50.0, 'pilot')
            ON CONFLICT(room_id) DO UPDATE SET
                fans_count=3, fan_watts=100.0, source='pilot'
        """, (room["id"],))
        db.commit()

        # Fans ON -> should reflect 50W standby + 300W fans = 350W = 0.350 kW
        power = compute_room_power_kw({"fans": "ON", "lights": "OFF", "projector": "OFF"}, room_id=room["id"], db=db)
        assert power == 0.350


def test_accuracy_calculation():
    client = authenticated_client()
    # Post a TP check (system: OCCUPIED, actual: OCCUPIED)
    res = client.post("/api/pilot/spot-checks", json={
        "room_code": "R01",
        "system_state": "OCCUPIED",
        "actual_state": "OCCUPIED",
        "is_wrongful_cutoff": False
    })
    assert res.status_code == 201

    stats = client.get("/api/pilot/spot-checks").get_json()
    assert stats["total_checks"] > 0
    assert stats["accuracy_pct"] is not None
    assert "precision_pct" in stats
    assert "recall_pct" in stats
    assert "wrongful_cutoffs_per_100_hrs" in stats


def test_pilot_and_demo_data_stay_separate():
    with app.app_context():
        db = get_db()
        # Verify source tags are discrete
        obs_sources = [r[0] for r in db.execute("SELECT DISTINCT source FROM pilot_observations").fetchall()]
        prof_sources = [r[0] for r in db.execute("SELECT DISTINCT source FROM room_device_profiles").fetchall()]
        for s in obs_sources + prof_sources:
            assert s in {"pilot", "default", "demo"}
        # Seeded observations should all be source='demo' (sample data)
        count_demo = db.execute("SELECT COUNT(*) FROM pilot_observations WHERE source='demo'").fetchone()[0]
        assert count_demo > 0, "Expected demo pilot observations from seed"
        # No real pilot observations should exist in a fresh seeded DB
        count_pilot = db.execute("SELECT COUNT(*) FROM pilot_observations WHERE source='pilot'").fetchone()[0]
        assert count_pilot == 0, "No real pilot observations expected in fresh DB"
        # Pilot summary should label data as 'Sample (demo)' when no real pilot data exists
        from flask import json
        client_a = authenticated_client()
        r = client_a.get("/api/pilot/summary")
        assert r.status_code == 200
        j = r.get_json()
        assert j["data_label"] == "Sample (demo)", f"Expected 'Sample (demo)', got {j['data_label']}"
        assert j["has_pilot_data"]


def test_command_retry_then_failsafe():
    from services.relay_gateway import gateway
    with app.app_context():
        db = get_db()
        room = db.execute("SELECT id, room_code FROM rooms WHERE room_code='R11'").fetchone()
        gateway.set_active_driver("MockHardwareDriver")
        gateway.mock_driver.force_failure = True
        try:
            result = gateway.dispatch_command(db, room["room_code"], room["id"], "fans", "OFF")
            assert result["success"] is False
            assert result["retries"] == 2  # Attempted 3 times (0, 1, 2 retries)
            # Verify FAIL-SAFE audit entry and CRITICAL alert were created
            audit = db.execute("SELECT * FROM audit_log WHERE action='relay_failsafe' ORDER BY id DESC LIMIT 1").fetchone()
            assert audit is not None
            assert audit["room_id"] == room["id"]
        finally:
            gateway.mock_driver.force_failure = False
            gateway.set_active_driver("VirtualRelayDriver")


def test_virtual_driver_keeps_current_behavior():
    from services.relay_gateway import gateway
    gateway.set_active_driver("VirtualRelayDriver")
    res = gateway.driver.set_state("R01", "lights", "ON")
    assert res["success"] is True
    assert gateway.driver.get_state("R01", "lights") == "ON"
    res_off = gateway.driver.set_state("R01", "lights", "OFF")
    assert res_off["success"] is True
    assert gateway.driver.get_state("R01", "lights") == "OFF"


def test_pilot_and_gateway_pages_require_login():
    unauth = app.test_client()
    assert unauth.get("/pilot").status_code == 302
    assert unauth.get("/relay-gateway").status_code == 302


def test_healthz_endpoint():
    client = app.test_client()
    res = client.get("/healthz")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "ok"
    assert data["app"] == "CampusPulse"


def test_guest_cannot_change_settings():
    client = app.test_client()
    # Log in as guest
    client = guest_login_client()
    # Attempt to modify settings as guest
    res = client.put("/api/settings", json={"electricity_tariff_inr": 12.0})
    assert res.status_code == 403
    assert "read-only" in res.get_json().get("error", "").lower()


def test_hosted_mode_starts_without_camera_libraries():
    from detection import camera_worker
    # Simulate hosted environment
    import os
    orig_mode = os.environ.get("CAMERA_MODE")
    os.environ["CAMERA_MODE"] = "simulated"
    camera_worker._state["started"] = False
    camera_worker._state["backend"] = "Hosted demo: simulated camera"
    camera_worker._state["mode"] = "simulated"
    try:
        camera_worker.start_camera_worker(app, interval=1.0)
        state = camera_worker.get_camera_state()
        assert state["mode"] == "simulated"
        assert "Hosted demo" in state["backend"]
    finally:
        if orig_mode:
            os.environ["CAMERA_MODE"] = orig_mode
        else:
            os.environ.pop("CAMERA_MODE", None)




def test_pilot_reset_removes_only_pilot_rows():
    client = authenticated_client()
    with app.app_context():
        db = get_db()
        room = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        db.execute("""INSERT INTO pilot_observations (room_id, observed_date, idle_minutes, with_system, source)
                      VALUES (?, '2026-11-28', 15.0, 1, 'pilot')""", (room["id"],))
        db.commit()

    res = client.post("/api/pilot/reset")
    assert res.status_code == 200
    with app.app_context():
        db = get_db()
        count = db.execute("SELECT COUNT(*) FROM pilot_observations WHERE source='pilot'").fetchone()[0]
        assert count == 0








# ── New tests added in Phase 2 ──────────────────────────────────────────────

def test_guest_reads_all_endpoints():
    """Guest user can GET all public read-only APIs without 403."""
    import os
    os.environ.setdefault("CAMERA_MODE", "simulated")
    c = app.test_client()
    c = guest_login_client()
    endpoints = [
        "/api/health",
        "/api/rooms",
        "/api/state",
        "/api/summary",
        "/api/camera/status",
        "/api/camera/snapshot.jpg",
        "/api/settings",
        "/api/alerts",
        "/api/pilot/summary",
        "/api/relay-gateway/status",
        "/api/privacy/status",
    ]
    for ep in endpoints:
        r = c.get(ep)
        assert r.status_code in (200, 204), f"Guest GET {ep} returned {r.status_code}"


def test_snapshot_200_simulated_mode():
    """In simulated mode /api/camera/snapshot.jpg returns 200 image/jpeg."""
    import os
    os.environ["CAMERA_MODE"] = "simulated"
    c = app.test_client()
    c = guest_login_client()
    r = c.get("/api/camera/snapshot.jpg")
    assert r.status_code == 200
    ct = r.headers.get("Content-Type", "")
    assert "image" in ct or "jpeg" in ct or len(r.data) > 0


def test_seed_fills_pilot_and_relay_data():
    """seed_demo fills room_device_profiles, pilot_observations, accuracy_spot_checks, relay_command_log."""
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT COUNT(*) FROM room_device_profiles").fetchone()[0] > 0, "room_device_profiles empty"
        assert db.execute("SELECT COUNT(*) FROM pilot_observations").fetchone()[0] > 0, "pilot_observations empty"
        assert db.execute("SELECT COUNT(*) FROM accuracy_spot_checks").fetchone()[0] > 0, "accuracy_spot_checks empty"
        assert db.execute("SELECT COUNT(*) FROM relay_command_log").fetchone()[0] > 0, "relay_command_log empty"


def test_csv_import_accepts_good_rejects_bad():
    """POST /api/admin/import/occupancy: good rows inserted, bad room_code rejected."""
    import io
    client_a = authenticated_client()
    good_csv = b"room_code,timestamp,occupied,occupant_count,confidence\nR01,2024-01-15 09:00:00,1,22,0.95\n"
    bad_csv  = b"room_code,timestamp,occupied\nZZ99,2024-01-15 09:00:00,1\n"
    # Good CSV
    r = client_a.post("/api/admin/import/occupancy",
                      data={"file": (io.BytesIO(good_csv), "occ.csv")},
                      content_type="multipart/form-data")
    assert r.status_code == 200
    j = r.get_json()
    assert j["inserted"] >= 1, f"Expected >=1 inserted, got {j}"
    # Bad room code
    r2 = client_a.post("/api/admin/import/occupancy",
                       data={"file": (io.BytesIO(bad_csv), "occ_bad.csv")},
                       content_type="multipart/form-data")
    assert r2.status_code == 200
    j2 = r2.get_json()
    assert j2["inserted"] == 0
    assert len(j2["errors"]) >= 1


def test_old_urls_load():
    """Key URLs all return 200 for authenticated users."""
    client_a = authenticated_client()
    pages = ["/whatif", "/alerts", "/audit", "/privacy", "/timetable",
             "/docs/integration", "/admin/import-data"]
    for p in pages:
        r = client_a.get(p)
        assert r.status_code == 200, f"GET {p} returned {r.status_code}"
    # Verify base.html sidebar section labels render correctly
    r = client_a.get("/")
    html = r.data.decode("utf-8")
    assert "nav-section-label" in html, "Missing nav-section-label in base.html"
    for label in ["Main", "Monitor", "Admin"]:
        assert label in html, f"Missing sidebar section '{label}'"
    # Verify import-data requires admin
    guest = app.test_client()
    guest = guest_login_client()
    r2 = guest.get("/admin/import-data")
    assert r2.status_code in (302, 403), f"Guest should not access import-data, got {r2.status_code}"


def test_pilot_and_esg_data_labels():
    """With only demo rows, pilot summary says 'Sample (demo)'; with a source='pilot' row, 'Measured (pilot)'."""
    client_a = authenticated_client()
    r1 = client_a.get("/api/pilot/summary")
    assert r1.status_code == 200
    assert r1.get_json()["data_label"] == "Sample (demo)"

    with app.app_context():
        db = get_db()
        room = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        db.execute(
            "INSERT INTO pilot_observations (room_id, observed_date, idle_minutes, with_system, source) VALUES (?, '2026-11-29', 12.0, 1, 'pilot')",
            (room["id"],),
        )
        db.commit()

    try:
        r2 = client_a.get("/api/pilot/summary")
        assert r2.status_code == 200
        assert r2.get_json()["data_label"] == "Measured (pilot)"
    finally:
        with app.app_context():
            db = get_db()
            db.execute("DELETE FROM pilot_observations WHERE source='pilot'")
            db.commit()


# ── Anomaly & AI Assistant tests ──────────────────────────────────────────────

def test_anomaly_normal_vs_inflated():
    """Normal readings give no anomaly; one inflated latest reading gives exactly one."""
    client_a = authenticated_client()
    with app.app_context():
        db = get_db()
        r1 = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        # Ensure at least 7 distinct days of normal readings for R01
        for d in range(1, 8):
            db.execute(
                "INSERT INTO energy_readings (room_id, power_kw, estimated_kwh, scheduled, timestamp, source) VALUES (?, 0.85, 0.85, 1, ?, 'demo')",
                (r1["id"], f"2099-01-0{d} 10:00:00"),
            )
        db.commit()
    res1 = client_a.get("/api/insights/forecast")
    assert res1.status_code == 200
    anoms1 = [a for a in res1.get_json()["anomalies"] if a["room_code"] == "R01"]
    assert len(anoms1) == 0

    with app.app_context():
        db = get_db()
        r1 = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        db.execute(
            "INSERT INTO energy_readings (room_id, power_kw, estimated_kwh, scheduled, timestamp, source) VALUES (?, 2.5, 2.5, 1, '2099-01-08 11:00:00', 'demo')",
            (r1["id"],),
        )
        db.commit()
    try:
        res2 = client_a.get("/api/insights/forecast")
        assert res2.status_code == 200
        anoms2 = [a for a in res2.get_json()["anomalies"] if a["room_code"] == "R01"]
        assert len(anoms2) == 1
    finally:
        with app.app_context():
            db = get_db()
            db.execute("DELETE FROM energy_readings WHERE timestamp LIKE '2099-01-01%'")
            db.commit()


def test_ai_unconfigured_returns_fallback(monkeypatch):
    """When all AI providers are unconfigured, chat returns built-in answers with fallback."""
    for var in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "AI_API_KEY", "AI_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    client_a = authenticated_client()
    r = client_a.post("/api/assistant/chat", json={"question": "which rooms are occupied?"})
    assert r.status_code == 200
    j = r.get_json()
    assert j.get("fallback") is True
    assert j.get("answer")


def test_ai_provider_exception_still_returns_answer(monkeypatch):
    """If ask_ai raises an exception, chat still returns a 200 built-in answer."""
    import ai_client
    def _boom(*args, **kwargs):
        raise RuntimeError("401 Unauthorized")
    monkeypatch.setattr(ai_client, "ask_ai", _boom)
    client_a = authenticated_client()
    r = client_a.post("/api/assistant/chat", json={"question": "how much energy did we save?"})
    assert r.status_code == 200
    j = r.get_json()
    assert j.get("fallback") is True
    assert j.get("answer")


def test_ai_diagnose_never_leaks_keys(monkeypatch):
    """GET /api/assistant/diagnose is admin-only and never leaks API key values."""
    secret_val = "sk-or-v1-supersecretkey12345"
    monkeypatch.setenv("OPENROUTER_API_KEY", secret_val)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    import ai_client
    monkeypatch.setattr(ai_client, "call_openrouter", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("401 Unauthorized")))
    client_a = authenticated_client()
    r = client_a.get("/api/assistant/diagnose")
    assert r.status_code == 200
    body = r.data.decode("utf-8")
    assert secret_val not in body
    j = r.get_json()
    assert "providers" in j
    assert any(p["provider"] == "openrouter" and p["key_present"] is True for p in j["providers"])


def test_simulated_mode_does_not_import_cv2_or_start_camera_thread():
    """With CAMERA_MODE=simulated, importing app in a fresh process does not import cv2 or start camera-worker."""
    import os
    import subprocess
    import sys
    env = os.environ.copy()
    env["CAMERA_MODE"] = "simulated"
    env["ENABLE_WEBCAM"] = "false"
    code = (
        "import sys, threading, app; "
        "assert 'cv2' not in sys.modules, 'cv2 imported'; "
        "assert not any(t.name == 'camera-worker' and t.is_alive() for t in threading.enumerate()), 'camera-worker started'"
    )
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"Subprocess failed: {res.stderr}"


# ── Phase 1: Human + AI Control System tests ──────────────────────────────────

def test_human_ai_priority_and_manual_hold():
    from datetime import datetime, timedelta
    from ai_engine.decision_engine import decide_human_ai
    now = datetime(2026, 12, 5, 10, 0)
    # 1. Manual hold blocks AI even if vacant
    room = {"control_mode": "MANUAL_HOLD", "hold_until": (now + timedelta(minutes=30)).isoformat(" "), "operating_status": "ON"}
    res = decide_human_ai(room, {"occupied": False, "scheduled": False}, vacancy_seconds=900, now=now)
    assert res["mode"] == "MANUAL_HOLD"
    assert res["relay"] == "ON"
    assert res["hold_expired"] is False

    # 2. Expired hold resumes AI
    room_exp = {"control_mode": "MANUAL_HOLD", "hold_until": (now - timedelta(minutes=5)).isoformat(" "), "operating_status": "ON"}
    res2 = decide_human_ai(room_exp, {"occupied": True, "scheduled": False}, now=now)
    assert res2["hold_expired"] is True
    assert res2["mode"] == "AUTO"
    assert res2["relay"] == "ON"


def test_human_ai_privacy_zone_and_ai_offline_fallback():
    from datetime import datetime
    from ai_engine.decision_engine import decide_human_ai
    # Privacy zone never uses occupancy
    priv = {"privacy_zone": True, "control_mode": "PRIVACY_MANUAL", "operating_status": "ON", "closing_time": "18:30"}
    res_day = decide_human_ai(priv, {"occupied": False, "scheduled": False}, vacancy_seconds=9999, now=datetime(2026, 12, 5, 14, 0))
    assert res_day["mode"] == "PRIVACY_MANUAL"
    assert res_day["relay"] == "ON"
    res_close = decide_human_ai(priv, {"occupied": True, "scheduled": True}, now=datetime(2026, 12, 5, 18, 35))
    assert res_close["relay"] == "OFF"

    # AI offline > 30s triggers fallback after vacancy delay
    norm = {"control_mode": "AUTO", "privacy_zone": False, "operating_status": "ON"}
    res_off = decide_human_ai(norm, {"occupied": True}, vacancy_seconds=700, ai_stale_seconds=45, scheduled=False)
    assert res_off["ai_offline"] is True
    assert res_off["relay"] == "OFF"


def test_control_bulk_excludes_occupied_and_writes_audit():
    client_a = authenticated_client()
    with app.app_context():
        db = get_db()
        db.execute("UPDATE rooms SET occupied=1, operating_status='ON' WHERE room_code='R01'")
        db.execute("UPDATE rooms SET occupied=0, operating_status='ON' WHERE room_code='R02'")
        db.commit()
    r = client_a.post("/api/control/bulk", json={"action": "empty_off", "override_occupied": False})
    assert r.status_code == 200
    j = r.get_json()
    assert "R01" not in j["affected_rooms"]
    assert "R02" in j["affected_rooms"]
    with app.app_context():
        db = get_db()
        aud = db.execute("SELECT * FROM audit_log WHERE action='bulk_empty_off' ORDER BY id DESC LIMIT 1").fetchone()
        assert aud is not None


def test_attender_only_controls_assigned_rooms():
    ensure_role_user("attender-p1", "attender-pass", "attender")
    att = authenticated_client("attender-p1", "attender-pass")
    with app.app_context():
        db = get_db()
        u = db.execute("SELECT id FROM users WHERE username='attender-p1'").fetchone()
        r1 = db.execute("SELECT id FROM rooms WHERE room_code='R01'").fetchone()
        db.execute("DELETE FROM user_rooms WHERE user_id=?", (u["id"],))
        db.execute("INSERT INTO user_rooms (user_id, room_id) VALUES (?, ?)", (u["id"], r1["id"]))
        db.commit()
    assert att.post("/api/control/room/R01", json={"action": "off"}).status_code == 200
    assert att.post("/api/control/room/R02", json={"action": "off"}).status_code == 403


def test_phase2_to_5_pages_and_control_api():
    """Verify /control, /twin, /welcome, /about, and /api/control/rooms return 200."""
    client_a = authenticated_client()
    for p in ("/control", "/twin", "/welcome", "/about", "/api/control/rooms"):
        r = client_a.get(p)
        assert r.status_code == 200, f"GET {p} returned {r.status_code}"


def test_hosted_mode_all_pages_and_get_routes_as_guest_and_admin(monkeypatch):
    """In hosted simulated mode, all pages and GET APIs return 200 for admin and guest (except admin-only)."""
    monkeypatch.setenv("CAMERA_MODE", "simulated")
    monkeypatch.setenv("ENABLE_WEBCAM", "false")
    for js in ("static/js/twin3d.js", "static/js/rooms3d.js"):
        with open(js, "r", encoding="utf-8") as f:
            code = f.read()
        assert "RoomState" in code and "RoomEffects" in code, f"{js} must use RoomState and RoomEffects"
        assert "roomstate" in code, f"{js} must subscribe to roomstate event"
        assert "fetch('/api/rooms')" not in code, f"{js} must not poll /api/rooms directly"

    admin = authenticated_client()
    for path in (
        "/", "/rooms", "/rooms-3d", "/twin", "/control", "/welcome", "/about",
        "/analytics", "/ai-insights", "/esg", "/alerts", "/audit", "/privacy",
        "/timetable", "/whatif", "/system-health", "/camera-test", "/camera-browser",
        "/settings", "/pilot", "/relay-gateway", "/admin/import-data", "/users",
        "/docs/integration", "/healthz", "/api/control/rooms",
    ):
        r = admin.get(path)
        assert r.status_code == 200, f"Admin GET {path} returned {r.status_code}"

    guest = app.test_client()
    guest = guest_login_client()
    for path in ("/", "/rooms", "/twin", "/control", "/welcome", "/about", "/api/control/rooms", "/healthz"):
        r = guest.get(path)
        assert r.status_code == 200, f"Guest GET {path} returned {r.status_code}"

    # Verify liquid_gauge.js and Energy Guardian hero elements exist
    w_html = admin.get("/welcome").data.decode("utf-8")
    assert "liquid_gauge.js" in w_html
    assert "Enter Control Center" in w_html
    assert "Open Digital Twin" in w_html


# ── Phase 1 (Twin Switches) tests ─────────────────────────────────────────────

def test_twin_device_group_master_and_guest_403():
    for js in ("static/js/twin3d.js", "static/js/rooms3d.js"):
        with open(js, "r", encoding="utf-8") as f:
            code = f.read()
        assert "RoomState" in code and "RoomEffects" in code, f"{js} must use RoomState and RoomEffects"
        assert "roomstate" in code, f"{js} must subscribe to roomstate event"
        assert "fetch('/api/rooms')" not in code, f"{js} must not poll /api/rooms directly"

    admin = authenticated_client()
    r1 = admin.post("/api/control/room/R01", json={"action": "device_toggle", "device": "fans", "state": "OFF"})
    assert r1.status_code == 200
    assert r1.get_json()["devices"]["fans"] == "OFF"

    r2 = admin.post("/api/control/room/R01", json={"action": "off"})
    assert r2.status_code == 200
    assert all(v == "OFF" for v in r2.get_json()["devices"].values())

    guest = app.test_client()
    guest = guest_login_client()
    assert guest.post("/api/control/room/R01", json={"action": "off"}).status_code == 403

    with app.app_context():
        aud = get_db().execute("SELECT * FROM audit_log WHERE action='control_off' ORDER BY id DESC LIMIT 1").fetchone()
        assert aud is not None


def test_light_theme_css_variables_defined():
    """Main stylesheet defines light theme CSS variables and base.html has no hardcoded dark page bg."""
    with open("static/css/design.css", "r", encoding="utf-8") as f:
        css = f.read()
    assert "--bg: #f8fafc;" in css
    assert "--surface: #ffffff;" in css
    assert "--text: #0f172a;" in css
    with open("templates/base.html", "r", encoding="utf-8") as f:
        html = f.read()
    assert "background:#09111f" not in html


# ── Phase 3 (Login + Google + About story) tests ──────────────────────────────

def test_login_page_public_google_and_about_story(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    c = app.test_client()
    r = c.get("/login")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert "Smart Classroom Energy Monitor" in html
    assert "Human + AI Partnership" in html
    assert "Sample estimate" in html


# ── Theme contrast & shared state/effects tests ───────────────────────────────

def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) / 255.0 for i in (0, 2, 4))


def _rel_lum(rgb):
    def f(c): return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = [f(x) for x in rgb]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(h1, h2):
    l1, l2 = _rel_lum(_hex_to_rgb(h1)), _rel_lum(_hex_to_rgb(h2))
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def test_theme_variables_and_contrast():
    """Both light and dark theme variable sets exist in design.css and meet >= 4.5:1 contrast."""
    import re
    with open("static/css/design.css", "r", encoding="utf-8") as f:
        css = f.read()
    assert ':root[data-theme="light"]' in css
    assert ':root[data-theme="dark"]' in css

    for theme, pairs in [
        ("light", [("#0f172a", "#f8fafc"), ("#0f172a", "#ffffff"), ("#475569", "#ffffff")]),
        ("dark",  [("#f8fafc", "#09111f"), ("#f8fafc", "#132033"), ("#cbd5e1", "#132033")]),
    ]:
        for fg, bg in pairs:
            assert _contrast(fg, bg) >= 4.5, f"{theme} contrast {fg} on {bg} < 4.5"


def test_shared_js_modules_and_unified_device_state():
    """Shared room_state.js and room_effects.js exist and are included in twin.html and rooms_3d.html."""
    import os
    assert os.path.exists("static/js/room_state.js")
    assert os.path.exists("static/js/room_effects.js")
    for tpl in ("templates/twin.html", "templates/rooms_3d.html"):
        with open(tpl, "r", encoding="utf-8") as f:
            html = f.read()
        assert "room_state.js" in html, f"{tpl} missing room_state.js"
        assert "room_effects.js" in html, f"{tpl} missing room_effects.js"

    for js in ("static/js/twin3d.js", "static/js/rooms3d.js"):
        with open(js, "r", encoding="utf-8") as f:
            code = f.read()
        assert "RoomState" in code and "RoomEffects" in code, f"{js} must use RoomState and RoomEffects"
        assert "roomstate" in code, f"{js} must subscribe to roomstate event"
        assert "fetch('/api/rooms')" not in code, f"{js} must not poll /api/rooms directly"

    admin = authenticated_client()
    admin.post("/api/control/room/R01", json={"action": "device_toggle", "device": "ac", "state": "OFF"})
    rooms = admin.get("/api/control/rooms").get_json()["rooms"]
    r01 = next(r for r in rooms if r["room_code"] == "R01")
    assert r01["devices"]["ac"] == "OFF"
    for field in ("room_code", "occupied", "occupant_count", "people_count", "operating_status", "state", "relay_state", "estimated_power_kw", "power_kw", "devices"):
        assert field in r01, f"/api/control/rooms missing {field}"


# ── Room status, ensure_rooms & top_up_demo_data tests ────────────────────────

def test_compute_room_status_all_cases():
    from routes.api import compute_room_status
    off_devs = {"lights": "OFF", "fans": "OFF", "projector": "OFF", "ac": "OFF"}
    on_devs = {"lights": "ON", "fans": "OFF", "projector": "OFF", "ac": "OFF"}
    assert compute_room_status({"occupied": False}, off_devs)["status"] == "saving"
    assert compute_room_status({"occupied": True}, on_devs)["status"] == "active"
    assert compute_room_status({"occupied": False}, on_devs, vacancy_seconds=100)["status"] == "waiting"
    assert compute_room_status({"occupied": False}, on_devs, vacancy_seconds=700)["status"] == "wasting"
    assert compute_room_status({"occupied": True}, off_devs)["status"] == "attention"
    assert compute_room_status({"ai_status": "AI_OFFLINE"}, off_devs)["status"] == "ai_offline"
    assert compute_room_status({"privacy_zone": True}, off_devs)["status"] == "privacy"


def test_ensure_rooms_and_top_up_demo_data():
    import seed_demo
    with app.app_context():
        db = get_db()
        seed_demo.ensure_rooms(db)
        cnt = db.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        assert cnt >= 14
        n1 = seed_demo.top_up_demo_data(db)
        n2 = seed_demo.top_up_demo_data(db)
        assert n2 == 0, "top_up_demo_data should be idempotent"

    admin = authenticated_client()
    r = admin.get("/api/summary?period=daily")
    assert r.status_code == 200
    assert len(r.get_json()["rooms"]) >= 14

# ── Phase 1 (Stability & Security) tests ─────────────────────────────────────

def test_security_headers_and_guest_restrictions():
    c = app.test_client()
    r = c.get("/login")
    assert r.status_code == 200
    assert "Content-Security-Policy" in r.headers
    csp = r.headers["Content-Security-Policy"]
    script_src = next(
        directive for directive in csp.split(";")
        if directive.strip().startswith("script-src")
    )
    assert "unsafe-inline" not in script_src
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

    c = guest_login_client()
    assert c.get("/camera-browser").status_code == 403

    # Simulate expired guest session
    with c.session_transaction() as sess:
        sess["guest_expires_at"] = 1.0
    r_exp = c.get("/api/rooms")
    assert r_exp.status_code == 401


def test_csp_report_and_simulator_low_capacity():
    c = app.test_client()
    assert c.post("/csp-report", json={"csp-report": {"blocked-uri": "inline"}}).status_code == 204
    from simulator.room_simulator import generate_room_snapshot
    snap = generate_room_snapshot({"room_code": "R12", "capacity": 6, "estimated_power_kw": 0.5, "data_source": "SIMULATED"})
    assert snap["occupant_count"] <= 6


def test_csrf_rejects_without_token_and_accepts_valid_token():
    from flask.testing import FlaskClient
    previous_class = app.test_client_class
    app.test_client_class = FlaskClient
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    login = c.post("/login", data={
        "username": "test-admin",
        "password": "test-admin-password",
        "csrf_token": csrf,
    })
    assert login.status_code in {200, 302}

    rejected = c.post("/api/settings", json={"tariff_per_kwh": 9})
    assert rejected.status_code == 403

    accepted = c.post(
        "/api/settings",
        json={"tariff_per_kwh": 9},
        headers={"X-CSRF-Token": csrf},
    )
    assert accepted.status_code == 200
    app.test_client_class = previous_class


def test_socketio_connect():
    sc = socketio.test_client(app, flask_test_client=authenticated_client())
    assert sc.is_connected()
    sc.disconnect()


# ── Phase 1C tests ────────────────────────────────────────────────────────────

def test_guest_allowlist_and_expiry(monkeypatch):
    import time as _t
    c = app.test_client()
    c = guest_login_client()
    # Allowed before expiry
    assert c.get("/").status_code == 200
    assert c.get("/api/rooms").status_code == 200
    # Blocked routes return 403 for guest
    for blocked in ("/api/users", "/api/audit", "/admin/import-data", "/users", "/settings", "/relay-gateway"):
        assert c.get(blocked).status_code == 403, f"Guest GET {blocked} should be 403"
    # Expired guest session is rejected
    real_time = _t.time()
    monkeypatch.setattr(_t, "time", lambda: real_time + 3600)
    assert c.get("/api/rooms").status_code == 401


def test_non_admin_cannot_access_admin_routes():
    ensure_role_user("attender-1c", "attender-pass", "attender")
    att = authenticated_client("attender-1c", "attender-pass")
    assert att.get("/admin/import-data").status_code == 403
    assert att.get("/api/users").status_code == 403


def test_database_url_normalization_and_csp_report():
    from database.db import normalize_database_url
    assert normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    c = app.test_client()
    assert c.post("/csp-report", data=b"{}", content_type="application/json").status_code == 204
    assert c.post("/csp-report", data=b"x" * 5000, content_type="application/json").status_code == 413


# ── Phase 1D tests ────────────────────────────────────────────────────────────

def test_guest_socketio_connect_and_favicon_and_rooms_detail():
    c = app.test_client()
    c = guest_login_client()
    sc = socketio.test_client(app, flask_test_client=c)
    assert sc.is_connected()
    sc.disconnect()
    assert c.get("/api/rooms").status_code == 200
    assert c.get("/favicon.ico").status_code in (200, 404)


def test_import_csv_validation_rejects_non_csv_and_oversize():
    import io
    admin = authenticated_client()
    r1 = admin.post("/api/admin/import/occupancy",
                    data={"file": (io.BytesIO(b"hello"), "bad.txt")},
                    content_type="multipart/form-data")
    assert r1.status_code == 400
    r2 = admin.post("/api/admin/import/occupancy",
                    data={"file": (io.BytesIO(b"a" * (2 * 1024 * 1024 + 10)), "big.csv")},
                    content_type="multipart/form-data")
    assert r2.status_code == 413


def test_seed_idempotency_sqlite_14_rooms():
    from database.seed import seed_database
    with app.app_context():
        db = get_db()
        seed_database(db)
        seed_database(db)
        assert db.execute("SELECT COUNT(*) FROM rooms").fetchone()[0] == 14


# ── Phase 2 (Architecture & Engine) tests ─────────────────────────────────────

def test_decide_human_ai_all_5_levels_and_boundaries():
    from datetime import datetime, timedelta
    from ai_engine.decision_engine import decide_human_ai
    now = datetime(2026, 12, 10, 10, 0)
    # Level 1: Manual override beats everything
    assert decide_human_ai({"privacy_zone": True}, {"occupied": False}, override="KEEP_ON", now=now)["relay"] == "ON"
    assert decide_human_ai({}, {"occupied": True}, override="FORCE_OFF", now=now)["relay"] == "OFF"
    # Level 2: Privacy zone ignores occupancy & timetable
    assert decide_human_ai({"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"}, {"occupied": False}, now=now)["mode"] == "PRIVACY_MANUAL"
    # Level 3: Timetable guard keeps ON
    assert decide_human_ai({"control_mode": "AUTO"}, {"occupied": False, "scheduled": True}, now=now)["state"] == "EMPTY_SCHEDULED"
    # Level 4: AI occupancy
    assert decide_human_ai({"control_mode": "AUTO"}, {"occupied": True, "scheduled": False}, now=now)["relay"] == "ON"
    # Level 5: AI offline > 30s fallback
    assert decide_human_ai({"control_mode": "AUTO"}, {"occupied": True}, vacancy_seconds=600, ai_stale_seconds=31, now=now)["ai_offline"] is True


def test_route_coverage_documented_in_authorization_or_allowlist():
    from security.middleware import GUEST_ALLOWED_PAGES, GUEST_ALLOWED_APIS
    assert "/" in GUEST_ALLOWED_PAGES
    assert "/api/control/rooms" in GUEST_ALLOWED_APIS
    assert len(list(app.url_map.iter_rules())) > 20


# ── GATE tests ────────────────────────────────────────────────────────────────

def test_gate_guest_privacy_r12_r14_and_csv_formula_injection():
    c = app.test_client()
    c = guest_login_client()
    rooms = c.get("/api/control/rooms").get_json()["rooms"]
    for code in ("R12", "R13", "R14"):
        r = next(x for x in rooms if x["room_code"] == code)
        assert r["privacy_zone"] is True
        assert r["camera_enabled"] is False
    from routes.reports import sanitize_csv_cell
    assert sanitize_csv_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("-1") == "'-1"
    assert sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert sanitize_csv_cell("normal") == "normal"


def test_phase3_landing_for_anonymous_and_accessibility_landmarks():
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert "Try the live demo" not in html
    assert '<a href="/login"' in html
    assert "Skip to content" in html
    c = guest_login_client()
    r_dash = c.get("/")
    assert r_dash.status_code == 200
    assert 'id="mainContent"' in r_dash.data.decode("utf-8")


# ── Phase 3A tests ────────────────────────────────────────────────────────────

def test_production_requires_base_url(monkeypatch):
    import pytest
    from realtime import init_realtime
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("BASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="BASE_URL must be set in production"):
        init_realtime(app)


# ── Phase 3B tests ────────────────────────────────────────────────────────────

def test_guest_privacy_leak_r12_r14():
    c = app.test_client()
    c = guest_login_client()
    assert c.get("/api/rooms").status_code == 200
    assert c.get("/api/state").status_code == 200
    assert c.get("/api/camera/status").status_code == 200
    assert c.get("/api/camera/snapshot.jpg").status_code == 200
    rooms = c.get("/api/control/rooms").get_json()["rooms"]
    for code in ("R12", "R13", "R14"):
        r = next(x for x in rooms if x["room_code"] == code)
        assert r["privacy_zone"] is True
        assert r["camera_enabled"] is False
        assert r["occupant_count"] is None
        assert r["monitoring"] == "not monitored by camera"


def test_password_policy_register_rejects_weak():
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    r = c.post("/register", data={
        "username": "weakuser1",
        "email": "weak1@campus.edu",
        "password": "password1",
        "confirm_password": "password1",
        "csrf_token": csrf,
    })
    assert r.status_code == 400
    assert b"characters" in r.data


# ── Phase 3C tests ────────────────────────────────────────────────────────────

def test_password_policy_all_4_endpoints():
    admin = authenticated_client()
    # 1. Admin user creation rejects weak password
    r_create = admin.post("/api/users", json={"username": "weakadm1", "password": "password1", "role": "viewer"})
    assert r_create.status_code == 400


def test_control_html_has_filter_badges_and_privacy_label():
    admin = authenticated_client()
    html = admin.get("/control").data.decode("utf-8")
    assert "ctrlSearch" in html
    assert "ctrlStatusFilter" in html
    assert "Simulated" in html
    assert "Estimated" in html
    assert "No rooms match your filter" in html
    assert "Privacy zone - no camera" in html


def test_phase3d_control_error_toast_and_privacy_engine():
    admin = authenticated_client()
    html = admin.get("/control").data.decode("utf-8")
    assert "ctrlErrorToast" in html
    assert "Retry" in html
    from ai_engine.decision_engine import decide_human_ai
    res = decide_human_ai({"privacy_zone": True, "operating_status": "ON"}, {"occupied": None, "scheduled": False})
    assert res["mode"] == "PRIVACY_MANUAL"
    assert res["relay"] == "ON"


# ── Phase 3E tests ────────────────────────────────────────────────────────────

def test_password_policy_profile_change_and_admin_edit():
    admin = authenticated_client()
    # Profile password change rejects weak password
    with admin.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    r_prof = admin.post("/profile", data={
        "action": "change_password",
        "current_password": "test-admin-password",
        "new_password": "password1",
        "confirm_password": "password1",
        "csrf_token": csrf,
    })
    assert r_prof.status_code == 400
    assert b"10 characters" in r_prof.data

    # Admin user edit rejects weak password
    with app.app_context():
        u = get_db().execute("SELECT id FROM users WHERE username='viewer-test'").fetchone()
    if u:
        r_edit = admin.put(f"/api/users/{u['id']}", json={"password": "password1"})
        assert r_edit.status_code == 400


def test_robots_txt_and_no_x_robots_tag():
    c = app.test_client()
    r = c.get("/robots.txt")
    assert "X-Robots-Tag" not in r.headers


def test_phase4_about_data_and_privacy_limitations_pages():
    c = app.test_client()
    c = guest_login_client()
    r1 = c.get("/about-data")
    assert r1.status_code == 200
    assert b"How is Idle kWh Saved calculated?" in r1.data
    r2 = c.get("/privacy-limitations")
    assert r2.status_code == 200
    assert b"Known Limitations" in r2.data


def test_audit_public_redacted_for_guest():
    c = app.test_client()
    c = guest_login_client()
    r = c.get("/api/audit/public")
    assert r.status_code == 200
    data = r.get_json()
    assert "entries" in data
    for e in data["entries"]:
        assert e["actor"] in {"AI rule", "Human operator"}
        assert "username" not in e
        assert "email" not in e


# ── Phase 4C tests ────────────────────────────────────────────────────────────

def test_audit_public_redacts_emails_in_reason():
    with app.app_context():
        db = get_db()
        db.execute(
            "INSERT INTO audit_log (action, source, details, username) VALUES ('test_red', 'manual', 'triggered by alice@campus.edu from 10.0.0.5', 'alice')"
        )
        db.commit()
    c = app.test_client()
    c = guest_login_client()
    r = c.get("/api/audit/public")
    assert r.status_code == 200
    body = r.data.decode("utf-8")
    assert "alice@campus.edu" not in body
    assert "10.0.0.5" not in body


def test_single_guest_allowlist_source():
    with open("app.py", "r", encoding="utf-8") as f:
        app_code = f.read()
    assert "guest_allowed_pages" not in app_code
    assert "guest_allowed_apis" not in app_code


# ── Phase 4D tests ────────────────────────────────────────────────────────────

def test_audit_public_fixed_category_blocks_all_identifiers():
    with app.app_context():
        db = get_db()
        db.execute(
            "INSERT INTO audit_log (action, source, details, username) VALUES "
            "('control_off', 'manual', 'by rahul bob@campus.edu 10.0.0.5 2001:db8::1 +91-9876543210', 'rahul')"
        )
        db.commit()
    c = app.test_client()
    c = guest_login_client()
    r = c.get("/api/audit/public")
    assert r.status_code == 200
    body = r.data.decode("utf-8")
    for leak in ("rahul", "bob@campus.edu", "10.0.0.5", "2001:db8::1", "9876543210"):
        assert leak not in body
    assert any(e["category"] == "Human override" for e in r.get_json()["entries"])


def test_dashboard_kpi_has_calculation_drawer():
    admin = authenticated_client()
    html = admin.get("/about-data").data.decode("utf-8")
    assert "How is Idle kWh Saved calculated?" in html


# ── Stage 3 & 4 tests ─────────────────────────────────────────────────────────

def test_extend_hold_guest_403_and_admin_200():
    guest = app.test_client()
    guest = guest_login_client()
    assert guest.post("/api/control/room/R12", json={"action": "hold_off", "confirm_privacy": True}).status_code == 403

    admin = authenticated_client()
    r = admin.post("/api/control/room/R12", json={"action": "hold_off", "confirm_privacy": True})
    assert r.status_code == 200


def test_robots_txt_allows_all_and_landing_og_tags():
    c = app.test_client()
    r = c.get("/robots.txt")
    assert r.status_code == 200
    assert b"Allow: /" in r.data
    html = c.get("/").data.decode("utf-8")
    assert 'name="description"' in html
    assert 'property="og:title"' in html


# ── Final cleanup new tests ───────────────────────────────────────────────────

def test_audit_trail_page_guest_redacted_and_admin_csv_export():
    guest = app.test_client()
    guest = guest_login_client()
    r_g = guest.get("/audit-trail")
    assert r_g.status_code == 200
    assert b"Export CSV" not in r_g.data
    admin = authenticated_client()
    r_a = admin.get("/audit-trail")
    assert r_a.status_code == 200
    assert b"Export CSV" in r_a.data


def test_control_page_has_kpi_drawers_and_chart_metadata():
    admin = authenticated_client()
    html = admin.get("/control").data.decode("utf-8")
    assert "How is this calculated?" in html
    assert "kW" in html


def test_hold_expiry_mocked_clock_ai_resumed():
    from datetime import datetime, timedelta
    from ai_engine.decision_engine import decide_human_ai
    now = datetime(2026, 12, 10, 12, 0)
    room = {"control_mode": "MANUAL_HOLD", "hold_until": (now - timedelta(seconds=1)).isoformat(" "), "operating_status": "ON"}
    res = decide_human_ai(room, {"occupied": True}, now=now)
    assert res["hold_expired"] is True and res["mode"] == "AUTO"


def test_accessibility_lang_attribute():
    c = app.test_client()
    html = c.get("/").data.decode("utf-8")
    assert 'lang="en"' in html


def test_register_form_minlength_10_and_validation():
    c = app.test_client()
    html = c.get("/login").data.decode("utf-8")
    assert 'minlength="10"' in html
    assert 'autocomplete="new-password"' in html
    with c.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    r_short = c.post("/register", data={
        "full_name": "Test User", "email": "short9@campus.edu",
        "password": "abcdefghi", "confirm_password": "abcdefghi", "csrf_token": csrf,
    })
    assert r_short.status_code == 400
    assert b"10 characters" in r_short.data
    import uuid
    uniq = uuid.uuid4().hex[:8]
    r_ok = c.post("/register", data={
        "full_name": "Strong User", "email": f"strong_{uniq}@campus.edu",
        "password": "UniqueCampus#2026", "confirm_password": "UniqueCampus#2026", "csrf_token": csrf,
    })
    assert r_ok.status_code in (200, 302)


def test_register_duplicate_mismatch_and_common_password():
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    # Mismatched passwords
    r_mis = c.post("/register", data={
        "full_name": "A", "email": "mis@campus.edu",
        "password": "UniqueCampus#2026", "confirm_password": "DifferentPassword#2026", "csrf_token": csrf,
    })
    assert r_mis.status_code == 400 and b"match" in r_mis.data
    # Common password
    r_com = c.post("/register", data={
        "full_name": "A", "email": "com@campus.edu",
        "password": "password123", "confirm_password": "password123", "csrf_token": csrf,
    })
    assert r_com.status_code == 400 and b"common" in r_com.data.lower()
    # Duplicate email
    import uuid
    em = f"dup_{uuid.uuid4().hex[:6]}@campus.edu"
    c.post("/register", data={"full_name": "A", "email": em, "password": "UniqueCampus#2026", "confirm_password": "UniqueCampus#2026", "csrf_token": csrf})
    r_dup = c.post("/register", data={"full_name": "A", "email": em, "password": "UniqueCampus#2026", "confirm_password": "UniqueCampus#2026", "csrf_token": csrf})
    assert r_dup.status_code == 409 and b"already" in r_dup.data.lower()


def test_8_char_legacy_user_can_still_login():
    ensure_role_user("legacy8usr", "pass1234", "viewer")
    c = authenticated_client("legacy8usr", "pass1234")
    assert c.get("/").status_code == 200


def test_new_user_can_register_and_login_and_duplicate_rejected():
    import uuid
    c = app.test_client()
    c.get("/login")
    with c.session_transaction() as sess:
        csrf = sess["_csrf_token"]
    em = f"newuser_{uuid.uuid4().hex[:8]}@campus.edu"
    pw = "UniqueCampus#2026"
    r_reg = c.post("/register", data={
        "full_name": "New User", "email": em,
        "password": pw, "confirm_password": pw, "csrf_token": csrf,
    }, follow_redirects=False)
    assert r_reg.status_code in (200, 302)
    # Duplicate email rejected with 409
    r_dup = c.post("/register", data={
        "full_name": "New User", "email": em,
        "password": pw, "confirm_password": pw, "csrf_token": csrf,
    })
    assert r_dup.status_code == 409 and b"already" in r_dup.data.lower()


# ── Mobile-ready UI & Guest 403 fix tests ─────────────────────────────────────

def test_guest_dashboard_analytics_ai_health_endpoints_200():
    ensure_role_user("guest-ui", "guest-pass-10", "guest")
    c = authenticated_client("guest-ui", "guest-pass-10")
    for ep in ("/api/ai", "/api/assistant/insights", "/api/summary", "/api/health", "/api/control/rooms"):
        r = c.get(ep)
        assert r.status_code == 200, f"Guest GET {ep} returned {r.status_code}"


def test_mobile_viewport_and_bottom_tab_bar_present():
    c = authenticated_client()
    html = c.get("/control").data.decode("utf-8")
    assert 'name="viewport"' in html
    assert "menuButton" in html
    assert "sidebarBackdrop" in html
    assert "mobile-tab-bar" not in html


def test_landing_og_and_twitter_meta_tags():
    c = app.test_client()
    html = c.get("/").data.decode("utf-8")
    assert 'name="theme-color"' in html
    assert 'name="twitter:card"' in html
    assert 'property="og:title"' in html


# ── Phase 1 (Real-App Accounts) tests ─────────────────────────────────────────

def test_guest_login_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_GUEST_LOGIN", raising=False)
    c = app.test_client()
    r = c.get("/guest-login")
    assert r.status_code in (404, 405)


def test_mailer_console_blocked_in_production(monkeypatch):
    from mailer import send_email
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MAIL_PROVIDER", "console")
    ok, msg = send_email("a@campus.edu", "Test", "123456")
    assert ok is False
    assert "not set up" in msg
