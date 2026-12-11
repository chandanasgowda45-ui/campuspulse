from datetime import datetime, timedelta
from ai_engine.decision_engine import decide_human_ai


def test_engine_level1_keep_on_override():
    res = decide_human_ai({"privacy_zone": True}, {"occupied": False}, override="KEEP_ON")
    assert res["relay"] == "ON" and res["mode"] == "MANUAL_HOLD"


def test_engine_level1_force_off_override():
    res = decide_human_ai({}, {"occupied": True}, override="FORCE_OFF")
    assert res["relay"] == "OFF" and res["mode"] == "MANUAL_HOLD"


def test_engine_level1_lock_off_override():
    res = decide_human_ai({}, {"occupied": True, "scheduled": True}, override="LOCK_OFF")
    assert res["relay"] == "OFF"


def test_engine_level1_manual_hold_active():
    now = datetime(2026, 12, 10, 10, 0)
    room = {"control_mode": "MANUAL_HOLD", "hold_until": (now + timedelta(minutes=20)).isoformat(" "), "operating_status": "ON"}
    res = decide_human_ai(room, {"occupied": False}, vacancy_seconds=900, now=now)
    assert res["mode"] == "MANUAL_HOLD" and res["relay"] == "ON" and res["hold_expired"] is False


def test_engine_level1_manual_hold_expired_resumes_ai():
    now = datetime(2026, 12, 10, 10, 0)
    room = {"control_mode": "MANUAL_HOLD", "hold_until": (now - timedelta(minutes=1)).isoformat(" "), "operating_status": "ON"}
    res = decide_human_ai(room, {"occupied": True}, now=now)
    assert res["hold_expired"] is True and res["mode"] == "AUTO" and res["relay"] == "ON"


def test_engine_level2_privacy_zone_ignores_occupancy():
    now = datetime(2026, 12, 10, 14, 0)
    room = {"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"}
    res = decide_human_ai(room, {"occupied": False}, vacancy_seconds=9999, now=now)
    assert res["mode"] == "PRIVACY_MANUAL" and res["relay"] == "ON"


def test_privacy_zone_without_closing_time_is_time_invariant():
    room = {"privacy_zone": True, "operating_status": "ON"}
    snapshot = {"occupied": None, "scheduled": False}

    morning = decide_human_ai(room, snapshot, now=datetime(2026, 12, 10, 9, 0))
    late_night = decide_human_ai(room, snapshot, now=datetime(2026, 12, 10, 23, 0))

    assert morning == late_night
    assert morning["mode"] == "PRIVACY_MANUAL"
    assert morning["relay"] == "ON"


def test_engine_level2_privacy_zone_closing_time_cutoff():
    now = datetime(2026, 12, 10, 18, 30)
    room = {"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"}
    res = decide_human_ai(room, {"occupied": True, "scheduled": True}, now=now)
    assert res["relay"] == "OFF" and res["state"] == "PRIVACY_CLOSING_OFF"


def test_engine_level3_timetable_guard_empty_room():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"control_mode": "AUTO"}, {"occupied": False, "scheduled": True}, now=now)
    assert res["state"] == "EMPTY_SCHEDULED" and res["relay"] == "ON"


def test_engine_level4_ai_occupied():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"control_mode": "AUTO"}, {"occupied": True, "scheduled": False}, now=now)
    assert res["mode"] == "AUTO" and res["relay"] == "ON"


def test_engine_level4_ai_vacant_monitoring():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"control_mode": "AUTO"}, {"occupied": False, "scheduled": False}, vacancy_seconds=60, now=now)
    assert res["mode"] == "AUTO" and res["relay"] == "ON"


def test_engine_level4_ai_vacant_warning_then_autocut():
    now = datetime(2026, 12, 10, 10, 0)
    r1 = decide_human_ai({"control_mode": "AUTO"}, {"occupied": False, "scheduled": False}, vacancy_seconds=600, now=now)
    assert r1["state"] == "WARNING"
    r2 = decide_human_ai({"control_mode": "AUTO"}, {"occupied": False, "scheduled": False}, previous_state="WARNING", vacancy_seconds=900, now=now)
    assert r2["state"] == "AUTO_CUT" and r2["relay"] == "OFF"


def test_engine_level5_ai_stale_boundary_30s_vs_31s():
    now = datetime(2026, 12, 10, 10, 0)
    r_ok = decide_human_ai({"control_mode": "AUTO"}, {"occupied": True}, ai_stale_seconds=30, now=now)
    assert r_ok["ai_offline"] is False
    r_off = decide_human_ai({"control_mode": "AUTO"}, {"occupied": True}, vacancy_seconds=600, ai_stale_seconds=31, now=now)
    assert r_off["ai_offline"] is True and r_off["relay"] == "OFF"


def test_engine_level5_camera_unavailable_waiting():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"control_mode": "AUTO", "operating_status": "ON"}, {"occupied": False, "camera_unavailable": True}, vacancy_seconds=100, now=now)
    assert res["ai_offline"] is True and res["state"] == "AI_OFFLINE" and res["relay"] == "ON"


def test_engine_invalid_hold_until_does_not_crash():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"control_mode": "MANUAL_HOLD", "hold_until": "not-a-date"}, {"occupied": True}, now=now)
    assert res["mode"] == "AUTO" and res["relay"] == "ON"


def test_engine_invalid_closing_time_does_not_crash():
    now = datetime(2026, 12, 10, 10, 0)
    res = decide_human_ai({"privacy_zone": True, "closing_time": "bad"}, {"occupied": False}, now=now)
    assert res["mode"] == "PRIVACY_MANUAL"


def test_occupancy_source_interface_swappable():
    class FakeOccupancySource:
        def get_occupancy(self, room):
            return {"occupied": True, "occupant_count": 5, "confidence": 1.0}
    src = FakeOccupancySource()
    snap = src.get_occupancy({"room_code": "R01"})
    assert snap["occupied"] is True and snap["occupant_count"] == 5


def test_password_policy_enforced():
    from auth import validate_password_policy
    ok1, _ = validate_password_policy("short")
    ok2, _ = validate_password_policy("password123")
    ok3, _ = validate_password_policy("StrongCampus#2026")
    assert ok1 is False and ok2 is False and ok3 is True


def test_privacy_zone_null_occupancy_within_schedule():
    from datetime import datetime
    from ai_engine.decision_engine import decide_human_ai
    res = decide_human_ai({"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"}, {"occupied": None, "scheduled": True}, now=datetime(2026, 12, 10, 11, 0))
    assert res["mode"] == "PRIVACY_MANUAL" and res["relay"] == "ON"


def test_privacy_zone_human_hold_defers_cutoff():
    from datetime import datetime, timedelta
    from ai_engine.decision_engine import decide_human_ai
    now = datetime(2026, 12, 10, 18, 45)
    room = {"privacy_zone": True, "control_mode": "MANUAL_HOLD", "hold_until": (now + timedelta(minutes=30)).isoformat(" "), "operating_status": "ON", "closing_time": "18:30"}
    res = decide_human_ai(room, {"occupied": None}, now=now)
    assert res["mode"] == "MANUAL_HOLD" and res["relay"] == "ON"


def test_privacy_zone_never_reads_camera_or_occupancy():
    from datetime import datetime
    from ai_engine.decision_engine import decide_human_ai
    res = decide_human_ai(
        {"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"},
        {"occupied": True, "camera_unavailable": True, "scheduled": False},
        ai_stale_seconds=999,
        now=datetime(2026, 12, 10, 12, 0),
    )
    assert res["mode"] == "PRIVACY_MANUAL"
    assert res["ai_offline"] is False
    assert res["relay"] == "ON"


def test_privacy_zone_pre_cutoff_warning():
    from datetime import datetime
    from ai_engine.decision_engine import decide_human_ai
    res = decide_human_ai(
        {"privacy_zone": True, "operating_status": "ON", "closing_time": "18:30"},
        {"occupied": None},
        now=datetime(2026, 12, 10, 18, 22),
    )
    assert res["state"] == "PRIVACY_CLOSING_WARNING"
    assert res["relay"] == "ON"
