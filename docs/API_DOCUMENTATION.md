# API Documentation

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Database, simulator, webcam/YOLO, and Telegram health status |
| GET | `/api/history` | Hour/day-bucketed energy and occupancy history for R01-R11 |
| GET | `/api/settings` | Read runtime energy, occupancy, and timing settings |
| PUT | `/api/settings` | Validate and update runtime settings |
| GET | `/api/state` | Rooms, summary, events, and timing |
| GET | `/api/rooms` | Current room state |
| GET | `/api/summary` | Campus KPIs |
| GET | `/api/summary?period=daily|weekly|monthly` | Per-room kWh, savings, cost, and CO2 summary |
| POST | `/api/simulation/start` | Start simulation; optional positive `speed` |
| POST | `/api/simulation/stop` | Pause simulation |
| POST | `/api/simulation/reset` | Clear generated readings and decisions |
| POST | `/api/mode` | Set `DEMO` or `REAL` timing |
| POST | `/api/vision` | Update R11 occupancy metadata only |
| POST | `/api/rooms/<code>/relay` | Record virtual relay override |
| POST | `/api/rooms/<code>/automatic` | Clear active room overrides |
| GET | `/api/ai` | Forecast and anomaly results |
| GET | `/api/export.csv` | Download stored readings |
| GET | `/api/alerts` | List alerts |
| POST | `/api/alerts/<id>/respond` | Acknowledge or resolve an alert |
| GET | `/api/audit` | List audit entries; supports `room`, `action`, `limit`, and `since` filters |
| GET | `/api/users` | Admin: list users |
| POST | `/api/users` | Admin: create a user |
| PUT | `/api/users/<id>` | Admin: update role/password |
| DELETE | `/api/users/<id>` | Admin: deactivate a user |
| GET | `/esg/report.pdf` | Download estimated ESG report |

All state-changing JSON inputs are validated at the route boundary.
Authenticated API calls require Flask-Login sessions. State-changing requests
require `X-CSRF-Token` or `_csrf_token`. Roles: viewer (read-only), faculty
(read and alert acknowledgement/resolution), and admin (all operations).

`/api/health` returns an overall `status` and a `services` object. Each service
has a `status` of `ok`, `degraded`, `down`, or `disabled`, plus a short
`message`. The endpoint performs a database query, checks the simulator running
flag, checks webcam/YOLO module availability, and checks Telegram configuration.
Missing optional services are reported as `disabled`; they do not cause the
endpoint to fail.

Supported settings are `tariff_per_kwh`, `co2_kg_per_kwh`,
`vacancy_timeout_minutes`, `warning_minutes_before_cutoff`, and
`occupancy_threshold`. Values are numeric and validated against safe ranges;
unknown keys are rejected.

`/api/history` requires `room=R01`-`R11`, `range=1d|7d|30d`, and
`bucket=hour|day`. `/api/summary?period=daily|weekly|monthly` uses the current
`tariff_per_kwh` and `co2_kg_per_kwh` settings.

`/api/ai` forecast metrics include `model_mae`, `baseline_mae`, and
`model_beats_baseline`.
