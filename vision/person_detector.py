def detect_people(frame=None, model=None):
    if frame is None:
        return {"count": 0, "confidence": 0.0, "status": "no_frame"}
    if model is None:
        return {"count": 0, "confidence": 0.0, "status": "fallback_simulation"}
    detections = model(frame)
    count = sum(1 for detection in detections if getattr(detection, "class_id", None) == 0)
    return {"count": count, "confidence": 1.0 if count else 0.8, "status": "yolo"}
