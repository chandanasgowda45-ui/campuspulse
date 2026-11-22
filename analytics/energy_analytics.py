def summarize_energy(rows):
    if not rows:
        return {"estimated_kwh": 0, "estimated_saved_kwh": 0}
    total = sum(row["estimated_kwh"] for row in rows)
    return {"estimated_kwh": round(total, 2), "estimated_saved_kwh": round(total * 0.12, 2)}
