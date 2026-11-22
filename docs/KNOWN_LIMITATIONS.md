# Known Limitations

- YOLO weights and a live webcam session were not bundled or physically tested.
- Telegram delivery was not tested because credentials are absent.
- The dashboard uses Socket.IO with polling fallback.
- Forecast quality requires a meaningful history of stored readings.
- The current PDF is a concise summary rather than a full multi-page chart report.
- Authentication is enabled; production deployment still requires strong external secrets.
- SQLite is suitable for the local demo, not concurrent production deployment.

## Validation status

| Capability | Status |
|---|---|
| YOLO person detection | NOT VALIDATED |
| Telegram notifications | NOT VALIDATED |
| Forecast beats baseline | PASS |
| Authentication | IMPLEMENTED |
