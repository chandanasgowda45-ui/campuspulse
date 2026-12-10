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

## Deployment & Cloud Hosting (Render)

CampusPulse is configured for 1-click cloud deployment on Render (or Railway / Fly.io) using `render.yaml` and `requirements-deploy.txt`.

### Render Free Web Service Settings
- **Environment**: Python
- **Build Command**: `pip install -r requirements-deploy.txt`
- **Start Command**: `gunicorn app:app --workers 1 --threads 8 --timeout 120`
- **Health Check Path**: `/healthz`

### Required Environment Variables
| Variable | Suggested Value | Description |
|---|---|---|
| `APP_ENV` | `production` | Enables secure session cookies and disables debug modes |
| `FLASK_ENV` | `production` | Production environment flag |
| `CAMERA_MODE` | `simulated` | Avoids heavy camera libraries; R11 runs via simulated model |
| `ENABLE_WEBCAM` | `false` | Explicitly disables physical video hardware capture |
| `SESSION_SECRET` | *(Render auto-generated)* | 32+ character secret for session signing |
| `ADMIN_USERNAME` | `admin` | Administrator username |
| `ADMIN_PASSWORD` | *(User chosen)* | Master admin password (no default in production) |
| `BASE_URL` | `https://<your-app>.onrender.com` | Base public URL for OAuth redirects |

### Hosted Version vs Local Laptop Differences
- **Laptop Local Run**: Uses local webcam (device index 0), OpenCV, and YOLOv8 neural tracking to detect real people in Room 11, with an optional OpenCV desktop window (`SHOW_CAMERA_WINDOW=1`).
- **Render Hosted Demo**: Runs strictly in software with zero hardware requirements (512MB RAM friendly). All 11 rooms run on simulated occupancy schedules. Visitors can optionally use the **Browser Camera Demo** (`/camera-browser`) to test client-side TensorFlow.js detection on their own phone/laptop webcam with 100% privacy.

---

## Known Limitations


- **Simulated Metering**: Baseline and active kilowatt consumption are calibrated software models, not physical smart meters.
- **Single Hardware Camera**: Physical vision tracking is applied to Demonstration Room R11 via local webcam; rooms R01-R10 utilize simulated occupancy schedules.
- **Appliance Granularity**: Controls discrete device channels (lights, fans, projectors) via virtual software relays rather than individual socket-level IoT relays.


## AI Assistant Environment Variables (Local `.env` & Render Environment Tab)

Set these in `.env` (local) or Render's **Environment** tab (optional; if absent, CampusPulse automatically uses database-grounded built-in answers):

- `OPENROUTER_API_KEY`: OpenRouter API key (primary provider)
- `OPENROUTER_MODEL`: Model ID (default: `nvidia/nemotron-3-ultra-550b-a55b:free`)
- `OPENROUTER_API_URL`: Endpoint URL (default: `https://openrouter.ai/api/v1/chat/completions`)
- `GEMINI_API_KEY`: Google Gemini API key (fallback provider)
- `GEMINI_MODEL`: Gemini model name (default: `gemini-2.5-flash`)
- `GEMINI_API_URL`: Gemini base URL (default: `https://generativelanguage.googleapis.com/v1beta`)
- `AI_PROVIDER`: Optional override (`openrouter`, `gemini`, or `fallback`)
- `AI_MODEL`: Optional generic model override

Admins can safely test connectivity without exposing keys via `GET /api/assistant/diagnose`.


## Human + AI Control Modes & Priority Order

- **Control Modes**: `AUTO` (AI occupancy), `MANUAL_HOLD` (human hold with expiry), `PRIVACY_MANUAL` (no camera/AI ever; optional `closing_time` rule).
- **Decision Priority**: 1. Manual hold/lock -> 2. Privacy-zone rules -> 3. Timetable guard -> 4. AI occupancy -> 5. Fallback timetable rule when AI is offline (>30s stale).
- **New Pages**: `/control` (Attender Control Center), `/twin` (3D Digital Twin Wall).


## Render Free PostgreSQL Backup & Restore

Render's free PostgreSQL tier expires after 30 days. Set `DATABASE_URL` in Render's **Environment** tab and back up regularly:
- **Backup**: `pg_dump "$DATABASE_URL" > campuspulse_backup.sql`
- **Restore**: `psql "$DATABASE_URL" < campuspulse_backup.sql`

## Uptime Keep-Alive (Cold-Start Mitigation)

Render free web services spin down after 15 minutes of inactivity. Point an external uptime monitor (e.g., UptimeRobot) at `GET /healthz` every 10–14 minutes to keep the worker warm.


## Architecture Diagram

```mermaid
flowchart LR
  S["Simulated occupancy source (swappable for real sensors)"] --> O["Occupancy State (Simulated)"]
  O --> E["5-Level Priority Engine (decide_human_ai)"]
  T["Timetable & Manual Hold"] --> E
  E --> R["Virtual Relay Gateway"]
  R --> A["Audit Log & ESG"]
  R --> D["Dashboard / Control Center / 3D Twin"]
```
