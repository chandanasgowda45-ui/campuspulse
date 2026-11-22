def create_alert_payload(room_code, message):
    return {"room": room_code, "message": "Potential energy waste (verify)", "status": "OPEN",
            "severity": "WARNING", "category": "SYSTEM"}


def should_notify(existing_alerts, room_code, category):
    return not any(a["room_id"] == room_code and a["category"] == category
                   and a["status"] == "OPEN" for a in existing_alerts)
