import argparse
import csv
import time

import cv2


def main():
    parser = argparse.ArgumentParser(description="Validate occupancy detection on a labelled video clip")
    parser.add_argument("video")
    parser.add_argument("labels_csv", help="CSV with frame,occupied columns")
    args = parser.parse_args()

    labels = {}
    with open(args.labels_csv, "r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            labels[int(row["frame"])] = int(row["occupied"]) == 1

    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    capture = cv2.VideoCapture(args.video)
    if not capture.isOpened():
        raise SystemExit("Could not open video clip")

    false_empty = 0
    false_occupied = 0
    evaluated = 0
    frame_index = 0
    started = time.perf_counter()
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        if frame_index not in labels:
            frame_index += 1
            continue
        detections, _ = hog.detectMultiScale(frame, winStride=(8, 8), padding=(8, 8), scale=1.05)
        predicted_occupied = len(detections) > 0
        actual_occupied = labels[frame_index]
        if actual_occupied and not predicted_occupied:
            false_empty += 1
        if not actual_occupied and predicted_occupied:
            false_occupied += 1
        evaluated += 1
        frame_index += 1
    elapsed = time.perf_counter() - started
    capture.release()

    def rate(count):
        return round(count / evaluated * 100, 2) if evaluated else 0.0

    print(f"evaluated_frames={evaluated}")
    print(f"false_empty_rate_percent={rate(false_empty)}")
    print(f"false_occupied_rate_percent={rate(false_occupied)}")
    print(f"average_fps={round(evaluated / elapsed, 2) if elapsed else 0.0}")


if __name__ == "__main__":
    main()
