"""Camera + YOLO person detection + occupancy + decision + logging.
Run:  python main.py      (press Q in the video window to quit)
"""
import csv
import json
import os
import time
from collections import deque
from datetime import datetime

import cv2
from ultralytics import YOLO

from config import settings as S
from timetable import class_state
from decision import decide
from appliances import light_status, FanEstimator

EVENT_HEADER = ["timestamp", "room", "people_count", "occupancy", "decision",
                "empty_duration_seconds", "lights", "fans"]
ALERT_HEADER = ["timestamp", "room", "decision", "class_end", "empty_minutes",
                "lights", "fans", "acknowledged"]


def ensure_csv(path, header):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        with open(path, "w", newline="") as f:
            csv.writer(f).writerow(header)


def append(path, row):
    with open(path, "a", newline="") as f:
        csv.writer(f).writerow(row)


def open_camera():
    cap = cv2.VideoCapture(S.VIDEO_FILE if S.VIDEO_FILE else S.CAMERA_INDEX)
    return cap if cap.isOpened() else None


def main():
    ensure_csv(S.EVENTS_CSV, EVENT_HEADER)
    ensure_csv(S.ALERTS_CSV, ALERT_HEADER)

    model = YOLO(S.MODEL_NAME)
    cap = open_camera()
    fan_est = FanEstimator(S.FAN_ROI, S.FAN_MOTION_THRESHOLD)
    timeout = S.DEMO_EMPTY_TIMEOUT if S.DEMO_MODE else S.EMPTY_TIMEOUT

    detections = deque()          # (timestamp, count) inside smoothing window
    empty_start = None
    last_frame_ok = time.time()
    last_key, frame_i = None, 0
    people_count, output = 0, None
    lights, fans = "UNCERTAIN", "UNCERTAIN"

    while True:
        now = time.time()
        ok, frame = (False, None) if cap is None else cap.read()
        if ok:
            last_frame_ok = now
        camera_ok = (now - last_frame_ok) < S.CAMERA_FAIL_SECONDS

        if not ok:
            if S.VIDEO_FILE and cap is not None:
                break                       # recording finished
            if not camera_ok:               # try to recover the camera
                if cap is not None:
                    cap.release()
                time.sleep(1)
                cap = open_camera()
        else:
            frame_i += 1
            if frame_i % S.PROCESS_EVERY_N_FRAMES == 0:
                res = model.predict(frame, classes=[0], conf=S.CONFIDENCE,
                                    imgsz=S.IMG_SIZE, verbose=False)
                count = len(res[0].boxes)
                detections.append((now, count))
                output = res[0].plot()
                lights = light_status(frame, S.LIGHT_ROI, S.LIGHT_ON_BRIGHTNESS)
                fans = fan_est.update(frame)

        # Rolling window: someone seen recently still counts as present.
        while detections and now - detections[0][0] > S.SMOOTHING_WINDOW:
            detections.popleft()
        people_count = max((c for _, c in detections), default=0)

        if people_count > 0:
            empty_start, empty_secs, occupancy = None, 0, "OCCUPIED"
        else:
            empty_start = empty_start or now
            empty_secs = int(now - empty_start)
            occupancy = "EMPTY" if empty_secs >= timeout else "VERIFYING"

        dt_now = datetime.now()
        if S.DEMO_MODE:
            finished, soon, last_end = True, False, None
        else:
            finished, soon, last_end = class_state(
                S.ROOM, dt_now, S.TIMETABLE_CSV, S.NEXT_CLASS_WINDOW_MIN)

        decision = decide(camera_ok, finished, soon, people_count,
                          empty_secs, timeout, lights, fans)

        # Log only on change (keeps the CSV small).
        key = (occupancy if camera_ok else "CAMERA_UNAVAILABLE", decision)
        if key != last_key:
            append(S.EVENTS_CSV, [dt_now.isoformat(timespec="seconds"), S.ROOM,
                                  people_count, key[0], decision, empty_secs,
                                  lights, fans])
            if decision in ("POTENTIAL_ENERGY_WASTE_ALERT", "MANUAL_VERIFICATION"):
                append(S.ALERTS_CSV, [dt_now.isoformat(timespec="seconds"), S.ROOM,
                                      decision,
                                      last_end.strftime("%H:%M") if last_end else "demo",
                                      round(empty_secs / 60, 1), lights, fans, "NO"])
            last_key = key

        with open(S.STATUS_JSON, "w") as f:
            json.dump({"time": dt_now.isoformat(timespec="seconds"), "room": S.ROOM,
                       "people": people_count, "occupancy": key[0],
                       "decision": decision, "empty_seconds": empty_secs,
                       "lights": lights, "fans": fans}, f)

        if output is not None and ok:
            cv2.putText(output, f"People: {people_count}", (20, 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            cv2.putText(output, f"{key[0]} | {decision}", (20, 80),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            cv2.putText(output, f"Empty: {empty_secs}s  L:{lights} F:{fans}",
                        (20, 115), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            cv2.imshow("Smart Classroom AI", output)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    if cap is not None:
        cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
