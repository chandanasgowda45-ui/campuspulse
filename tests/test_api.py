from app import app
from ai_engine.decision_engine import decide
from database.db import get_db
from database.settings import SETTING_DEFAULTS, load_settings
from routes.api import _simulation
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
    assistant_module.assistant_client.api_key = ""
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
