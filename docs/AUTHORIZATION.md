# CampusPulse Authorization Baseline

| Route / Socket Event | Allowed Roles | Enforcement Location | Test Exists? |
|---|---|---|---|
| `@socketio.on("connect")` | authenticated (`admin`, `attender`, `faculty`, `viewer`, `guest`) | `realtime.py:16` | Yes (`test_socketio_connect`) |
| `GET /healthz`, `POST /csp-report`, `GET /login`, `GET /guest-login` | anonymous + all | `app.py` | Yes |
| `GET /`, `/control`, `/twin`, `/rooms`, `/rooms-3d`, `/welcome`, `/about`, `/analytics`, `/ai-insights`, `/esg`, `/alerts`, `/privacy`, `/timetable`, `/whatif`, `/system-health`, `/docs/integration` | all authenticated (incl. `guest`) | `app.py:enforce_guest_session_and_readonly` | Yes |
| `GET /api/health`, `/api/rooms`, `/api/rooms/<code>`, `/api/state`, `/api/summary`, `/api/control/rooms`, `/api/camera/*`, `/api/alerts`, `/api/insights/forecast`, `/api/whatif`, `/api/timetable/entries`, `/api/pilot/summary`, `/api/relay-gateway/status`, `/api/privacy/status`, `/api/settings` | all authenticated (incl. `guest` read-only) | `app.py:enforce_guest_session_and_readonly`, `auth.py:require_role` | Yes |
| `GET /api/audit`, `GET /audit` | `admin`, `attender`, `faculty`, `viewer` (blocked for `guest`) | `app.py:enforce_guest_session_and_readonly` | Yes (`test_guest_allowlist_and_expiry`) |
| `GET /pilot`, `POST /api/pilot/*` (except reset) | `admin`, `attender`, `faculty` | `app.py:pilot_page`, `routes/api.py` | Yes |
| `GET /users`, `GET /api/users`, `POST/PUT/DELETE /api/users/*` | `admin` only | `auth.py:require_role`, `app.py` | Yes |
| `GET/POST /admin/import-data`, `POST /api/admin/import/*` | `admin` only | `app.py:import_data_page`, `import_occupancy`, `import_energy` | Yes |
| `GET /relay-gateway`, `POST /api/relay-gateway/*` | `admin` only | `app.py:relay_gateway_page`, `routes/api.py` | Yes |
| `POST /api/control/room/<code>`, `POST /api/control/bulk` | `admin`, `attender` (scoped by `user_rooms`) | `routes/api.py:_user_can_control_room` | Yes |
| `GET /camera-test`, `GET /camera-browser` | `admin`, `attender`, `faculty`, `viewer` (disabled in `APP_ENV=production` & blocked for `guest`) | `app.py:enforce_guest_session_and_readonly` | Yes |
