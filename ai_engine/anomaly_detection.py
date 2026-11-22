import pandas as pd
from sklearn.ensemble import IsolationForest


def anomaly_status():
    return {"status": "operational", "model": "IsolationForest"}


def detect_anomalies(db, limit=50):
    rows = db.execute("""
        SELECT e.id, e.room_id, r.room_code, e.power_kw, e.timestamp,
               COALESCE(o.occupied, false) occupied,
               COALESCE(e.scheduled, false) scheduled
        FROM energy_readings e
        JOIN rooms r ON r.id = e.room_id
        LEFT JOIN occupancy_readings o ON o.room_id = e.room_id
            AND o.timestamp = e.timestamp
        ORDER BY e.timestamp DESC LIMIT :limit
    """, {"limit": limit}).fetchall()
    if len(rows) < 8:
        return []
    frame = pd.DataFrame([dict(row) for row in rows])
    values = frame[["power_kw", "occupied", "scheduled"]]
    model = IsolationForest(contamination="auto", random_state=42)
    frame["prediction"] = model.fit_predict(values)
    results = []
    for row in frame[frame["prediction"] == -1].itertuples():
        if not row.occupied and row.power_kw > 0.3:
            explanation = "High power while room is empty"
        elif not row.scheduled:
            explanation = "Consumption during an unscheduled period"
        else:
            explanation = "Unusual deviation from recent room usage"
        results.append({
            "room_code": row.room_code, "room_id": int(row.room_id),
            "power_kw": round(float(row.power_kw), 3),
            "timestamp": row.timestamp, "explanation": explanation,
            "severity": "HIGH" if row.power_kw > 2 else "MEDIUM",
        })
    return results
