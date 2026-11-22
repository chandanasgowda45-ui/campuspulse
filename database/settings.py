SETTING_DEFAULTS = {
    "tariff_per_kwh": 8.0,
    "co2_kg_per_kwh": 0.71,
    "vacancy_timeout_minutes": 10.0,
    "warning_minutes_before_cutoff": 5.0,
    "occupancy_threshold": 0.5,
}

SETTING_RANGES = {
    "tariff_per_kwh": (0.0, 1000.0),
    "co2_kg_per_kwh": (0.0, 10.0),
    "vacancy_timeout_minutes": (0.0, 1440.0),
    "warning_minutes_before_cutoff": (0.0, 1440.0),
    "occupancy_threshold": (0.0, 1.0),
}


def load_settings(db):
    rows = db.execute("SELECT key, value FROM settings").fetchall()
    values = dict(SETTING_DEFAULTS)
    for row in rows:
        values[row["key"]] = float(row["value"])
    return values
