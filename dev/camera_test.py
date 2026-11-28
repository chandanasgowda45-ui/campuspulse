#!/usr/bin/env python3
"""
Standalone camera diagnostic script for CampusPulse.
Tests camera indices 0, 1, 2 with default and DirectShow (Windows) backends.
Reports frame size or failure reason.

Usage:  python camera_test.py
"""

import platform
import sys


def main():
    try:
        import cv2
    except ImportError:
        print("ERROR: opencv-python is not installed.")
        print("Fix:   ..\\.venv\\Scripts\\pip.exe install opencv-python")
        return 1

    print(f"OpenCV version : {cv2.__version__}")
    print(f"Platform       : {platform.system()} {platform.release()}")
    print()

    backends = [(cv2.CAP_ANY, "CAP_ANY")]
    if platform.system() == "Windows":
        backends.append((cv2.CAP_DSHOW, "CAP_DSHOW"))

    found_any = False
    for idx in (0, 1, 2):
        for backend_id, backend_name in backends:
            label = f"Index {idx} / {backend_name}"
            try:
                cap = cv2.VideoCapture(idx, backend_id)
                if not cap.isOpened():
                    print(f"  {label}: FAILED to open")
                    continue
                ret, frame = cap.read()
                cap.release()
                if ret and frame is not None:
                    h, w = frame.shape[:2]
                    print(f"  {label}: OK  frame={w}x{h}")
                    found_any = True
                else:
                    print(f"  {label}: Opened but read() returned no frame")
            except Exception as exc:
                print(f"  {label}: Exception — {exc}")

    print()
    if found_any:
        print("At least one camera is available.")
    else:
        print("No working camera found. Possible causes:")
        print("  1. Camera is in use by another app (Teams, Zoom, browser)")
        print("  2. Windows Settings → Privacy → Camera → access is OFF for desktop apps")
        print("  3. No camera connected / wrong index")
        print("  4. Missing or outdated camera driver")
        print()
        print("CampusPulse will automatically use SIMULATED mode.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
