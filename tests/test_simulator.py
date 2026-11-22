from simulator.room_simulator import generate_room_snapshot
from datetime import datetime
from simulator.timetable import timetable_status


def test_snapshot_is_simulation_shape():
    snapshot = generate_room_snapshot({"room_code": "R01", "capacity": 40,
                                       "estimated_power_kw": 1.5,
                                       "data_source": "SIMULATED"})
    assert "operating_status" in snapshot
    assert "estimated_power_kw" in snapshot
    assert snapshot["data_source"] == "SIMULATED"


def test_timetable_status_during_class():
    assert timetable_status(datetime(2026, 11, 18, 9, 30), "R01") == (True, False)


def test_timetable_status_five_minutes_before_class():
    assert timetable_status(datetime(2026, 11, 18, 8, 55), "R01") == (False, True)


def test_timetable_status_after_class():
    assert timetable_status(datetime(2026, 11, 18, 10, 1), "R01") == (False, False)


def test_timetable_status_weekend():
    assert timetable_status(datetime(2026, 11, 21, 9, 30), "R01") == (False, False)


def test_timetable_status_missing_file(tmp_path):
    missing = tmp_path / "missing.csv"
    assert timetable_status(datetime(2026, 11, 18, 9, 30), "R01", missing) == (False, False)
