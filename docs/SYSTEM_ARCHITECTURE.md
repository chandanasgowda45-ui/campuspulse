# System Architecture

`simulator` generates room snapshots. `routes/api.py` persists snapshots in SQLite,
applies occupancy decisions, records relay state and alerts, and serves JSON APIs.
The AI package reads historical energy rows for forecasting and anomaly detection.
Flask templates and polling JavaScript render the dashboard. Report routes generate
PDF output with ReportLab.

No physical relay, mains control, or remote webcam upload is implemented.
