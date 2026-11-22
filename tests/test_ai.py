import sqlite3

from ai_engine.demand_forecast import forecast_status, train_and_forecast


def test_ai_forecast_is_marked_operational():
    assert forecast_status()["status"] == "operational"


def test_forecast_handles_empty_and_short_history():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE energy_readings (
            room_id INTEGER, power_kw REAL, timestamp TEXT,
            scheduled INTEGER
        );
        CREATE TABLE occupancy_readings (
            room_id INTEGER, occupied INTEGER, timestamp TEXT
        );
        CREATE TABLE solar_generation_estimates (
            room_id INTEGER, generation_kw REAL, timestamp TEXT
        );
    """)

    empty = train_and_forecast(db)
    assert empty["status"] == "insufficient_data"
    assert empty["model_mae"] is None
    assert empty["baseline_mae"] is None
    assert empty["model_beats_baseline"] is False

    db.executemany(
        """INSERT INTO energy_readings
           (room_id, power_kw, timestamp, scheduled) VALUES (1, ?, ?, 0)""",
        [(0.5, "2026-11-20 09:00:00"), (0.6, "2026-11-20 10:00:00")],
    )
    short = train_and_forecast(db)
    assert short["status"] == "insufficient_data"
    assert short["model_mae"] is None
    assert short["baseline_mae"] is None
