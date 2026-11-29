from datetime import datetime
from database.settings import SETTING_DEFAULTS
from werkzeug.security import generate_password_hash
from flask import current_app


ROOMS = [
    {"room_code": f"R{i:02d}", "name": f"Classroom R{i:02d}", "capacity": 30 + (i % 4) * 10,
     "data_source": "SIMULATED", "estimated_power_kw": 1.2 + (i % 3) * 0.25}
    for i in range(1, 11)
] + [{"room_code": "R11", "name": "Virtual Demonstration Room", "capacity": 25,
       "data_source": "VIRTUAL DEMO", "estimated_power_kw": 0.8}]


def seed_database(db):
    username = (current_app.config.get("ADMIN_USERNAME") or "").strip()
    password = current_app.config.get("ADMIN_PASSWORD") or ""
    if not username or not password:
        return
    existing = db.execute(
        "SELECT id FROM users WHERE username=?", (username,)
    ).fetchone()
    if existing is None:
        db.execute("""INSERT INTO users
            (username, password_hash, role, active) VALUES (?, ?, 'admin', true)""",
            (username, generate_password_hash(password)))
    for room in ROOMS:
        existing_room = db.execute(
            "SELECT id FROM rooms WHERE room_code=?", (room["room_code"],)
        ).fetchone()
        if existing_room is None:
            db.execute("""
            INSERT INTO rooms
            (room_code, name, capacity, data_source, estimated_power_kw,
             occupied, operating_status, estimated_solar_kw)
            VALUES (?, ?, ?, ?, ?, false, 'OFF', 0)
            """, (room["room_code"], room["name"], room["capacity"],
                  room["data_source"], room["estimated_power_kw"]))

    for weekday in range(5):
        db.execute("""
            INSERT OR IGNORE INTO timetable_entries
            (id, room_id, weekday, start_time, end_time, course_name)
            SELECT 1000 + ? * 10 + r.id, r.id, ?, '09:00', '16:00',
                   'Timetabled Campus Session'
            FROM rooms r WHERE r.room_code != 'R11'
        """, (weekday, weekday))

    defaults = {
        "simulation_speed": "1",
        "data_frequency_seconds": "30",
        "solar_enabled": "true",
        "telegram_enabled": "false",
        "demo_occupancy_enabled": "false",
        "electricity_tariff_inr": "8.0",
        "grid_emission_factor": "0.71",
        "vacancy_duration_seconds": "600",
        "warning_duration_seconds": "300",
        "data_mode": "demo",
    }
    for key, value in defaults.items():
        db.execute("INSERT OR IGNORE INTO application_settings (key, value) VALUES (?, ?)",
                   (key, value))
    for key, value in SETTING_DEFAULTS.items():
        db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                   (key, str(value)))
    db.commit()

    # Automatically seed 30 days of rich demo data across all tables if energy_readings is empty
    try:
        cur = db.connection.connection.cursor()
        cnt = cur.execute("SELECT COUNT(*) FROM energy_readings").fetchone()[0]
        if cnt == 0:
            import seed_demo
            seed_demo.seed_demo_data(db.connection.connection)
    except Exception as exc:
        pass
