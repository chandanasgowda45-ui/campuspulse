"""
Idempotent Demo Data Seeder for CampusPulse.
Populates rooms, 30 days of timetable-based occupancy & energy readings,
alerts, and audit logs tagged source='demo'.
Can be run via CLI: python seed_demo.py [--clear]
"""

import argparse
import datetime
import math
import random
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "campuspulse.db"

ROOM_SPECS = [
    {"code": "R01", "name": "Computer Science Lab 1", "capacity": 40, "block": "A-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R02", "name": "Embedded Systems Lab", "capacity": 35, "block": "A-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R03", "name": "AI & Robotics Studio", "capacity": 30, "block": "A-Block", "floor": 2, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R04", "name": "Electronics Workshop", "capacity": 45, "block": "B-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R05", "name": "Software Engineering Hall", "capacity": 50, "block": "B-Block", "floor": 2, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R06", "name": "Data Science Seminar", "capacity": 30, "block": "B-Block", "floor": 2, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R07", "name": "Microprocessor Lab", "capacity": 35, "block": "C-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R08", "name": "Cloud Computing Center", "capacity": 40, "block": "C-Block", "floor": 2, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R09", "name": "IoT & Automation Lab", "capacity": 30, "block": "C-Block", "floor": 3, "fans": 2, "lights": 4, "projector": 1},
    {"code": "R10", "name": "Advanced Lecture Hall", "capacity": 60, "block": "D-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 1, "ac": 1},
    {"code": "R11", "name": "Virtual Demonstration Room", "capacity": 25, "block": "Demo-Suite", "floor": 1, "fans": 2, "lights": 4, "projector": 1, "ac": 1},
    {"code": "R12", "name": "Dean's Office", "capacity": 6, "block": "Admin-Block", "floor": 1, "fans": 1, "lights": 2, "projector": 0, "ac": 1, "room_type": "dean_office", "camera_enabled": 0, "privacy_zone": 1, "control_mode": "PRIVACY_MANUAL"},
    {"code": "R13", "name": "HOD Office", "capacity": 8, "block": "A-Block", "floor": 1, "fans": 1, "lights": 2, "projector": 0, "ac": 1, "room_type": "office", "camera_enabled": 0, "privacy_zone": 1, "control_mode": "PRIVACY_MANUAL"},
    {"code": "R14", "name": "Staff Room", "capacity": 20, "block": "B-Block", "floor": 1, "fans": 2, "lights": 4, "projector": 0, "ac": 1, "room_type": "staff_room", "camera_enabled": 0, "privacy_zone": 1, "control_mode": "PRIVACY_MANUAL"},
]


def ensure_schema_migrations(con):
    """Additive migrations for source tag on tables without affecting existing data."""
    cur = con.cursor()
    # Check tables for 'source' column
    for table in ["occupancy_readings", "energy_readings", "alerts", "decision_events"]:
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({table})").fetchall()]
        if "source" not in cols:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN source VARCHAR(32) DEFAULT 'live'")
    
    # Add block and floor to rooms if not present
    r_cols = [c[1] for c in cur.execute("PRAGMA table_info(rooms)").fetchall()]
    if "block" not in r_cols:
        cur.execute("ALTER TABLE rooms ADD COLUMN block VARCHAR(32) DEFAULT 'Academic'")
    if "floor" not in r_cols:
        cur.execute("ALTER TABLE rooms ADD COLUMN floor INTEGER DEFAULT 1")
    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()


def clear_demo_data(con):
    """Safely clear only rows tagged source='demo'."""
    ensure_schema_migrations(con)
    cur = con.cursor()
    cur.execute("DELETE FROM occupancy_readings WHERE source='demo'")
    cur.execute("DELETE FROM energy_readings WHERE source='demo'")
    cur.execute("DELETE FROM alerts WHERE source='demo'")
    cur.execute("DELETE FROM decision_events WHERE source='demo'")
    cur.execute("DELETE FROM audit_log WHERE source='demo'")
    cur.execute("DELETE FROM room_device_profiles WHERE source='demo'")
    cur.execute("DELETE FROM pilot_observations WHERE source='demo'")
    cur.execute("DELETE FROM accuracy_spot_checks WHERE source='demo'")
    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()
    print("Cleared existing demo data successfully.")


def seed_demo_data(con):
    """Idempotently seed 30 days of realistic data."""
    ensure_schema_migrations(con)
    cur = con.cursor()

    # 1. Update/Ensure rooms
    for spec in ROOM_SPECS:
        existing = cur.execute("SELECT id FROM rooms WHERE room_code=?", (spec["code"],)).fetchone()
        if existing:
            cur.execute("""UPDATE rooms SET name=?, capacity=?, block=?, floor=?,
                           data_source=? WHERE room_code=?""",
                        (spec["name"], spec["capacity"], spec["block"], spec["floor"],
                         "VIRTUAL DEMO" if spec["code"] == "R11" else "SIMULATED", spec["code"]))
        else:
            cur.execute("""INSERT INTO rooms (room_code, name, capacity, block, floor,
                           data_source, occupied, operating_status, estimated_power_kw)
                           VALUES (?, ?, ?, ?, ?, ?, 0, 'OFF', 0.05)""",
                        (spec["code"], spec["name"], spec["capacity"], spec["block"], spec["floor"],
                         "VIRTUAL DEMO" if spec["code"] == "R11" else "SIMULATED"))
    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()

    # 2. Check if demo readings already seeded (idempotency check)
    existing_count = cur.execute("SELECT COUNT(*) FROM energy_readings WHERE source='demo'").fetchone()[0]
    if existing_count > 0:
        print(f"Demo data already present ({existing_count} readings). To re-seed, run with --clear.")
        return

    # Map room_code -> id
    room_map = {r[0]: r[1] for r in cur.execute("SELECT room_code, id FROM rooms").fetchall()}

    now = datetime.datetime.now()
    start_date = now - datetime.timedelta(days=30)

    FAN_KW = (2 * 75.0) / 1000.0        # 0.15 kW
    LIGHT_KW = (4 * 20.0) / 1000.0      # 0.08 kW
    PROJ_KW = 250.0 / 1000.0            # 0.25 kW
    STANDBY_KW = 50.0 / 1000.0          # 0.05 kW
    ACTIVE_KW = FAN_KW + LIGHT_KW + PROJ_KW + STANDBY_KW # 0.53 kW

    occ_rows = []
    energy_rows = []
    decision_rows = []
    alert_rows = []
    audit_rows = []

    print("Generating 30 days of timetable occupancy and energy readings...")

    # Iterate hourly over 30 days
    current_time = start_date.replace(minute=0, second=0, microsecond=0)
    while current_time <= now:
        hour = current_time.hour
        weekday = current_time.weekday() # 0-4 weekday, 5-6 weekend
        is_weekday = weekday < 5
        ts_str = current_time.isoformat(" ")

        for spec in ROOM_SPECS:
            code = spec["code"]
            room_id = room_map[code]

            # Timetable: class between 9:00 and 17:00, lunch dip at 12:00-13:00
            if spec.get("privacy_zone"):
                occupied = False
                count = 0
            elif is_weekday and 9 <= hour < 17:
                is_lunch = (12 <= hour < 13)
                if is_lunch:
                    occupied = (random.random() < 0.25)
                    count = random.randint(2, 6) if occupied else 0
                else:
                    occupied = (random.random() < 0.85)
                    count = random.randint(min(12, spec["capacity"]), max(1, spec["capacity"])) if occupied else 0
            else:
                occupied = (random.random() < 0.05)
                count = random.randint(1, 4) if occupied else 0

            occ_rows.append((room_id, int(occupied), count, 0.95, ts_str, "demo"))

            # Energy calculation with virtual relay
            if occupied:
                p_kw = ACTIVE_KW + random.uniform(-0.02, 0.03)
                relay_state = "ON"
                state_str = "OCCUPIED"
                kwh = round(p_kw * 1.0, 4)
                w_lights = w_fans = w_proj = 0.0
                s_lights = s_fans = s_proj = 0.0
            else:
                # Virtual relay cuts off after delay: only standby load remains
                p_kw = STANDBY_KW
                relay_state = "OFF"
                state_str = "AUTO_CUT"
                kwh = round(p_kw * 1.0, 4)
                # Avoided waste compared to staying ON all day
                s_lights = round(LIGHT_KW * 1.0, 4)
                s_fans = round(FAN_KW * 1.0, 4)
                s_proj = round(PROJ_KW * 1.0, 4)
                w_lights = w_fans = w_proj = 0.0

            energy_rows.append((
                room_id, round(p_kw, 3), kwh, int(is_weekday and 9 <= hour < 17),
                ts_str, round(LIGHT_KW if occupied else 0, 4),
                round(FAN_KW if occupied else 0, 4),
                round(PROJ_KW if occupied else 0, 4),
                w_lights, w_fans, w_proj,
                s_lights, s_fans, s_proj, "demo"
            ))

            # Sample decision and audit events
            if hour in {9, 13} and occupied:
                decision_rows.append((room_id, "STANDBY", "OCCUPIED", "ON", "Occupancy detected", ts_str, "demo"))
                audit_rows.append((ts_str, "auto_occupied", room_id, "OFF", "ON", "demo", "Class session occupied", "virtual-relay"))
            elif hour in {12, 17} and not occupied:
                decision_rows.append((room_id, "OCCUPIED", "AUTO_CUT", "OFF", "Vacancy threshold exceeded", ts_str, "demo"))
                audit_rows.append((ts_str, "auto_vacant", room_id, "ON", "OFF", "demo", "All devices switched OFF automatically", "virtual-relay"))

        current_time += datetime.timedelta(hours=1)

    # Insert in batches
    cur.executemany("""INSERT INTO occupancy_readings (room_id, occupied, occupant_count, confidence, timestamp, source)
                       VALUES (?, ?, ?, ?, ?, ?)""", occ_rows)
    cur.executemany("""INSERT INTO energy_readings (room_id, power_kw, estimated_kwh, scheduled, timestamp,
                       lights_kwh, fans_kwh, projector_kwh, lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh,
                       lights_saved_kwh, fans_saved_kwh, projector_saved_kwh, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", energy_rows)
    cur.executemany("""INSERT INTO decision_events (room_id, previous_state, state, relay_state, reason, created_at, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""", decision_rows)
    cur.executemany("""INSERT INTO audit_log (timestamp, action, room_id, old_value, new_value, source, details, username)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", audit_rows)

    # Sample Alerts
    alert_samples = [
        (room_map["R01"], "WARNING", "VACANCY", "Potential energy waste (verify)", "RESOLVED", (now - datetime.timedelta(days=2)).isoformat(" "), "demo"),
        (room_map["R05"], "CRITICAL", "OVERCONSUMPTION", "Load exceeded baseline threshold", "RESOLVED", (now - datetime.timedelta(days=5)).isoformat(" "), "demo"),
        (room_map["R11"], "INFO", "HARDWARE", "Webcam connected via DirectShow", "RESOLVED", (now - datetime.timedelta(days=1)).isoformat(" "), "demo"),
    ]
    cur.executemany("""INSERT INTO alerts (room_id, severity, category, message, status, timestamp, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""", alert_samples)

    # 3. Seed Pilot Device Profiles for all 11 rooms (if empty)
    prof_count = cur.execute("SELECT COUNT(*) FROM room_device_profiles").fetchone()[0]
    if prof_count == 0:
        profiles = []
        for spec in ROOM_SPECS:
            rid = room_map[spec["code"]]
            profiles.append((rid, spec["fans"], 75.0, spec["lights"], 20.0, spec["projector"], 250.0, 50.0, "demo", now.isoformat(" ")))
        cur.executemany("""INSERT INTO room_device_profiles 
                           (room_id, fans_count, fan_watts, lights_count, light_watts, projectors_count, projector_watts, standby_watts, source, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", profiles)

    # 4. Seed 10 sample idle observations (before vs with system)
    obs_count = cur.execute("SELECT COUNT(*) FROM pilot_observations").fetchone()[0]
    if obs_count == 0:
        obs_rows = []
        for i in range(10):
            rid = room_map[ROOM_SPECS[i % len(ROOM_SPECS)]["code"]]
            obs_d = (now - datetime.timedelta(days=10 - i)).strftime("%Y-%m-%d")
            with_sys = 1 if i % 2 == 0 else 0
            idle_m = random.uniform(5.0, 15.0) if with_sys else random.uniform(35.0, 55.0)
            notes = "Autonomous relay cutoff observed" if with_sys else "Unattended lights/fans left running after class"
            obs_rows.append((rid, obs_d, round(idle_m, 1), with_sys, "demo", notes, (now - datetime.timedelta(days=10 - i)).isoformat(" ")))
        cur.executemany("""INSERT INTO pilot_observations (room_id, observed_date, idle_minutes, with_system, source, notes, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""", obs_rows)

    # 5. Seed 30 sample spot checks
    spot_count = cur.execute("SELECT COUNT(*) FROM accuracy_spot_checks").fetchone()[0]
    if spot_count == 0:
        spot_rows = []
        for i in range(30):
            rid = room_map[ROOM_SPECS[i % len(ROOM_SPECS)]["code"]]
            t_offset = now - datetime.timedelta(hours=i * 6)
            is_wrong = 1 if i == 7 else 0 # 1 wrongful cutoff out of 30 for realism
            sys_st = "OFF" if is_wrong else ("OCCUPIED" if i % 3 != 0 else "OFF")
            act_st = "OCCUPIED" if is_wrong else sys_st
            spot_rows.append((rid, t_offset.isoformat(" "), sys_st, act_st, is_wrong, "demo", "admin"))
        cur.executemany("""INSERT INTO accuracy_spot_checks (room_id, timestamp, system_state, actual_state, is_wrongful_cutoff, source, username)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""", spot_rows)

    # 6. Seed 25 sample relay gateway commands (with some retried or failed)
    relay_count = cur.execute("SELECT COUNT(*) FROM relay_command_log").fetchone()[0]
    if relay_count == 0:
        relay_rows = []
        devices = ["relay_lights", "relay_fans", "relay_projector"]
        for i in range(25):
            rid = room_map[ROOM_SPECS[i % len(ROOM_SPECS)]["code"]]
            t_offset = now - datetime.timedelta(hours=i * 2)
            dev = devices[i % 3]
            req_st = "OFF" if i % 2 == 0 else "ON"
            status = "SUCCESS"
            retries = 0
            err_details = None
            latency = round(random.uniform(15.0, 48.0), 1)
            if i == 5:
                status = "RETRY"
                retries = 1
                latency = 85.4
            elif i == 12:
                status = "FAILED"
                retries = 3
                latency = 120.0
                err_details = "Simulated network timeout during handshake"
            relay_rows.append((t_offset.isoformat(" "), rid, dev, req_st, "virtual", status, latency, retries, err_details))
        cur.executemany("""INSERT INTO relay_command_log (timestamp, room_id, device, requested_state, driver, status, latency_ms, retry_count, error_details)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", relay_rows)

    # Ensure demo users exist
    from werkzeug.security import generate_password_hash
    users = [
        ("admin", "local-development-password", "admin"),
        ("faculty_demo", "faculty123", "faculty"),
        ("viewer_demo", "viewer123", "viewer")
    ]
    for uname, pw, role in users:
        u_exist = cur.execute("SELECT id FROM users WHERE username=?", (uname,)).fetchone()
        if not u_exist:
            cur.execute("INSERT INTO users (username, password_hash, role, active) VALUES (?, ?, ?, 1)",
                        (uname, generate_password_hash(pw), role))

    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()
    print(f"Demo seeding complete! Seeded {len(occ_rows)} occupancy rows, {len(energy_rows)} energy rows across 30 days.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed realistic demo data into CampusPulse DB.")
    parser.add_argument("--clear", action="store_true", help="Clear only rows tagged source='demo'")
    args = parser.parse_args()

    con = sqlite3.connect(DB_PATH)
    if args.clear:
        clear_demo_data(con)
    else:
        seed_demo_data(con)
    con.close()


def ensure_rooms(con):
    """Idempotently ensure all 14 rooms (including R12-R14 privacy zones) and their device profiles exist."""
    cur = con.cursor() if hasattr(con, "cursor") else con
    now_iso = datetime.datetime.now().isoformat(" ")
    for spec in ROOM_SPECS:
        existing = cur.execute("SELECT id FROM rooms WHERE room_code=?", (spec["code"],)).fetchone()
        if not existing:
            cur.execute("""INSERT INTO rooms (room_code, name, capacity, block, floor,
                           data_source, room_type, camera_enabled, privacy_zone, control_mode,
                           occupied, operating_status, estimated_power_kw)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'OFF', 0.05)""",
                        (spec["code"], spec["name"], spec["capacity"], spec["block"], spec["floor"],
                         "PRIVACY_MANUAL" if spec.get("privacy_zone") else ("VIRTUAL DEMO" if spec["code"] == "R11" else "SIMULATED"),
                         spec.get("room_type", "classroom"), spec.get("camera_enabled", 1),
                         spec.get("privacy_zone", 0), spec.get("control_mode", "AUTO")))
    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()
    room_map = {r[1]: r[0] for r in cur.execute("SELECT id, room_code FROM rooms").fetchall()}
    for spec in ROOM_SPECS:
        rid = room_map.get(spec["code"])
        if rid and not cur.execute("SELECT id FROM room_device_profiles WHERE room_id=?", (rid,)).fetchone():
            cur.execute("""INSERT INTO room_device_profiles
                           (room_id, fans_count, fan_watts, lights_count, light_watts,
                            projectors_count, projector_watts, standby_watts, ac_count, ac_watts, source, updated_at)
                           VALUES (?, ?, 75.0, ?, 20.0, ?, 250.0, 50.0, ?, 1500.0, 'demo', ?)""",
                        (rid, spec.get("fans", 2), spec.get("lights", 4), spec.get("projector", 1), spec.get("ac", 1), now_iso))
    cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()


def top_up_demo_data(con, now=None):
    """Fill any gap between the latest source='demo' reading and now (idempotent, never touches live/pilot/real)."""
    ensure_rooms(con)
    cur = con.cursor() if hasattr(con, "cursor") else con
    now_dt = now or datetime.datetime.now()
    row = cur.execute("SELECT MAX(timestamp) FROM energy_readings WHERE source='demo'").fetchone()
    max_ts_str = row[0] if row else None
    if max_ts_str:
        try:
            last_dt = datetime.datetime.fromisoformat(str(max_ts_str).replace("T", " "))
            if (now_dt - last_dt).total_seconds() < 6 * 3600:
                return 0
            start_dt = last_dt + datetime.timedelta(minutes=15)
        except Exception:
            start_dt = now_dt - datetime.timedelta(days=2)
    else:
        start_dt = now_dt - datetime.timedelta(days=2)

    room_rows = cur.execute("SELECT id, room_code, capacity, privacy_zone FROM rooms").fetchall()
    e_rows, o_rows = [], []
    t = start_dt
    while t <= now_dt:
        is_wk = t.weekday() < 5
        hr = t.hour
        in_class = is_wk and (9 <= hr < 17) and not (12 <= hr < 13)
        for rid, code, cap, priv in room_rows:
            cap_i = max(1, int(cap or 30))
            if priv or not in_class:
                occ = 0
                cnt = 0
                p_kw = 0.05
            else:
                occ = 1
                cnt = max(1, min(cap_i, round(cap_i * random.uniform(0.3, 0.85))))
                p_kw = round(0.85 + random.uniform(-0.05, 0.08), 3)
            ts = t.strftime("%Y-%m-%d %H:%M:%S")
            o_rows.append((rid, occ, cnt, 0.95, ts, "demo"))
            e_rows.append((rid, p_kw, round(p_kw * 0.25, 4), int(in_class), ts,
                           0.08 if occ else 0.0, 0.15 if occ else 0.0, 0.25 if occ else 0.0,
                           0.0, 0.0, 0.0, 0.0 if occ else 0.08, 0.0 if occ else 0.15, 0.0 if occ else 0.25, "demo"))
        step = datetime.timedelta(minutes=15) if (now_dt - t).total_seconds() <= 86400 else datetime.timedelta(hours=1)
        t += step

    if e_rows:
        cur.executemany("""INSERT INTO occupancy_readings (room_id, occupied, occupant_count, confidence, timestamp, source)
                           VALUES (?, ?, ?, ?, ?, ?)""", o_rows)
        cur.executemany("""INSERT INTO energy_readings
                           (room_id, power_kw, estimated_kwh, scheduled, timestamp,
                            lights_kwh, fans_kwh, projector_kwh,
                            lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh,
                            lights_saved_kwh, fans_saved_kwh, projector_saved_kwh, source)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", e_rows)
        cur.execute("UPDATE rooms SET privacy_zone=1, camera_enabled=0, control_mode='PRIVACY_MANUAL' WHERE room_code IN ('R12','R13','R14')")
    con.commit()
    return len(e_rows)
