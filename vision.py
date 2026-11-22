import argparse
import time
from collections import deque
from statistics import median

import cv2
import requests
from ultralytics import YOLO


def median_count(history, count):
    history.append(count)
    return int(median(history))


def post_vision(server_url, payload):
    try:
        requests.post(
            server_url.rstrip("/") + "/api/vision",
            json=payload,
            timeout=1.0,
        )
    except requests.RequestException:
        pass


def main():
    parser = argparse.ArgumentParser(description="CampusPulse Room 11 real webcam vision")
    parser.add_argument("--server", default="http://127.0.0.1:5000")
    args = parser.parse_args()

    model = YOLO("yolov8n.pt")
    camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    history = deque(maxlen=7)
    latest_count = 0
    latest_confidence = 0.0
    last_process = 0.0
    last_post = 0.0
    process_interval = 0.25

    try:
        while True:
            ok, frame = camera.read()
            now = time.time()

            if not ok:
                latest_count = 0
                latest_confidence = 0.0
                frame = cv2.resize(
                    cv2.zeros((480, 640, 3), dtype="uint8"),
                    (640, 480),
                )
                cv2.putText(
                    frame,
                    "People: 0 | Room 11 | Frames are not saved",
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 0, 255),
                    2,
                )
                cv2.imshow("CampusPulse Room 11", frame)
                if now - last_post >= 1.0:
                    post_vision(args.server, {
                        "room": "R11",
                        "count": 0,
                        "confidence": 0.0,
                        "camera_ok": False,
                        "ts": now,
                    })
                    last_post = now
            else:
                frame = cv2.resize(frame, (640, 480))
                if now - last_process >= process_interval:
                    last_process = now
                    results = model.track(
                        frame,
                        classes=[0],
                        conf=0.4,
                        persist=True,
                        tracker="bytetrack.yaml",
                        verbose=False,
                    )
                    person_count = 0
                    confidences = []
                    if results:
                        boxes = results[0].boxes
                        if boxes is not None:
                            person_count = len(boxes)
                            if boxes.conf is not None:
                                confidences = [float(value) for value in boxes.conf.tolist()]
                            for box in boxes.xyxy:
                                x1, y1, x2, y2 = [int(value) for value in box.tolist()]
                                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    latest_count = median_count(history, person_count)
                    latest_confidence = max(confidences) if confidences else 0.0

                cv2.putText(
                    frame,
                    f"People: {latest_count} | Room 11 | Frames are not saved",
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (0, 255, 255),
                    2,
                )
                cv2.imshow("CampusPulse Room 11", frame)

                if now - last_post >= 1.0:
                    post_vision(args.server, {
                        "room": "R11",
                        "count": latest_count,
                        "confidence": latest_confidence,
                        "camera_ok": True,
                        "ts": now,
                    })
                    last_post = now

            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        camera.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
