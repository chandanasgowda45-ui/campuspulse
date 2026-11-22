import sqlite3

import requests

from ai.assistant import (
    AssistantClient,
    build_assistant_context,
    fallback_summary,
    RateLimiter,
)


def make_context_db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE rooms (
            id INTEGER PRIMARY KEY, room_code TEXT, occupied INTEGER, operating_status TEXT,
            estimated_power_kw REAL, data_source TEXT
        );
        CREATE TABLE energy_readings (
            id INTEGER PRIMARY KEY, room_id INTEGER, power_kw REAL, estimated_kwh REAL,
            timestamp TEXT, scheduled INTEGER,
            lights_wasted_kwh REAL, fans_wasted_kwh REAL,
            projector_wasted_kwh REAL
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE occupancy_readings (
            id INTEGER PRIMARY KEY, room_id INTEGER, occupied INTEGER, timestamp TEXT
        );
        CREATE TABLE solar_generation_estimates (
            room_id INTEGER, generation_kw REAL, timestamp TEXT
        );
        CREATE TABLE alerts (
            room_id INTEGER, severity TEXT, category TEXT, message TEXT,
            status TEXT, timestamp TEXT
        );
    """)
    db.execute(
        "INSERT INTO rooms VALUES (1, 'R01', 1, 'ON', 1.25, 'SIMULATED')"
    )
    db.execute(
        "INSERT INTO settings VALUES ('tariff_per_kwh', '8.0')"
    )
    db.execute(
        "INSERT INTO settings VALUES ('co2_kg_per_kwh', '0.71')"
    )
    db.execute(
        """INSERT INTO energy_readings
           (room_id, power_kw, estimated_kwh, timestamp, scheduled,
            lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh)
           VALUES (1, 1.25, 0.0208, '2026-11-20 10:00:00', 1, 0.1, 0.2, 0.3)"""
    )
    db.execute(
        "INSERT INTO alerts VALUES (1, 'WARNING', 'VACANCY', 'Test alert', 'OPEN', '2026-11-20 10:00:00')"
    )
    return db


def test_no_key_fallback():
    client = AssistantClient(api_key="", model="test-model")
    answer, error = client.generate("Status?", "ROOM STATUS: R01")
    assert answer is None
    assert "not configured" in error
    assert "ROOM STATUS" in fallback_summary("ROOM STATUS: R01")


def test_api_failure_fallback(monkeypatch):
    client = AssistantClient(api_key="test-key", model="test-model")

    def fail(*args, **kwargs):
        raise requests.RequestException("provider unavailable")

    monkeypatch.setattr(requests, "post", fail)
    answer, error = client.generate("Status?", "ROOM STATUS: R01")
    assert answer is None
    assert "provider unavailable" in error


def test_context_builder_uses_real_database_values():
    db = make_context_db()
    context = build_assistant_context(db)
    assert "R01" in context
    assert "1.250" in context
    assert "Test alert" in context
    assert "tariff_per_kwh=8.0" in context


def test_prompt_excludes_passwords_and_tokens(monkeypatch):
    captured = {}
    client = AssistantClient(
        api_key="server-secret-token",
        model="test-model",
        api_url="https://example.invalid/chat",
    )

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "safe answer"}}]}

    def capture(url, headers=None, json=None, timeout=None):
        captured["headers"] = headers
        captured["json"] = json
        return Response()

    monkeypatch.setattr(requests, "post", capture)
    answer, error = client.generate("Which room is active?", "ROOM STATUS: R01")
    assert answer == "safe answer"
    assert error is None
    prompt = str(captured["json"])
    assert "server-secret-token" not in prompt
    assert "password" not in prompt.lower()
    assert "ADMIN_PASSWORD" not in prompt
    assert "TELEGRAM" not in prompt


def test_assistant_rate_limiter():
    limiter = RateLimiter(limit=2, window_seconds=60)
    assert limiter.allow("viewer")
    assert limiter.allow("viewer")
    assert not limiter.allow("viewer")
    assert limiter.allow("faculty")
