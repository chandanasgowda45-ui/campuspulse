# User Guide

1. Run `.\.venv\Scripts\python.exe app.py`.
2. Open `http://127.0.0.1:5000`.
3. Sign in with an authorized account or click "Continue with email" to sign in passwordlessly using a 6-digit verification code sent to your configured inbox. If registering for the first time via email code, a viewer account is created and an onboarding prompt asks for your name.
4. Use the Dashboard to inspect the 11-room campus map, start or pause simulation,
   export CSV, and open room details. Simulator start, pause and relay controls
   are available only to administrators.
5. Use Rooms to filter and sort room readings and, for administrators, override
   a virtual relay or restore automatic control.
6. Use Analytics for canvas-rendered estimated history and period summaries.
7. Use AI Insights for model output and the advisory assistant.
8. Use Alerts to view status and, for admins or faculty, acknowledge, keep on,
   or resolve an alert.
9. Use Settings to view configuration. Only administrators can save settings.
10. Use Audit to filter the system audit trail by room, action, time and limit.
11. Use the ESG Reports page to download the estimated PDF.
12. Use `/api/export.csv` to download stored readings.

R01-R10 are labeled simulated. R11 is a virtual demo room; webcam support is
optional and remains local.

CampusPulse displays: **Estimated data only. Simulation values are not utility measurements.**
All energy, savings, occupancy and model values remain estimates from the
application's simulation and stored data; no physical meter readings are invented.
