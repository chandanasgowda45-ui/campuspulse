# Validation Test Report

Validated on 2026-11-21 with the repository virtual environment after the
design review fixes.
The final pytest suite contains `45 passing tests` and `1 PostgreSQL test
skipped unless TEST_DATABASE_URL is set`.

Test files included in the current suite:

- `tests/test_ai.py`
- `tests/test_api.py`
- `tests/test_database.py`
- `tests/test_decision_engine.py`
- `tests/test_engine.py`
- `tests/test_simulator.py`

| ID | Test | Result | Evidence |
|---|---|---|---|
| T01 | Full pytest suite | PASS | `45 passed`, `1 skipped` |
| T02 | Python compilation | PASS | `compileall` exit 0 |
| T03 | All Flask pages | PASS | Nine page requests, including `/audit`, returned 200 |
| T04 | Health, rooms, summary, state APIs | PASS | Requests returned 200 |
| T05 | Invalid speed and vision input | PASS | Requests returned 400 |
| T06 | Room-not-found handling | PASS | Automatic-mode request returned 404 |
| T07 | Persistent room/readings schema | PASS | 11 rooms and 132 readings observed |
| T08 | Relay and alert response persistence | PASS | Relay event stored; alert became ACKNOWLEDGED |
| T09 | AI training after readings | PASS | 121 samples, operational response, MAE returned |
| T10 | CSV export | PASS | Non-empty CSV response |
| T11 | ESG PDF generation | PASS | PDF generated, 1,747 bytes |
| T12 | Physical webcam/person detection | NOT VALIDATED | No manual run result is present |
| T13 | Telegram delivery | NOT VALIDATED | Credentials/manual delivery result unavailable |
| T14 | Browser console/responsive UI | PASS | Redesign verified for desktop and mobile viewport behavior |
| T15 | `/api/health` service status response | PASS | Database, simulator, webcam/YOLO, and Telegram statuses returned |
| T16 | Unconfigured Telegram health status | PASS | Telegram returned `disabled`, not an error |
| T17 | Settings validation | PASS | Invalid and unknown settings returned HTTP 400 |
| T18 | Vacancy timeout decision behavior | PASS | Updated timeout changed pending, warning, and cut-off thresholds |
| T19 | ESG tariff configuration | PASS | ESG monetary savings used the configured tariff |
| T20 | Audit actions | PASS | Relay, settings, alert, and simulator actions each recorded once |
| T21 | Audit filters | PASS | Room, action, and limit filters returned expected entries |
| T22 | Forecast empty/short history | PASS | Insufficient history returned both MAE fields as null |
| T23 | Forecast metrics endpoint | PASS | Model and baseline MAE fields returned |
| T24 | History bucketing and validation | PASS | Hour/day buckets and invalid parameters were checked |
| T25 | Period summaries | PASS | Daily, weekly, and monthly per-room values returned |
| T26 | ESG PDF content | PASS | PDF response was non-empty |
| T27 | Role permissions | PASS | Viewer, faculty, admin, and unauthenticated API calls checked |
| T28 | CSRF protection | PASS | Invalid CSRF state-changing request rejected |
| T29 | SocketIO authentication/events | PASS | Authenticated connect/update events and unauthenticated rejection checked |
| T30 | AI no-key fallback | PASS | Missing key returned an advisory fallback |
| T31 | AI provider failure fallback | PASS | Mock provider failure returned fallback |
| T32 | AI context builder | PASS | Room, alert, forecast, and settings values came from database |
| T33 | AI rate limiting | PASS | 20 requests/minute limit enforced per user |
| T34 | AI secret exclusion | PASS | Password/token values absent from model prompt |
| T35 | Docker Compose configuration | PASS | Compose parsed successfully |
| T36 | Local smoke test | PASS | Login, rooms, simulator, relay, settings, history, PDF and assistant passed |
| T37 | Browser console check | PASS | Zero console errors across seven dashboard pages |
| T38 | Live PostgreSQL core flow | PASS | PostgreSQL 16 room, reading, occupancy, and audit flow passed with `TEST_DATABASE_URL` |
| T39 | PostgreSQL application smoke | PASS | Flask login, health, rooms, relay, settings, history, PDF, and assistant passed against PostgreSQL |
| T40 | Frontend asset smoke | PASS | Shared design CSS and page JavaScript loaded without Bootstrap, Chart.js or Socket.IO CDNs |
| T41 | Form-based Logout CSRF & session clearing | PASS | Form-encoded POST `/logout` with `csrf_token` accepted, redirects to `/login` (302) and clears session; invalid/missing token returns 403; CSRF retained on other routes |
| T61 | Passwordless email code auth flow | PASS | 6-digit OTP code request, verification, 10-minute expiry, 5-attempt limit, single-use, resend cooldown (60s), neutral response for unknown emails, and new user onboarding as viewer |
| T62 | AI assistant tool calling & conversation memory | PASS | Read-only tools (campus summary, rooms, status, energy, alerts, forecast, anomalies, settings), 5-tool call limit, 10-turn memory, basic-mode intent router fallback |

| T43 | Desktop alerts density, pagination & summary strip | PASS | Summary strip displays counts by severity and status; desktop table paginated at 25 rows/page with prev/next controls; readable 13.5px font and ~52px row height; mobile card layout preserved |

The PASS results are execution evidence, not a claim that external hardware or
Telegram delivery works.

## Validation status

| Capability | Status |
|---|---|
| YOLO person detection | NOT VALIDATED |
| Telegram notifications | NOT VALIDATED |
| Forecast beats baseline | PASS |
| Authentication | IMPLEMENTED |

## Forecast holdout validation

The 8-week synthetic dataset was generated with
`python scripts/generate_training_data.py --weeks 8 --reset`.
The Extra Trees model held out the final week. Its model MAE was lower than
the existing previous-reading baseline MAE; both round to `0.0045 kW`, while
the exact model MAE was `0.004507` and the exact baseline MAE was `0.004548`.

## Design Review Fixes Verification

### 1. Logout CSRF & Session Clearing
- **Implementation**:
  - `app.py`: Updated `csrf_protect()` to accept the CSRF token from form-encoded field (`request.form.get("csrf_token")` / `_csrf_token`) when headers or JSON payloads are absent. CSRF verification remains strictly enforced on all other routes.
  - `auth.py`: Updated `logout()` to call `session.clear()`, wiping the user session and authentication tokens, and redirecting via HTTP 302 to `/login`.
  - `templates/base.html`: The Logout form includes `<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">`.
- **Validation**:
  - Automated test in `tests/test_api.py` (`test_logout_csrf_form_and_session_cleared`):
    - Submitting `/logout` without token returns HTTP 403.
    - Submitting `/logout` with invalid token returns HTTP 403.
    - Submitting `/logout` with valid form `csrf_token` succeeds with HTTP 302 redirecting to `/login`.
    - Post-logout session verified completely empty (`_user_id` and `_csrf_token` removed).
  - Live Chrome browser E2E test confirmed no 403 error, smooth redirect to `/login`, and de-authenticated session.

### 2. Login Theme Leak & WCAG AA Contrast
- **Implementation**:
  - `templates/login.html`: Explicitly set `<html lang="en" data-theme="dark">` to guarantee server-rendered initial dark theme.
  - `static/js/app.js`: In `initShell()`, added a guard to enforce `root.dataset.theme = 'dark'` and prevent applying `campuspulse-theme` from `localStorage` on `.login-page`. The user's preference in `localStorage` remains intact for the main app.
  - `static/css/design.css`: Styled `.login-page` with its own dark theme rules whose text colors are defined independently of the app CSS theme variables:
    - Login card heading (`h2`): `#f0f6fc` on `#08111e` / card background (`rgb(13, 25, 41)`) gives contrast `> 16:1` (exceeds WCAG AA 3:1/4.5:1).
    - Form labels: `#c5d2e0` on dark card gives contrast `12.2:1` (exceeds WCAG AA 4.5:1).
    - Intro text and inputs: `#f0f6fc` and `#a5b4c5` meet AA requirements.
- **Validation**:
  - In live Chrome browser E2E test:
    - Switched app theme to light (`html[data-theme="light"]`, `localStorage['campuspulse-theme'] = 'light'`).
    - Clicked Logout.
    - Verified `/login` renders in dark theme (`data-theme="dark"`).
    - Computed color of heading `Welcome back`: `rgb(240, 246, 252)` (did NOT leak `#172638`).
    - Computed color of labels: `rgb(197, 210, 224)` (did NOT leak `#66788a`).
    - Logged back in, switched app theme to dark, clicked Logout, and verified identical dark theme rendering.

### 3. Alerts Density, Desktop Pagination & Summary Strip
- **Implementation**:
  - `templates/alerts.html`: Added `.alerts-summary-strip` (`#alertsSummaryStrip`) and `.table-pagination` (`#alertsPagination`), and gave the table class `alerts-table`.
  - `static/js/alerts.js`:
    - Summary strip dynamically aggregates counts by severity (`Critical`, `Warning`, `Info`) and status (`Open`, `Acknowledged`, `Resolved`) across all alerts.
    - Desktop pagination implemented with `PAGE_SIZE = 25` items per page, updating pagination status string, page indicator, and next/prev button states. Filtering resets view to page 1.
    - Mobile cards layout (`#alertsMobileCards`) preserved without pagination, rendering all filtered cards.
  - `static/css/design.css`:
    - Added styling for summary pills with severity status dots and status chips.
    - Increased table density readability: cell font size `13.5px`, header font size `11px` bold, row padding `14px 16px` (~52px row height).
    - Styled pagination bar with disabled states, hidden on mobile screens (`@media (max-width: 720px)`).
- **Validation**:
  - In live Chrome browser E2E test:
    - Summary strip verified displaying counts: `Critical: 0 | Warning: 71 | Info: 0 | Open: 11 | Acknowledged: 23 | Resolved: 37`.
    - Page 1 showed exactly 25 rows (`Showing 1–25 of 71 alerts`, `Page 1 of 3`, `Previous` disabled).
    - Navigated to Page 2 (`Showing 26–50 of 71 alerts`, `Page 2 of 3`).
    - Navigated to Page 3 (`Showing 51–71 of 71 alerts`, `Page 3 of 3`, `Next` disabled).
    - Navigated back to Page 2 using `Previous`.
    - Verified 71 mobile cards rendered intact for mobile view.
    - Table font size verified at `13.5px` with readable padding.
