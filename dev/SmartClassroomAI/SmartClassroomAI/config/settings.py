"""Central settings. Edit these, not the code."""

ROOM = "301"

# --- Camera ---
CAMERA_INDEX = 0            # 0 = laptop webcam. Or set VIDEO_FILE below.
VIDEO_FILE = None           # e.g. "test_footage/room301.mp4" to replay a recording
CAMERA_FAIL_SECONDS = 5     # no frames for this long -> CAMERA_UNAVAILABLE

# --- Detection ---
MODEL_NAME = "yolo11n.pt"
CONFIDENCE = 0.40
IMG_SIZE = 640
PROCESS_EVERY_N_FRAMES = 3  # raise to 5 on a slow CPU

# --- Occupancy logic ---
SMOOTHING_WINDOW = 10       # s: a person seen within this window counts as present
EMPTY_TIMEOUT = 300         # s: 5 min with nobody -> EMPTY
NEXT_CLASS_WINDOW_MIN = 15  # a class starting within this many minutes suppresses alerts

# --- Demo mode (use for testing on your desk) ---
# True = pretend the class has ended, ignore the timetable, and use a short timeout.
DEMO_MODE = True
DEMO_EMPTY_TIMEOUT = 20

# --- Appliance estimation (optional) ---
# Regions of interest as (x, y, w, h) in pixels of the camera frame.
# Leave as None to report UNCERTAIN (which triggers MANUAL_VERIFICATION).
LIGHT_ROI = None
FAN_ROI = None
LIGHT_ON_BRIGHTNESS = 140   # mean gray level above which a light ROI looks ON
FAN_MOTION_THRESHOLD = 4.0  # mean frame-diff level above which a fan ROI looks ON

# --- Energy estimate (nameplate ratings, watts) ---
APPLIANCES = {
    "LED lights": {"qty": 6, "watts": 20},
    "Ceiling fans": {"qty": 4, "watts": 60},
    "Projector": {"qty": 1, "watts": 250},
}
TARIFF_PER_UNIT = 8         # rupees per kWh (illustrative)

# --- Files ---
EVENTS_CSV = "data/events.csv"
ALERTS_CSV = "data/alerts.csv"
STATUS_JSON = "data/status.json"
TIMETABLE_CSV = "timetable.csv"
