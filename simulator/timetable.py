import csv
from datetime import datetime, timedelta
from pathlib import Path

TIMETABLE_PATH = Path(__file__).resolve().parent.parent / "timetable.csv"


def _room_number(room_code):
    if isinstance(room_code, (int, float)):
        return int(room_code)
    digits = "".join(ch for ch in str(room_code) if ch.isdigit())
    return int(digits) if digits else None


def timetable_status(now, room_code, csv_path=None, prestart_minutes=5):
    room_number = _room_number(room_code)
    if room_number is None or now.weekday() >= 5:
        return False, False

    # Check database timetable_entries first if available
    try:
        from database.db import get_db
        db = get_db()
        weekday = now.weekday()
        current_time_str = now.strftime("%H:%M")
        future_time_str = (now + timedelta(minutes=prestart_minutes)).strftime("%H:%M")
        
        # Query active entry for this room and weekday
        entry = db.execute("""
            SELECT t.start_time, t.end_time, t.course_name FROM timetable_entries t
            JOIN rooms r ON r.id = t.room_id
            WHERE r.room_code = :room AND t.weekday = :weekday
              AND t.start_time <= :cur AND t.end_time > :cur
        """, {"room": room_code, "weekday": weekday, "cur": current_time_str}).fetchone()
        
        if entry:
            return True, False

        # Check pre-start window
        upcoming = db.execute("""
            SELECT t.start_time FROM timetable_entries t
            JOIN rooms r ON r.id = t.room_id
            WHERE r.room_code = :room AND t.weekday = :weekday
              AND t.start_time > :cur AND t.start_time <= :fut
        """, {"room": room_code, "weekday": weekday, "cur": current_time_str, "fut": future_time_str}).fetchone()
        if upcoming:
            return False, True
    except Exception:
        pass

    path = Path(csv_path) if csv_path else TIMETABLE_PATH
    if not path.exists():
        return False, False
    scheduled_now = False
    next_soon = False
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                if int(str(row["classroom"]).strip()) != room_number:
                    continue
                start = datetime.strptime(row["start_time"].strip(), "%H:%M").time()
                end = datetime.strptime(row["end_time"].strip(), "%H:%M").time()
            except (KeyError, TypeError, ValueError):
                continue
            today_start = now.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
            today_end = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
            if today_start <= now < today_end:
                scheduled_now = True
            if now <= today_start <= now + timedelta(minutes=prestart_minutes):
                next_soon = True
    return scheduled_now, next_soon



def is_scheduled(now, room_code):
    scheduled, _ = timetable_status(now, room_code)
    return scheduled
