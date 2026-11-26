# CampusPulse — Software-Only Smart Campus Energy Management

CampusPulse is a complete, production-hardened, software-only intelligent energy management system for educational campuses. It eliminates idle energy waste using automated virtual relay logic, AI vision-based occupancy tracking, schedule-aware controls, and real-time digital-twin telemetry.

---

## Architecture Diagram

```
+-----------------------------------------------------------------------------------+
|                                 CAMPUSPULSE                                       |
|                                                                                   |
|  +--------------------+   +---------------------+   +--------------------------+  |
|  |   Camera / YOLO    |   | Academic Timetables |   |   10 Simulated Rooms     |  |
|  |  (Webcam + Ultralyt|   |  (Weekday/Period)   |   |   (Synthetic Traffic)    |  |
|  +---------+----------+   +----------+----------+   +------------+-------------+  |
|            |                         |                           |                |
|            v                         v                           v                |
|  +-----------------------------------------------------------------------------+  |
|  |                     Virtual Relay Decision Engine                           |  |
|  |   - Multi-Appliance State Engine (Lights, Fans, Projectors)                 |  |
|  |   - Timetable Override & Safe Vacancy Countdown Guard                      |  |
|  |   - Counterfactual Idle Energy, Saved kWh & CO2 Calculations                |  |
|  +-----------------------------------+-----------------------------------------+  |
|                                      |                                            |
|                                      v                                            |
|  +-----------------------------------------------------------------------------+  |
|  |                          Database (SQLite / PostgreSQL)                     |  |
|  |   - Rooms, Timetable, Occupancy Readings, Energy Readings, Audit Log, Alerts |  |
|  +-----------------------------------+-----------------------------------------+  |
|                                      |                                            |
|            +-------------------------+--------------------------+                 |
|            v                                                    v                 |
|  +-----------------------------------+       +---------------------------------+  |
|  |   Realtime Web Interface & 3D     |       |    AI Assistant & ESG Engine    |  |
|  |   - Three.js Digital Twin         |       |    - Hour-of-Week Forecasting   |  |
|  |   - What-If Policy Simulator      |       |    - Statistical Anomaly Alerts |  |
|  |   - Responsive Glassmorphic UI    |       |    - ESG Report (PDF & Print)   |  |
|  +-----------------------------------+       +---------------------------------+  |
+-----------------------------------------------------------------------------------+
```

---

## Key Features

1. **Software Virtual Relay Layer**: Decides discrete virtual device states (fans, lights, projector) per room. Room 11 interfaces with live webcam occupancy while Rooms 01-10 run on scheduled traffic models.
2. **Interactive 3D Digital Twin**: Built with Three.js featuring fly-in camera transitions, power-off flash animations, active wiring particle streams, and a persistent "Low effects" mode.
3. **What-If Policy Simulator**: Interactively tests vacancy thresholds (1 to 30 mins) across historic data, estimating kWh savings, financial ROI, and false cut-off risks.
4. **Timetable-Aware Control**: Schedule tables protect active lectures from inadvertent power cuts regardless of optical obstructions.
5. **AI Assistant & Predictive Insights**: Moving-window hour-of-week forecasts and statistical anomaly detection (2 standard deviations above baseline).
6. **Zero-Storage Privacy Architecture**: Zero camera image files written to disk; frames are processed strictly in memory and discarded.

---

## Setup & Running

### Requirements
- Python 3.10+
- Requirements listed in `requirements.txt`

### Quick Start
```powershell
# 1. Setup virtual environment and dependencies
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. Start CampusPulse
.\run.ps1
# Or to include the desktop OpenCV preview window:
.\run.ps1 -ShowCameraWindow
```

Application URL: `http://127.0.0.1:5000`

---

## Default Demo Credentials
- **Username**: `admin`
- **Password**: *(Configured via `ADMIN_PASSWORD` in `.env` or pre-seeded in database)*
- Roles supported: `admin`, `faculty`, `viewer`.

---

## API Endpoint Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Service health status |
| `GET` | `/api/rooms` | Current rooms list with virtual relay & device states |
| `GET` | `/api/summary` | Campus totals (active load, saved kWh, CO2 avoided) |
| `POST` | `/api/simulation/start` | Start live simulation loop |
| `POST` | `/api/simulation/stop` | Stop live simulation loop |
| `GET` | `/api/timetable/comparison` | Expected vs actual occupancy per room |
| `GET` | `/api/timetable/entries` | List scheduled timetable periods |
| `POST` | `/api/timetable/entries` | Create or update timetable entry |
| `GET` | `/api/whatif` | Replay 30-day savings across custom vacancy delays |
| `GET` | `/api/insights/forecast` | Tomorrow's hourly load forecast & anomalies |
| `GET` | `/api/privacy/status` | Live proof of zero saved images & privacy metrics |
| `GET` | `/api/audit` | Comprehensive audit trail of all relay decisions |
| `GET` | `/audit/export.csv` | CSV download of audit log |
| `GET` | `/energy/daily-summary.csv` | CSV download of daily energy consumption |
| `GET` | `/esg/report.pdf` | Download official ESG performance PDF |
| `GET` | `/esg/print` | Print-friendly HTML ESG view |

---

## Known Limitations

- **Simulated Metering**: Baseline and active kilowatt consumption are calibrated software models, not physical smart meters.
- **Single Hardware Camera**: Physical vision tracking is applied to Demonstration Room R11 via local webcam; rooms R01-R10 utilize simulated occupancy schedules.
- **Appliance Granularity**: Controls discrete device channels (lights, fans, projectors) via virtual software relays rather than individual socket-level IoT relays.
