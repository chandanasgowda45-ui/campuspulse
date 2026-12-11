# Changelog

## [Phase 2 follow-up] - 2026-12-11
### Security & Compatibility
- Restored Flask 3.1.3 across runtime requirement files, upgraded Flask-SocketIO to 5.6.1 for its Flask 3.1.3 session fixes, and selected the configured gevent runtime.
- Initialize gevent before importing the app and skip camera-worker startup when camera use is disabled or simulated.
- Scoped TensorFlow.js `unsafe-eval` permission to the non-production browser-camera page.
- Escaped room data before inserting it into Twin HTML and `data-csp-args` attributes.

## [Phase 1] - 2026-12-11
### Stability
- Fixed ESG PDF generation to create its output directory automatically.
- Ensured privacy zones without an explicit closing time remain ON regardless of time of day.
- Added database-grounded fallback handling for unavailable AI providers and prompt credential sanitization.

## [polish/9-5] - 2026-12-10
### Security & Stability
- Added security headers (`Content-Security-Policy-Report-Only`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `HSTS`) and `POST /csp-report`.
- Centralized guest session 30-min auto-expiry and explicit read-only allow-list in `security/middleware.py`.
- Enforced `validate_password_policy()` (min 10 chars, common-password block) across all 5 password sites in `auth.py`.
- Restricted Socket.IO `cors_allowed_origins` via `BASE_URL` (fail-loudly in production).
- Added CSV formula injection neutralization (`sanitize_csv_cell`) and 2 MB `.csv` upload validation.
- Patched `Flask==3.1.3`, `python-dotenv==1.2.2`, `requests==2.33.0` (`0` CVEs in `pip-audit`).

### Architecture & Transparency
- Extracted `security/middleware.py`, `services/control_service.py`, `simulator/interfaces.py`.
- Added 20 pure unit tests for `decide_human_ai()` in `tests/test_engine_unit.py`.
- Added `/about-data`, `/privacy-limitations`, `GET /api/audit/public` (fixed-category redaction), and `docs/AUTHORIZATION.md`.
- Privacy zones (`R12–R14`) report `occupant_count: null`, `monitoring: "not monitored by camera"`, and 10-min pre-cutoff warnings.
