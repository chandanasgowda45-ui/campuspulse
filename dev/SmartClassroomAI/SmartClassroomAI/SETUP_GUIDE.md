# Smart Classroom AI: Setup & Development Guide

Prototype platform: HP 250 G8 laptop + webcam, Windows, Python, YOLO11n, OpenCV, Streamlit.

**What this does:** detects people in a camera feed, decides whether a room looks empty after class, estimates (visually) whether lights/fans are ON, and raises a *human-verification* alert with an estimated kWh figure.
**What it does not do:** switch anything off, or measure real electricity use. All output is an *estimate*.

---

## 1. Prerequisites

| Item | Requirement |
|---|---|
| OS | Windows 10/11 (commands below are PowerShell) |
| Python | **3.10 or 3.11** (3.12+ may lack wheels for some packages) |
| Editor | Visual Studio Code |
| Internet | Needed once, to install packages and auto-download `yolo11n.pt` (~6 MB) |
| Disk | ~3 GB free (PyTorch is large) |
| Camera | Laptop webcam, working in the Windows Camera app |

Check Python:

```powershell
python --version
pip --version
```

If `python` isn't found, install from python.org and **tick "Add Python to PATH"**.

---

## 2. Install, step by step

1. Unzip `SmartClassroomAI.zip` somewhere simple, e.g. `C:\Projects\SmartClassroomAI`.
2. Open the folder in VS Code, then open a terminal (Ctrl + `).
3. Create and activate a virtual environment:

```powershell
cd C:\Projects\SmartClassroomAI
python -m venv venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

You should now see `(venv)` at the start of the prompt.

4. Install dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

5. Verify the install:

```powershell
python -c "import cv2, ultralytics, streamlit; print('OK', cv2.__version__)"
python decision.py
```

`decision.py` runs a built-in self-test and should print `decision + energy self-test passed: 1.22 kWh, Rs 9.76`.

---

## 3. Project layout

```
SmartClassroomAI/
  main.py            camera + YOLO + occupancy + decision + logging
  dashboard.py       Streamlit monitoring UI
  decision.py        decision rules + energy estimate (has self-test)
  timetable.py       class-ended / next-class-soon logic
  appliances.py      experimental light/fan ON/OFF/UNCERTAIN estimators
  timetable.csv      sample schedule (edit for your rooms)
  requirements.txt
  config/settings.py ALL thresholds and room settings live here
  data/              events.csv, alerts.csv, status.json (auto-created)
```

---

## 4. First run: Milestone 1 (webcam + person detection)

Settings ship in **demo mode** (`DEMO_MODE = True`): the timetable is ignored, the class counts as "finished", and the empty timeout is 20 s so you can see every state in under a minute.

**Terminal 1:**
```powershell
python main.py
```

**Terminal 2** (new terminal, activate the venv again):
```powershell
streamlit run dashboard.py
```
Open `http://localhost:8501`.

**Walk through this test:**

| Action | Expected |
|---|---|
| Sit in front of the camera | `People: 1`, occupancy OCCUPIED, decision ROOM_OCCUPIED |
| Leave the frame | VERIFYING (counts up); a ~10 s smoothing window absorbs missed frames |
| Stay out ~20 s | EMPTY, then MANUAL_VERIFICATION (appliances UNCERTAIN until ROIs are set) |
| Come back | OCCUPIED again |
| Cover the lens / unplug a USB camera | CAMERA_UNAVAILABLE (never "empty") |

Press **Q** in the video window to quit. Rows appear in `data/events.csv` on every state change.

**Milestone 1 is done when:** webcam opens reliably, boxes are drawn, count changes, states transition, CSV is written, dashboard shows it.

---

## 5. Milestone 2: timetable-aware mode

1. Edit `timetable.csv` (24-hour times, one row per class, `classroom` must match `ROOM` in settings).
2. In `config/settings.py` set `DEMO_MODE = False` and `ROOM = "301"`.
3. Test with times near now, e.g. add a row ending 5 minutes ago and no class starting within 15 min.

Behavior:
- Class in progress, or a class starts within `NEXT_CLASS_WINDOW_MIN` -> `NORMAL` (no alert).
- Class ended, people present -> `ROOM_OCCUPIED`.
- Class ended, nobody for `EMPTY_TIMEOUT` (5 min) -> evaluates appliances.
- Room not in timetable -> never alerts (fail safe).

Check the parser on its own: `python timetable.py`.

---

## 6. Milestone 3: appliance estimation (experimental)

Person detection says nothing about lights or fans, so these use simple image rules inside regions you choose.

1. Run `main.py` and take a screenshot of a frame (or save one with OpenCV).
2. Find pixel coordinates of the ceiling light and fan in that frame (open it in Paint; the status bar shows x, y).
3. Set in `settings.py`:
```python
LIGHT_ROI = (x, y, w, h)
FAN_ROI   = (x, y, w, h)
```
4. Calibrate thresholds: watch the numbers with lights ON and OFF, then adjust `LIGHT_ON_BRIGHTNESS` and `FAN_MOTION_THRESHOLD`.

Known limits (state these in your report): daylight, reflections and camera auto-exposure fool the light rule; blur and low frame rate fool the fan rule. A wide UNCERTAIN band is intentional; UNCERTAIN leads to MANUAL_VERIFICATION, not a waste claim.

**Upgrade path:** collect authorized images -> label them -> hold out a validation set -> test this baseline -> only then train a small classifier or detector.

---

## 7. Testing with recorded footage (recommended for the demo)

Live demos fail. Record 2-3 short clips (with permission) and replay them:

```python
VIDEO_FILE = "test_footage/room301.mp4"
```

Capture: full room, partial occupancy, empty with lights on, empty with lights off, a person leaving and returning, a bright-window case.

**Evaluation table to put in your report:**

| Metric | How to measure |
|---|---|
| Person precision / recall | Manually label ~100 frames |
| False-empty rate | Occupied frames wrongly marked EMPTY (the dangerous error) |
| False-occupied rate | Empty frames wrongly marked OCCUPIED |
| FPS and alert latency | Time between condition and alert |
| Appliance accuracy | Separate labelled test set |
| Alert precision | % of alerts a human confirms |

---

## 8. Performance tuning (HP 250 G8)

- Slow or laggy video: raise `PROCESS_EVERY_N_FRAMES` (3 -> 5) or lower `IMG_SIZE` (640 -> 480/416).
- Missing people at the back of the room: raise `IMG_SIZE` or move the camera higher.
- Check your hardware: Task Manager > Performance. A CPU-only laptop should handle `yolo11n` at modest frame rates; tune to what you see.

---

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `Activate.ps1 cannot be loaded` | Run the `Set-ExecutionPolicy -Scope Process ...` line first |
| `python` not recognized | Reinstall Python with "Add to PATH" |
| Webcam won't open / black | Close Teams/Zoom/Camera app; try `CAMERA_INDEX = 1`; check Windows camera privacy settings |
| `pip install` fails | Save the full error + `python --version`; confirm Python is 3.10/3.11 |
| Model download fails | Check internet; or download `yolo11n.pt` manually into the project folder |
| `ModuleNotFoundError: config` | Run commands from the project root folder, not a subfolder |
| Dashboard empty | Start `main.py` first; it creates `data/` files |
| False EMPTY while someone sits still | Increase `SMOOTHING_WINDOW`, improve camera angle/lighting |
| Streamlit port busy | `streamlit run dashboard.py --server.port 8502` |

---

## 10. Energy estimate

Per appliance: `quantity x watts / 1000 x hours ON`. Example from the guide: 6 x 20 W lights + 4 x 60 W fans + 1 x 250 W projector = 610 W; all ON for 2 h = **1.22 kWh**, about Rs 9.76 at Rs 8/unit. Edit `APPLIANCES` and `TARIFF_PER_UNIT` in settings; enter real hours on the dashboard. Always label it **estimated potential wastage**, never measured savings.

---

## 11. Privacy and safety checklist

- Use only your own webcam or footage you are authorized to use; get institutional approval before classroom/CCTV use.
- No face recognition or identity tracking; this code only counts people.
- Local processing only; the code stores event metadata, not video.
- Never expose the dashboard or camera credentials publicly.
- The system notifies humans; it must not switch mains circuits.
- Failed camera, hidden areas, or uncertain predictions are never proof a room is empty.

---

## 12. 30-day plan

| Week | Tasks | Deliverable |
|---|---|---|
| 1 | Install, test webcam, run YOLO, count people | Live person detection |
| 2 | Occupancy smoothing, timeout, CSV logging, timetable | Timetable-aware prototype |
| 3 | Footage collection, ROI calibration, alert rules | Alert prototype |
| 4 | Dashboard polish, evaluation table, edge cases, report | Demonstrable prototype |

## 13. Future work

Multi-room camera config, camera health/coverage checks, person tracking, custom appliance models, email/WhatsApp notifications, SQLite then PostgreSQL, integration with approved building-management systems, FastAPI backend.
