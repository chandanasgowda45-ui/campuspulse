"""Control & room status business logic."""
from typing import Any, Dict


def compute_room_status(
    room: Dict[str, Any],
    devices: Dict[str, str],
    vacancy_seconds: int = 0,
    vacancy_threshold: int = 600,
) -> Dict[str, str]:
    """Single source of truth for room status, label, power_state, and mode."""
    mode = (room.get("control_mode") or ("PRIVACY_MANUAL" if room.get("privacy_zone") else "AUTO")).upper()
    power_state = "ON" if any(v == "ON" for v in (devices or {}).values()) else "OFF"
    occupied = bool(room.get("occupied"))
    if room.get("privacy_zone") or mode == "PRIVACY_MANUAL":
        return {"status": "privacy", "status_label": "Privacy zone", "power_state": power_state, "mode": "PRIVACY_MANUAL"}
    if room.get("ai_status") == "AI_OFFLINE":
        return {"status": "ai_offline", "status_label": "AI offline", "power_state": power_state, "mode": "AI_OFFLINE"}
    if not occupied and power_state == "OFF":
        return {"status": "saving", "status_label": "Saving", "power_state": "OFF", "mode": mode}
    if occupied and power_state == "ON":
        return {"status": "active", "status_label": "Active", "power_state": "ON", "mode": mode}
    if not occupied and power_state == "ON":
        if vacancy_seconds >= vacancy_threshold:
            return {"status": "wasting", "status_label": "Wasting", "power_state": "ON", "mode": mode}
        return {"status": "waiting", "status_label": "Waiting delay", "power_state": "ON", "mode": mode}
    return {"status": "attention", "status_label": "Waiting to switch ON", "power_state": "OFF", "mode": mode}


def user_can_control_room(db: Any, user: Any, room: Dict[str, Any]) -> bool:
    """Admin can control all rooms; attender only assigned rooms/blocks; others read-only."""
    if user.role == "admin":
        return True
    if user.role != "attender":
        return False
    rows = db.execute("SELECT room_id, block FROM user_rooms WHERE user_id=?", (user.id,)).fetchall()
    if not rows:
        return False
    for r in rows:
        if r["room_id"] == room["id"] or (r["block"] and r["block"] == room["block"]):
            return True
    return False
