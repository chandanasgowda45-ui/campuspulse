from app import app
from database.db import get_db, init_db
from database.seed import seed_database
from flask import Flask
import sqlite3
import os
import pytest
from sqlalchemy import create_engine, text
from database.models import metadata


def test_database_has_11_rooms():
    with app.app_context():
        count = get_db().execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        assert count == 11


def test_existing_database_migrates_columns_without_losing_data(tmp_path):
    db_path = tmp_path / "campuspulse-existing.db"
    connection = sqlite3.connect(db_path)
    connection.execute("""
        CREATE TABLE rooms (
            id INTEGER PRIMARY KEY,
            room_code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            capacity INTEGER NOT NULL,
            occupied INTEGER NOT NULL DEFAULT 0,
            operating_status TEXT NOT NULL DEFAULT 'OFF',
            estimated_power_kw REAL NOT NULL DEFAULT 0,
            estimated_solar_kw REAL NOT NULL DEFAULT 0,
            data_source TEXT NOT NULL,
            created_at TIMESTAMP,
            updated_at TIMESTAMP
        )
    """)
    connection.execute("""
        INSERT INTO rooms
        (id, room_code, name, capacity, occupied, operating_status,
         estimated_power_kw, estimated_solar_kw, data_source)
        VALUES (1, 'R01', 'Existing Classroom', 42, 1, 'ON', 1.25, 0.1, 'SIMULATED')
    """)
    connection.execute("""
        CREATE TABLE energy_readings (
            id INTEGER PRIMARY KEY,
            room_id INTEGER NOT NULL,
            power_kw REAL NOT NULL,
            estimated_kwh REAL NOT NULL,
            timestamp TIMESTAMP NOT NULL
        )
    """)
    connection.execute("""
        INSERT INTO energy_readings (room_id, power_kw, estimated_kwh, timestamp)
        VALUES (1, 1.25, 0.020833, '2026-11-18 09:30:00')
    """)
    connection.commit()
    connection.close()

    migration_app = Flask("migration-test")
    migration_app.config["DATABASE_PATH"] = db_path
    with migration_app.app_context():
        init_db()
        db = get_db()
        room = db.execute("SELECT room_code, name, capacity FROM rooms WHERE id=1").fetchone()
        reading = db.execute(
            "SELECT room_id, power_kw, estimated_kwh FROM energy_readings WHERE id=1"
        ).fetchone()
        columns = {row["name"] for row in db.execute("PRAGMA table_info(energy_readings)").fetchall()}

        assert tuple(room) == ("R01", "Existing Classroom", 42)
        assert tuple(reading) == (1, 1.25, 0.020833)
        assert {"scheduled", "lights_kwh", "fans_kwh", "projector_kwh",
                "lights_wasted_kwh", "fans_wasted_kwh", "projector_wasted_kwh",
                "lights_saved_kwh", "fans_saved_kwh", "projector_saved_kwh"} <= columns


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL is not set",
)
def test_core_flow_on_postgresql():
    url = os.getenv("TEST_DATABASE_URL")
    assert url.startswith(("postgresql://", "postgresql+"))
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url, pool_pre_ping=True)
    try:
        metadata.drop_all(engine)
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO rooms
                (room_code, name, capacity, occupied, operating_status,
                 estimated_power_kw, estimated_solar_kw, data_source)
                VALUES (:code, :name, :capacity, false, 'ON', 1.0, 0.1, 'TEST')
            """), {"code": "RPG", "name": "PostgreSQL Room", "capacity": 30})
            room_id = connection.execute(text(
                "SELECT id FROM rooms WHERE room_code=:code"
            ), {"code": "RPG"}).scalar_one()
            connection.execute(text("""
                INSERT INTO energy_readings
                (room_id, power_kw, estimated_kwh, timestamp)
                VALUES (:room_id, 1.0, 0.5, CURRENT_TIMESTAMP)
            """), {"room_id": room_id})
            connection.execute(text("""
                INSERT INTO occupancy_readings
                (room_id, occupied, occupant_count, timestamp)
                VALUES (:room_id, true, 4, CURRENT_TIMESTAMP)
            """), {"room_id": room_id})
            connection.execute(text("""
                INSERT INTO audit_log
                (timestamp, action, room_id, old_value, new_value, source, username)
                VALUES (CURRENT_TIMESTAMP, 'relay_override', :room_id,
                        'AUTO', 'ON', 'test', 'postgres-test')
            """), {"room_id": room_id})
            count = connection.execute(text(
                "SELECT COUNT(*) FROM energy_readings"
            )).scalar_one()
            audit_count = connection.execute(text(
                "SELECT COUNT(*) FROM audit_log"
            )).scalar_one()
        assert count == 1
        assert audit_count == 1
    finally:
        metadata.drop_all(engine)
        engine.dispose()


@pytest.mark.parametrize("bad_username", ["", "  ", "\t"])
def test_seed_does_not_create_user_with_empty_username(tmp_path, bad_username):
    """seed_database() must refuse to create an account when ADMIN_USERNAME is empty or whitespace."""
    seed_app = Flask("seed-empty-username-test")
    seed_app.config["DATABASE_PATH"] = tmp_path / "seed-test.db"
    seed_app.config["DATABASE_URL"] = f"sqlite:///{(tmp_path / 'seed-test.db').as_posix()}"
    seed_app.config["ADMIN_USERNAME"] = bad_username
    seed_app.config["ADMIN_PASSWORD"] = "test-password"
    with seed_app.app_context():
        init_db()
        db = get_db()
        seed_database(db)
        count = db.execute("SELECT COUNT(*) FROM users WHERE username=?", (bad_username,)).fetchone()[0]
        assert count == 0, (
            f"seed_database() must not create a user with username {repr(bad_username)}"
        )
