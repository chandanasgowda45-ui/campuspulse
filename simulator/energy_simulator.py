def estimate_savings(power_kw, interval_hours=0.5):
    """Estimate kWh avoided if standby load is removed; clearly simulation-only."""
    avoided_kw = max(power_kw - 0.12, 0)
    return round(avoided_kw * interval_hours, 3)


def reading_from_snapshot(room_id, snapshot, interval_hours=1 / 60):
    """Normalize a simulator snapshot for storage and analytics."""
    total_kwh = round(float(snapshot["estimated_power_kw"]) * interval_hours, 4)
    appliance_kwh = {
        "lights": round(total_kwh * 0.42, 4),
        "fans": round(total_kwh * 0.33, 4),
        "projector": round(total_kwh * 0.25, 4),
    }
    return {
        "room_id": room_id,
        "power_kw": round(float(snapshot["estimated_power_kw"]), 3),
        "estimated_kwh": round(float(snapshot["estimated_power_kw"]) * interval_hours, 4),
        "solar_kw": round(float(snapshot["estimated_solar_kw"]), 3),
        "occupied": bool(snapshot["occupied"]),
        "occupant_count": int(snapshot["occupant_count"]),
        "scheduled": bool(snapshot["scheduled"]),
        "timestamp": snapshot["timestamp"],
        "appliance_kwh": appliance_kwh,
    }
