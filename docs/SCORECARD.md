# CampusPulse Scorecard (Evidence-Based)

| Category | Score | Evidence |
|---|---|---|
| Production Readiness | **8.5 / 10** | `166` pytest tests passing, `0` `ruff` errors, `0` CVEs in `pip-audit`, `BASE_URL` fail-loudly, `gevent-websocket` configured. (Capped at 8.5 until verified on deployed Render host.) |
| Code Structure | **8.5 / 10** | Pure `decide_human_ai()` (0 framework imports + 20 unit tests), `security/middleware.py`, `services/control_service.py`, `simulator/interfaces.py`, CI workflow. (Capped at 8.5 because `routes/api.py` split is deferred.) |
| UI / UX | **8.0 / 10** | Dedicated `/` landing, focused `/login`, light/dark theme >= 4.5:1 contrast, skip-link, focus rings, `/control` search/filter/error toast. (Capped at 8.0 until Lighthouse is measured.) |
| Transparency | **9.0 / 10** | `/about-data` KPI drawers, `/privacy-limitations`, `R12–R14` `null` occupancy, `GET /api/audit/public` fixed-category redaction, CSV formula protection. |
| **Overall** | **8.5 / 10** | |
