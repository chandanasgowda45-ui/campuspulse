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
    state = classify_room(snapshot["occupied"], snapshot["scheduled"],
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
