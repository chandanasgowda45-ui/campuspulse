from datetime import datetime
import math

import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import mean_absolute_error


FEATURES = ["hour", "day_of_week", "scheduled", "temperature",
            "room_number", "occupancy",
            "previous_power", "solar"]


def forecast_status():
    return {"status": "operational", "message": "Forecast model trains when readings exist",
            "features": FEATURES}


def _frame(db):
    rows = db.execute("""
        SELECT e.room_id, e.power_kw, e.timestamp, e.scheduled,
               o.occupied, s.generation_kw
        FROM energy_readings e
        LEFT JOIN occupancy_readings o ON o.room_id = e.room_id
            AND o.timestamp = e.timestamp
        LEFT JOIN solar_generation_estimates s ON s.room_id = e.room_id
            AND s.timestamp = e.timestamp
        ORDER BY e.timestamp
    """).fetchall()
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame([dict(row) for row in rows])
    times = pd.to_datetime(frame["timestamp"], format="mixed")
    frame["hour"] = times.dt.hour
    frame["weekday"] = times.dt.dayofweek
    frame["day_of_week"] = frame["weekday"]
    frame["temperature"] = 22.0 + 7.0 * frame["hour"].apply(
        lambda hour: math.sin((hour - 6) / 24 * 2 * math.pi)
    )
    frame["room_number"] = frame["room_id"]
    def _to_int(value):
        if not pd.notna(value):
            return 0
        if isinstance(value, str):
            return 0 if value.lower() in {"false", "0", ""} else 1
        return int(value)

    frame["scheduled"] = [_to_int(v) for v in frame["scheduled"]]
    frame["occupancy"] = [_to_int(v) for v in frame["occupied"]]
    frame["previous_power"] = frame.groupby("room_id")["power_kw"].shift(1)
    frame["solar"] = [
        float(value) if pd.notna(value) else 0.0
        for value in frame["generation_kw"]
    ]
    return frame.dropna(subset=["previous_power"])


def train_and_forecast(db, room_id=None):
    frame = _frame(db)
    if room_id is not None:
        frame = frame[frame["room_id"] == room_id]
    if len(frame) < 8:
        return {
            "status": "insufficient_data", "samples": len(frame),
            "mae": None, "model_mae": None, "baseline_mae": None,
            "training_samples": 0, "testing_samples": 0,
            "model_beats_baseline": False,
        }
    frame = frame.sort_values("timestamp")
    timestamps = sorted(frame["timestamp"].drop_duplicates())
    test_hours = 7 * 24
    cutoff_index = max(1, len(timestamps) - test_hours)
    cutoff = timestamps[cutoff_index]
    training = frame[frame["timestamp"] < cutoff]
    test = frame[frame["timestamp"] >= cutoff]
    if len(training) < 4 or len(test) < 1:
        split = max(4, math.floor(len(frame) * 0.8))
        training = frame.iloc[:split]
        test = frame.iloc[split:]
    split = len(training)
    if split >= len(frame) or len(test) < 1:
        split = len(frame) - 1
        training = frame.iloc[:split]
        test = frame.iloc[split:]
    model = ExtraTreesRegressor(
        n_estimators=160,
        random_state=42,
        min_samples_leaf=2,
    )
    model.fit(training[FEATURES], training["power_kw"])
    predicted = model.predict(test[FEATURES])
    mae = float(mean_absolute_error(test["power_kw"], predicted))
    baseline_mae = float(mean_absolute_error(test["power_kw"], test["previous_power"]))
    latest = frame.iloc[-1]
    next_features = pd.DataFrame([latest[FEATURES].to_dict()])
    next_features.loc[0, "hour"] = (int(latest["hour"]) + 1) % 24
    next_value = float(model.predict(next_features[FEATURES])[0])
    return {
        "status": "operational",
        "samples": len(frame),
        "mae": round(mae, 4),
        "model_mae": round(mae, 4),
        "baseline_mae": round(baseline_mae, 4),
        "model_beats_baseline": mae < baseline_mae,
        "training_samples": split,
        "testing_samples": len(test),
        "predicted_kw": round(next_value, 3),
        "prediction_timestamp": datetime.now().isoformat(timespec="seconds"),
        "actual_kw": round(float(latest["power_kw"]), 3),
    }
