def classify_room(occupied, scheduled, confidence=1.0, vacancy_seconds=0,
                  vacancy_threshold=600):
    if confidence <= 0:
        return "CAMERA_UNAVAILABLE"
    if occupied:
        return "OCCUPIED"
    if scheduled:
        return "EMPTY_SCHEDULED"
    if vacancy_seconds >= vacancy_threshold:
        return "WARNING_ACTIVE"
    return "VACANCY_PENDING"


def occupancy_status():
    return {"status": "operational", "states": [
        "OCCUPIED", "EMPTY_SCHEDULED", "EMPTY_UNSCHEDULED",
        "VACANCY_PENDING", "WARNING_ACTIVE", "AUTO_CUT",
        "MANUAL_OVERRIDE", "CAMERA_UNAVAILABLE",
    ]}
