"""
Camera / YOLO detection background worker.

Reads CAMERA_MODE (live | simulated) and WEBCAM_INDEX from the env / app config.
In live mode it opens a camera, loads YOLOv8-nano and writes person counts
into occupancy_readings for room R11.
In simulated mode (or when the camera or model cannot be loaded) it generates
realistic time-of-day occupancy counts so the rest of the app works identically.
"""

import logging
import math
import os
import platform
import random
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared state readable by /api/camera/status
# ---------------------------------------------------------------------------
_state = {
    "connected": False,
    "mode": "initialising",       # live | simulated
    "backend": "None",
    "frames_captured": 0,
    "last_frame_age_seconds": None,
    "fps": 0.0,
    "people_count": 0,
    "last_error": None,
    "camera_open": False,
    "model_loaded": False,
    "last_frame_time": None,
    "last_people_count": 0,
    "started": False,
}
_state_lock = threading.Lock()

_frame_lock = threading.Lock()
_latest_jpeg = None
_reconnect_requested = False


def get_camera_state():
    with _state_lock:
        s = dict(_state)
        # Compute dynamic age
        if s.get("last_frame_time_ts"):
            s["last_frame_age_seconds"] = round(time.time() - s["last_frame_time_ts"], 1)
        else:
            s["last_frame_age_seconds"] = None
        s["connected"] = bool(s.get("camera_open"))
        s["people_count"] = int(s.get("last_people_count", 0))
        return s


def get_latest_jpeg():
    with _frame_lock:
        return _latest_jpeg


def _set_latest_jpeg(jpeg_bytes):
    global _latest_jpeg
    with _frame_lock:
        _latest_jpeg = jpeg_bytes


def _set(key, value):
    with _state_lock:
        _state[key] = value


def request_camera_reconnect():
    """Trigger the worker to close any active capture and re-open the camera."""
    global _reconnect_requested
    _reconnect_requested = True
    print("Camera: Reconnect requested by user/API", flush=True)


# ---------------------------------------------------------------------------
# Simulated occupancy helpers
# ---------------------------------------------------------------------------

def _simulated_count(now: datetime, capacity: int = 25) -> int:
    """Return a realistic person count based on the current time of day."""
    hour = now.hour + now.minute / 60.0
    weekday = now.weekday()  # 0=Mon .. 6=Sun

    if weekday >= 5:  # weekend
        base = 0.0
    elif 8 <= hour < 18:  # class hours
        peak1 = math.exp(-0.5 * ((hour - 10.5) / 1.5) ** 2)
        peak2 = math.exp(-0.5 * ((hour - 14.5) / 1.5) ** 2)
        base = max(peak1, peak2)
    elif 7 <= hour < 8:
        base = (hour - 7) * 0.3   # arriving
    elif 18 <= hour < 20:
        base = max(0, 0.3 * (1 - (hour - 18) / 2.0))  # leaving
    else:
        base = 0.0

    count = int(base * capacity * random.uniform(0.6, 1.0))
    count = max(0, count + random.randint(-1, 1))
    return min(count, capacity)


# ---------------------------------------------------------------------------
# Worker loop
# ---------------------------------------------------------------------------

def _try_open_camera(preferred_index: int):
    """Try to open camera with explicit logging requested."""
    import cv2
    backends = []
    if platform.system() == "Windows":
        backends.append((cv2.CAP_DSHOW, "CAP_DSHOW"))
        backends.append((cv2.CAP_ANY, "CAP_ANY"))
    else:
        backends.append((cv2.CAP_ANY, "CAP_ANY"))

    indices = [preferred_index]
    if 0 not in indices:
        indices.append(0)

    last_fail_reason = "No video devices responded"
    for idx in indices:
        for backend_id, backend_name in backends:
            print(f"Camera: opening index={idx} backend={backend_name}", flush=True)
            try:
                cap = cv2.VideoCapture(idx, backend_id)
                if cap.isOpened():
                    ret, frame = cap.read()
                    if ret and frame is not None and frame.size > 0:
                        h, w = frame.shape[:2]
                        print(f"Camera: CONNECTED frame={w}x{h}", flush=True)
                        _set("backend", backend_name)
                        return cap, idx, backend_name
                    else:
                        last_fail_reason = f"cap.read returned ret={ret}"
                else:
                    last_fail_reason = "isOpened returned False"
                cap.release()
            except Exception as e:
                last_fail_reason = str(e)
                print(f"Camera: FAILED reason={e}", flush=True)

    print(f"Camera: FAILED reason={last_fail_reason}", flush=True)
    print("Camera: retrying in 3s", flush=True)
    return None, None, None


def _load_yolo(base_dir: Path):
    """Load YOLOv8-nano. Returns model or None."""
    weights = base_dir / "yolov8n.pt"
    if not weights.exists():
        logger.warning("YOLO weights not found at %s — falling back to simulated mode", weights)
        _set("last_error", f"yolov8n.pt not found at {weights}")
        return None
    try:
        from ultralytics import YOLO
        model = YOLO(str(weights))
        logger.info("YOLO model loaded from %s", weights)
        return model
    except Exception as exc:
        logger.warning("Failed to load YOLO model: %s — falling back to simulated mode", exc)
        _set("last_error", f"YOLO load error: {exc}")
        return None


def _generate_placeholder_jpeg(text="No camera feed (simulated mode)"):
    """Generate a clean dark placeholder JPEG image with status text."""
    import cv2
    import numpy as np
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    img[:] = (20, 20, 26)  # dark background

    # Border
    cv2.rectangle(img, (10, 10), (630, 470), (45, 45, 60), 2)
    
    # Text
    cv2.putText(img, "CampusPulse Vision Preview", (30, 50),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (54, 215, 189), 2, cv2.LINE_AA)
    
    cv2.putText(img, text, (30, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (200, 200, 200), 2, cv2.LINE_AA)
    
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cv2.putText(img, timestamp, (30, 440),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (120, 120, 140), 1, cv2.LINE_AA)
    
    ret, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes() if ret else None


def _is_simulated_mode() -> bool:
    import os
    cam_mode = os.getenv("CAMERA_MODE", "").strip().lower()
    enable_webcam = os.getenv("ENABLE_WEBCAM", "true").strip().lower()
    return cam_mode == "simulated" or enable_webcam in {"false", "0", "no", "off"}


def _worker(app, interval: float, room_code: str, preferred_index: int):
    """Background thread function with automatic reconnection and live simulation sync."""
    global _reconnect_requested
    if _is_simulated_mode():
        _set("started", True)
        _set("status", "simulated")
        return
    import cv2
    base_dir = Path(app.root_path)
    _set("started", True)

    cap = None
    model = _load_yolo(base_dir)
    if model:
        _set("model_loaded", True)

    last_db_time = 0.0
    last_yolo_time = 0.0
    last_reconnect_attempt = 0.0
    consecutive_read_failures = 0
    cached_boxes = []
    current_count = 0
    current_conf = 0.0

    # Heartbeat and FPS tracking
    total_frames = 0
    heartbeat_frames = 0
    last_heartbeat_time = time.time()

    while True:
        try:
            now = datetime.now()
            now_ts = time.time()
            timestamp = now.isoformat(timespec="seconds")
            camera_mode_env = os.getenv("CAMERA_MODE", "live").lower()

            # Handle user requested reconnect
            if _reconnect_requested:
                _reconnect_requested = False
                if cap:
                    try:
                        cap.release()
                    except Exception:
                        pass
                    cap = None
                last_reconnect_attempt = 0.0  # trigger immediate retry

            # Attempt camera connection if not currently open and mode allows live
            if camera_mode_env != "simulated" and (cap is None or not cap.isOpened()):
                if now_ts - last_reconnect_attempt >= 3.0:
                    last_reconnect_attempt = now_ts
                    cap, opened_idx, backend_name = _try_open_camera(preferred_index)
                    if cap and cap.isOpened():
                        _set("camera_open", True)
                        _set("connected", True)
                        _set("mode", "live")
                        _set("last_error", None)
                        # Immediately capture and encode first frame so preview is instantly available
                        try:
                            ret, first_frame = cap.read()
                            if ret and first_frame is not None:
                                r_enc, b_enc = cv2.imencode(".jpg", first_frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                                if r_enc:
                                    _set_latest_jpeg(b_enc.tobytes())
                        except Exception:
                            pass
                    else:
                        _set("camera_open", False)
                        _set("connected", False)
                        _set("mode", "simulated")
                        _set("last_error", "No camera accessible; retrying every 3s")

            # Read frame if camera is open
            if cap and cap.isOpened() and camera_mode_env != "simulated":
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    consecutive_read_failures = 0
                    total_frames += 1
                    heartbeat_frames += 1
                    _set("camera_open", True)
                    _set("connected", True)
                    _set("mode", "live")
                    _set("last_frame_time", timestamp)
                    _set("last_frame_time_ts", now_ts)
                    _set("frames_captured", total_frames)
                    _set("last_error", None)

                    # Run YOLO person detection every interval
                    if model and (now_ts - last_yolo_time >= interval or not cached_boxes):
                        try:
                            results = model(frame, verbose=False)
                            new_boxes = []
                            new_count = 0
                            new_conf = 0.0
                            for r in results:
                                for box in r.boxes:
                                    if int(box.cls[0]) == 0:  # 0 is person in COCO
                                        new_count += 1
                                        c = float(box.conf[0])
                                        new_conf = max(new_conf, c)
                                        coords = box.xyxy[0].cpu().numpy().astype(int)
                                        new_boxes.append((coords, c))
                            cached_boxes = new_boxes
                            current_count = new_count
                            current_conf = new_conf
                            last_yolo_time = now_ts
                            _set("last_people_count", current_count)
                            _set("people_count", current_count)
                        except Exception as yolo_err:
                            logger.warning("YOLO inference warning: %s", yolo_err)

                    # Annotate frame with current bounding boxes
                    annotated = frame.copy()
                    for (x1, y1, x2, y2), conf_val in cached_boxes:
                        cv2.rectangle(annotated, (x1, y1), (x2, y2), (54, 215, 189), 2)
                        label = f"Person {conf_val:.2f}"
                        cv2.putText(annotated, label, (x1, max(20, y1 - 8)),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (54, 215, 189), 2, cv2.LINE_AA)

                    # Banner
                    banner_text = f"LIVE CAMERA | People: {current_count} | Room {room_code}"
                    cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 34), (20, 20, 26), -1)
                    cv2.putText(annotated, banner_text, (10, 23),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (54, 215, 189), 2, cv2.LINE_AA)
                    cv2.putText(annotated, now.strftime("%H:%M:%S"), (annotated.shape[1] - 90, 23),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)

                    ret_enc, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if ret_enc:
                        _set_latest_jpeg(buf.tobytes())

                    # Optional desktop GUI preview window
                    if os.getenv("SHOW_CAMERA_WINDOW") == "1":
                        try:
                            cv2.imshow("Smart Classroom Camera", annotated)
                            if cv2.waitKey(1) & 0xFF == ord('q'):
                                cv2.destroyWindow("Smart Classroom Camera")
                                os.environ["SHOW_CAMERA_WINDOW"] = "0"
                                print("Camera desktop preview window closed by user ('q')", flush=True)
                        except Exception as gui_err:
                            os.environ["SHOW_CAMERA_WINDOW"] = "0"
                            logger.warning("Camera preview GUI disabled: %s", gui_err)
                else:
                    consecutive_read_failures += 1
                    if consecutive_read_failures >= 5:
                        try:
                            cap.release()
                        except Exception:
                            pass
                        cap = None
                        _set("camera_open", False)
                        _set("connected", False)
                        _set("mode", "simulated")
                        _set("last_error", "Camera disconnected; retrying...")
                        print("Camera: FAILED reason=dropped consecutive frames. Re-opening...", flush=True)
                        print("Camera: retrying in 3s", flush=True)
                        current_count = _simulated_count(now)
                        current_conf = 0.9
                        _set("last_people_count", current_count)
                        _set("people_count", current_count)
                        _set_latest_jpeg(_generate_placeholder_jpeg("No camera feed (reconnecting...)"))
            else:
                # Simulated / placeholder mode
                _set("camera_open", False)
                _set("connected", False)
                _set("mode", "simulated")
                current_count = _simulated_count(now)
                current_conf = 0.9
                _set("last_people_count", current_count)
                _set("people_count", current_count)
                _set("last_frame_time", timestamp)
                _set_latest_jpeg(_generate_placeholder_jpeg(f"No camera feed (simulated mode) - People: {current_count}"))

            # Heartbeat print every 10 seconds
            if now_ts - last_heartbeat_time >= 10.0:
                elapsed_hb = now_ts - last_heartbeat_time
                fps = round(heartbeat_frames / elapsed_hb, 1) if elapsed_hb > 0 else 0.0
                _set("fps", fps)
                if _state.get("camera_open"):
                    print(f"Camera Heartbeat: frames={total_frames} fps={fps} people={current_count}", flush=True)
                heartbeat_frames = 0
                last_heartbeat_time = now_ts

            # Write to database every interval seconds
            if now_ts - last_db_time >= interval:
                last_db_time = now_ts
                with app.app_context():
                    from database.db import get_db
                    db = get_db()
                    room = db.execute(
                        "SELECT id FROM rooms WHERE room_code=?", (room_code,)
                    ).fetchone()
                    if room:
                        db.execute(
                            """INSERT INTO occupancy_readings
                               (room_id, occupied, occupant_count, confidence, timestamp)
                               VALUES (?, ?, ?, ?, ?)""",
                            (room["id"], int(current_count > 0), current_count, round(current_conf, 2), timestamp),
                        )
                        db.commit()
                    db.close()

        except Exception as exc:
            _set("last_error", str(exc))
            logger.error("Camera worker error: %s", exc, exc_info=True)

        time.sleep(0.12)


# ---------------------------------------------------------------------------
# Public API — called from app.py
# ---------------------------------------------------------------------------

def start_camera_worker(app, interval=2.0):
    """Start the camera worker background thread. Safe to call multiple times."""
    if _is_simulated_mode():
        with _state_lock:
            _state["started"] = True
            _state["status"] = "simulated"
        logger.info("Camera worker skipped (CAMERA_MODE=simulated / ENABLE_WEBCAM=false)")
        return
    with _state_lock:
        if _state["started"]:
            return
        _state["started"] = True

    preferred_index = app.config.get("WEBCAM_INDEX", 0)
    room_code = "R11"
    t = threading.Thread(
        target=_worker,
        args=(app, interval, room_code, preferred_index),
        daemon=True,
        name="camera-worker",
    )
    t.start()
    logger.info("Camera worker thread started (interval=%.1fs, room=%s)", interval, room_code)
