import random
from datetime import datetime
from simulator.timetable import is_scheduled, timetable_status


def generate_room_snapshot(room, now=None):
    now = now or datetime.now()
    from config import Config
    if Config.MODE == "REAL":
        scheduled = is_scheduled(now, room["room_code"])
        _, next_class = timetable_status(now, room["room_code"])
    else:
        scheduled = 9 <= now.hour < 16 and now.weekday() < 5 and room["room_code"] != "R11"
        _, next_class = (False, False)
    in_hours = scheduled or (9 <= now.hour < 16 and now.weekday() < 5)
    lunch = 12 <= now.hour < 13
    if room["room_code"] == "R11":
        occupied = random.random() < 0.35 if in_hours else False
        count = random.randint(1, 8) if occupied else 0
    elif in_hours:
        occupied = random.random() < (0.25 if lunch else 0.68)
        cap = max(1, int(room.get("capacity") or 30))
        count = random.randint(min(8, cap), cap) if occupied else 0
    else:
        occupied = random.random() < 0.04
        count = 1 if occupied else 0
    base_power = float(room["estimated_power_kw"] or 0)
    idle_factor = 0.35 if scheduled else 0.12
    power = base_power * (idle_factor if not occupied else 0.55 + random.random() * 0.45)
    if random.random() < 0.025:
        power *= random.uniform(2.0, 3.2)
    solar = 0.0 if now.hour < 7 or now.hour >= 18 else round(random.uniform(0.08, 0.28), 2)
    return {
        "occupied": occupied,
        "occupant_count": count,
        "scheduled": scheduled,
        "operating_status": "ON" if occupied or scheduled else "STANDBY",
        "estimated_power_kw": round(power, 2),
        "estimated_solar_kw": solar,
        "data_source": room["data_source"],
        "timestamp": now.isoformat(timespec="seconds"),
        "next_class_within_10": next_class,
    }
