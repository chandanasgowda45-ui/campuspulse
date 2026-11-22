import argparse
import csv
import logging
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))


def main():
    parser = argparse.ArgumentParser(description="Validate YOLO person detection")
    parser.add_argument("--source", default="0",
                        help="Webcam index or video file path")
    parser.add_argument("--output", default=str(BASE_DIR / "data" / "exports" / "yolo_validation.csv"))
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--interval", type=float, default=10.0)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        import cv2
        from ultralytics import YOLO
    except ImportError as error:
        print(f"Graceful fallback: YOLO validation unavailable: {error}")
        print("Install ultralytics and ensure OpenCV is available.")
        return 2

    weights = BASE_DIR / "yolov8n.pt"
    if not weights.exists():
        print("Graceful fallback: yolov8n.pt was not found.")
        return 2

    try:
        model = YOLO(str(weights))
    except Exception as error:
        print(f"Graceful fallback: YOLO model could not load: {error}")
        return 2

    source = int(args.source) if args.source.isdigit() else args.source
    capture = cv2.VideoCapture(source)
    if not capture.isOpened():
        capture.release()
        print("Graceful fallback: webcam/video source is unavailable.")
        return 2

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    last_prompt = started
    frame_count = 0
    fps_values = []
    comparisons = []
    frame_interval = 1.0

    with output.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["timestamp", "person_count", "manual_count", "fps"])
        while time.monotonic() - started < args.duration:
            loop_started = time.monotonic()
            ok, frame = capture.read()
            if not ok:
                break
            results = model.predict(frame, verbose=False)
            count = 0
            for result in results:
                boxes = getattr(result, "boxes", None)
                if boxes is None:
                    continue
                for box in boxes:
                    cls_tensor = getattr(box, "cls", None)
                    if cls_tensor is not None:
                        try:
                            if int(cls_tensor[0].item()) == 0:
                                count += 1
                        except (AttributeError, IndexError, TypeError, ValueError):
                            continue
            elapsed = max(time.monotonic() - loop_started, 0.001)
            fps = 1.0 / elapsed
            fps_values.append(fps)
            manual = ""
            now = time.monotonic()
            if now - last_prompt >= args.interval:
                try:
                    manual = input(
                        f"Manual person count at {int(now - started)} seconds: "
                    ).strip()
                except EOFError:
                    manual = ""
                last_prompt = now
                if manual:
                    try:
                        manual_count = int(manual)
                        predicted_empty = count == 0
                        manually_empty = manual_count == 0
                        comparisons.append((predicted_empty, manually_empty))
                    except ValueError:
                        pass
            writer.writerow([time.time(), count, manual, round(fps, 3)])
            frame_count += 1

    capture.release()
    false_empty = sum(
        1 for predicted_empty, manual_empty in comparisons
        if predicted_empty and not manual_empty
    )
    false_occupied = sum(
        1 for predicted_empty, manual_empty in comparisons
        if not predicted_empty and manual_empty
    )
    denominator = len(comparisons) or 1
    print(f"Frames: {frame_count}")
    print(f"False-empty rate: {false_empty / denominator:.3f}")
    print(f"False-occupied rate: {false_occupied / denominator:.3f}")
    print(f"Average FPS: {sum(fps_values) / len(fps_values):.3f}" if fps_values
          else "Average FPS: 0.000")
    print(f"Results CSV: {output}")


if __name__ == "__main__":
    raise SystemExit(main() or 0)
