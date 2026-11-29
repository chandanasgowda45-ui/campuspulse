"""Simple visual ON/OFF/UNCERTAIN estimates. Experimental: calibrate per room."""
import cv2
import numpy as np


def _crop_gray(frame, roi):
    x, y, w, h = roi
    return cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)


def light_status(frame, roi, on_threshold):
    """Brightness of the fixture region. Daylight/auto-exposure can fool this."""
    if roi is None or frame is None:
        return "UNCERTAIN"
    mean = float(_crop_gray(frame, roi).mean())
    # wide uncertain band around the threshold
    if mean >= on_threshold * 1.1:
        return "ON"
    if mean <= on_threshold * 0.7:
        return "OFF"
    return "UNCERTAIN"


class FanEstimator:
    """Frame-to-frame motion inside the fan region."""

    def __init__(self, roi, threshold):
        self.roi, self.threshold, self.prev, self.scores = roi, threshold, None, []

    def update(self, frame):
        if self.roi is None or frame is None:
            return "UNCERTAIN"
        g = cv2.GaussianBlur(_crop_gray(frame, self.roi), (5, 5), 0)
        if self.prev is not None and self.prev.shape == g.shape:
            self.scores.append(float(np.abs(g.astype(np.int16) - self.prev).mean()))
            self.scores = self.scores[-30:]
        self.prev = g
        if len(self.scores) < 10:
            return "UNCERTAIN"
        avg = sum(self.scores) / len(self.scores)
        if avg >= self.threshold:
            return "ON"
        if avg <= self.threshold * 0.4:
            return "OFF"
        return "UNCERTAIN"
