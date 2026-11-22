import argparse
import math
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path
from sqlalchemy import create_engine, text


BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))


def temperature(hour):
    return round(22.0 + 7.0 * math.sin((hour - 6) / 24 * 2 * math.pi), 2)


def generate(db_path, weeks=8, seed=42, reset=False):
    random.seed(seed)
    engine = create_engine(f"sqlite:///{db_path}")
    connection = engine.connect()
    rooms = connection.execute(text("""
        SELECT id, room_code, capacity, estimated_power_kw
        FROM rooms WHERE room_code LIKE 'R%' AND room_code != 'R11'
        ORDER BY room_code
    """)).mappings().all()
    if reset and rooms:
        room_ids = [room["id"] for room in rooms]
        with engine.begin() as write_connection:
            for table in ("solar_generation_estimates",
                          "occupancy_readings", "energy_readings"):
                for room_id in room_ids:
                    write_connection.execute(
                        text(f"DELETE FROM {table} WHERE room_id=:room_id"),
                        {"room_id": room_id},
                    )

    end = datetime.now().replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(weeks=weeks)
    start = start - timedelta(hours=start.hour)

    for hour_offset in range(weeks * 7 * 24):
        timestamp = start + timedelta(hours=hour_offset)
        hour = timestamp.hour
        weekday = timestamp.weekday()
        scheduled = weekday < 5 and 9 <= hour < 17
        temp = temperature(hour)

        for room in rooms:
            capacity = room["capacity"]
            rated = float(room["estimated_power_kw"])
            occupancy_probability = 0.68 if scheduled else 0.04
            if 12 <= hour < 13:
                occupancy_probability *= 0.45
            occupied = random.random() < occupancy_probability
            count = random.randint(5, capacity) if occupied else 0

            occupied_factor = 0.55 + random.random() * 0.45 if occupied else 0.12
            temperature_factor = 1.0 + max(0.0, temp - 25.0) * 0.015
            noise = random.gauss(0.0, 0.06)
            power = max(0.08, rated * occupied_factor * temperature_factor + noise)
            estimated_kwh = power
            timestamp_text = timestamp.isoformat(timespec="seconds")

            connection.execute(text(
                """INSERT INTO occupancy_readings
                   (room_id, occupied, occupant_count, confidence, timestamp)
                   VALUES (:room_id, :occupied, :count, 1.0, :timestamp)"""
            ), {
                "room_id": room["id"], "occupied": int(occupied),
                "count": count, "timestamp": timestamp_text,
            })
            connection.execute(text(
                """INSERT INTO energy_readings
                   (room_id, power_kw, estimated_kwh, scheduled, timestamp,
                    lights_kwh, fans_kwh, projector_kwh,
                    lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh,
                    lights_saved_kwh, fans_saved_kwh, projector_saved_kwh)
                   VALUES (:room_id, :power, :estimated, :scheduled, :timestamp,
                    :lights, :fans, :projector, :lights_wasted, :fans_wasted,
                    :projector_wasted, 0, 0, 0)"""
            ), {
                "room_id": room["id"], "power": round(power, 3),
                "estimated": round(estimated_kwh, 4),
                "scheduled": int(scheduled), "timestamp": timestamp_text,
                "lights": round(estimated_kwh * 0.42, 4),
                "fans": round(estimated_kwh * 0.33, 4),
                "projector": round(estimated_kwh * 0.25, 4),
                "lights_wasted": round(estimated_kwh * 0.42, 4) if not occupied else 0.0,
                "fans_wasted": round(estimated_kwh * 0.33, 4) if not occupied else 0.0,
                "projector_wasted": round(estimated_kwh * 0.25, 4) if not occupied else 0.0,
            })
            generation = round(random.uniform(0.05, 0.28), 2) if 7 <= hour < 18 else 0.0
            connection.execute(text(
                """INSERT INTO solar_generation_estimates
                   (room_id, generation_kw, timestamp)
                   VALUES (:room_id, :generation, :timestamp)"""
            ), {
                "room_id": room["id"], "generation": generation,
                "timestamp": timestamp_text,
            })
    connection.commit()
    connection.close()
    engine.dispose()
    return len(rooms) * weeks * 7 * 24


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(BASE_DIR / "campuspulse.db"))
    parser.add_argument("--weeks", type=int, default=8)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--reset", action="store_true",
                        help="replace existing R01-R10 hourly training data")
    args = parser.parse_args()
    if args.weeks < 1:
        parser.error("--weeks must be at least 1")
    count = generate(args.db, args.weeks, args.seed, reset=args.reset)
    print(f"Generated {count} hourly room readings.")


if __name__ == "__main__":
    main()
