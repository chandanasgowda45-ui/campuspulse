import cv2


def webcam_status(index=0):
    camera = cv2.VideoCapture(index)
    available = bool(camera.isOpened())
    camera.release()
    return {"available": available,
            "message": "Webcam ready" if available else "Webcam unavailable; fallback remains active"}
