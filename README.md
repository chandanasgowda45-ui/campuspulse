# CampusPulse

CampusPulse is a software-only, timetable-aware smart campus energy management foundation.

## Scope

- 10 simulated classrooms (R01-R10)
- R11 reserved as a virtual demonstration room
- No ESP32, Arduino, physical relays, meters, or PIR hardware
- R11 supports local webcam availability checks and a safe fallback simulation
- Estimated power and savings are simulation values, not measured utility data

## Setup

Run `setup.bat`, then start the application with `run.bat`.

Direct command:

```bat
.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000

The dashboard can start and pause the simulator. Stored readings are available as
CSV at `/api/export.csv`, AI results at `/api/ai`, and the estimated ESG PDF at
`/esg/report.pdf`. All energy, savings, and carbon values are simulation estimates.

## Optional configuration

Copy `.env.example` to `.env` and optionally provide Telegram credentials.
No real secrets are included in source control.

## Limitations

- No appliance-state detection
- No real power measurement
- Simulated rooms
- Estimates only

## Video validation

Run the validation script with a labelled clip and CSV containing `frame,occupied`:

```bat
.venv\Scripts\python.exe validation.py clip.mp4 labels.csv
```

The script reports false-empty rate, false-occupied rate and average FPS. It does not save frames.

## Room 11 real webcam

Start the CampusPulse server, then run the real webcam vision module:

```bat
python vision.py
```

It opens camera 0 with a 640x480 preview, tracks people, posts Room 11 heartbeats to
`POST /api/vision`, and never saves frames or video. Press `q` to quit.
