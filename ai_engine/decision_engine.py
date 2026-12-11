from ai_engine.occupancy_analysis import classify_room


def recommend_action(occupied, operating_status):
    if occupied:
        return "KEEP_ON"
    if operating_status == "ON":
        return "CONSIDER_STANDBY"
    return "KEEP_STANDBY"


def decide(snapshot, previous_state=None, vacancy_seconds=0, override=None,
           vacancy_threshold=600, warning_duration=300,
           occupancy_threshold=0.0):
    if override == "KEEP_ON":
        return {"state": "MANUAL_OVERRIDE", "relay": "ON", "reason": "Faculty Keep ON override"}
    if override in {"FORCE_OFF", "LOCK_OFF", "OFF"}:
        return {"state": "MANUAL_OVERRIDE", "relay": "OFF", "reason": "Attender/Admin Manual Lock OFF override"}
    if snapshot.get("confidence", 1.0) < occupancy_threshold:
        return {"state": "CAMERA_UNAVAILABLE", "relay": "ON", "reason": "CAMERA_UNAVAILABLE; automatic cut-off blocked"}
    state = classify_room(snapshot.get("occupied", False), snapshot.get("scheduled", False),
                          snapshot.get("confidence", 1.0), vacancy_seconds,
                          vacancy_threshold)
    if snapshot.get("scheduled"):
        return {"state": "EMPTY_SCHEDULED", "relay": "ON", "reason": "scheduled class"}
    if state == "OCCUPIED":
        return {"state": state, "relay": "ON", "reason": "Occupancy detected"}
    if state == "EMPTY_SCHEDULED":
        return {"state": state, "relay": "ON", "reason": "scheduled class"}
    if state == "WARNING_ACTIVE":
        if previous_state == "WARNING" and vacancy_seconds >= vacancy_threshold + warning_duration:
            return {"state": "AUTO_CUT", "relay": "OFF", "reason": "Potential energy waste (verify)"}
        return {"state": "WARNING", "relay": "ON", "reason": "Potential energy waste (verify)"}
    return {"state": state, "relay": "ON", "reason": "Monitoring vacancy before cut-off"}


def decide_human_ai(room, snapshot, previous_state=None, vacancy_seconds=0,
                    override=None, vacancy_threshold=600, warning_duration=300,
                    now=None, ai_stale_seconds=0, scheduled=False):
    """
    Human + AI Partnership decision function with strict 5-level priority:
      1. Manual hold or lock (override or unexpired MANUAL_HOLD)
      2. Privacy-zone rules (PRIVACY_MANUAL: no camera/AI ever; optional closing_time)
      3. Timetable guard (scheduled class keeps room ON)
      4. AI occupancy decision (when AI is online and fresh <= 30s)
      5. Fallback timetable rule when AI is offline (stale > 30s or camera unavailable)
    Returns dict with state, relay, reason, mode, hold_expired, ai_offline.
    """
    from datetime import datetime
    now_dt = now or datetime.now()
    control_mode = (room.get("control_mode") or "AUTO").upper()
    privacy_zone = bool(room.get("privacy_zone")) or control_mode == "PRIVACY_MANUAL"
    hold_expired = False

    # 1. Manual hold or lock
    if override == "KEEP_ON":
        return {"state": "MANUAL_OVERRIDE", "relay": "ON", "reason": "Manual Keep ON override",
                "mode": "MANUAL_HOLD", "hold_expired": False, "ai_offline": False}
    if override in {"FORCE_OFF", "LOCK_OFF", "OFF"}:
        return {"state": "MANUAL_OVERRIDE", "relay": "OFF", "reason": "Manual Lock OFF override",
                "mode": "MANUAL_HOLD", "hold_expired": False, "ai_offline": False}
    if control_mode == "MANUAL_HOLD":
        hold_until = room.get("hold_until")
        if hold_until:
            try:
                hu_dt = datetime.fromisoformat(str(hold_until)) if not isinstance(hold_until, datetime) else hold_until
                if now_dt < hu_dt:
                    return {"state": "MANUAL_HOLD", "relay": room.get("operating_status", "OFF"),
                            "reason": "Manual hold active; AI paused", "mode": "MANUAL_HOLD",
                            "hold_expired": False, "ai_offline": False}
                hold_expired = True
            except Exception:
                pass

    # 2. Privacy-zone rules (no camera, no AI ever)
    if privacy_zone:
        closing_time = room.get("closing_time")
        if closing_time:
            try:
                hh, mm = [int(x) for x in str(closing_time).split(":")[:2]]
                now_mins = now_dt.hour * 60 + now_dt.minute
                close_mins = hh * 60 + mm
                if now_mins >= close_mins:
                    return {"state": "PRIVACY_CLOSING_OFF", "relay": "OFF",
                            "reason": f"Privacy zone closing time ({closing_time}) reached",
                            "mode": "PRIVACY_MANUAL", "hold_expired": hold_expired, "ai_offline": False}
                if close_mins - 10 <= now_mins < close_mins:
                    return {"state": "PRIVACY_CLOSING_WARNING", "relay": room.get("operating_status", "ON"),
                            "reason": f"Privacy zone closing in {close_mins - now_mins}m ({closing_time})",
                            "mode": "PRIVACY_MANUAL", "hold_expired": hold_expired, "ai_offline": False}
            except Exception:
                pass
        return {"state": "PRIVACY_MANUAL", "relay": room.get("operating_status", "ON"),
                "reason": "Privacy zone: human control only (no camera/AI)",
                "mode": "PRIVACY_MANUAL", "hold_expired": hold_expired, "ai_offline": False}

    # 3. Timetable guard
    if scheduled or snapshot.get("scheduled"):
        return {"state": "EMPTY_SCHEDULED", "relay": "ON", "reason": "Scheduled class active",
                "mode": "AUTO", "hold_expired": hold_expired, "ai_offline": False}

    # 5. Fallback timetable rule when AI is offline (> 30s stale or camera unavailable)
    if ai_stale_seconds > 30 or snapshot.get("camera_unavailable"):
        if vacancy_seconds >= vacancy_threshold:
            return {"state": "AI_FALLBACK_OFF", "relay": "OFF",
                    "reason": "AI offline; timetable ended + vacancy delay exceeded",
                    "mode": "AI_OFFLINE", "hold_expired": hold_expired, "ai_offline": True}
        return {"state": "AI_OFFLINE", "relay": room.get("operating_status", "ON"),
                "reason": "AI offline; fallback waiting for vacancy delay",
                "mode": "AI_OFFLINE", "hold_expired": hold_expired, "ai_offline": True}

    # 4. AI occupancy decision
    res = decide(snapshot, previous_state=previous_state, vacancy_seconds=vacancy_seconds,
                 override=None, vacancy_threshold=vacancy_threshold, warning_duration=warning_duration)
    res["mode"] = "AUTO"
    res["hold_expired"] = hold_expired
    res["ai_offline"] = False
    return res
