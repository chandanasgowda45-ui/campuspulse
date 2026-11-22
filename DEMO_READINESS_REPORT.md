# CampusPulse Live Demonstration Readiness Report

Audit date: 2026-11-18  
Environment: Windows, project virtual environment, local Flask server

## Acceptance results

| ID | Acceptance test | Result | Evidence |
|---|---|---|---|
| A01 | Start documented application command | PASS | `.\.venv\Scripts\python.exe app.py`; server bound to `127.0.0.1:5000` |
| A02 | Flask accessibility | PASS | `/api/health` returned HTTP 200 and `status=ok` |
| A03 | All rooms visible | PASS | `/api/rooms` returned 11 rooms |
| A04 | Room source labels | PASS | R01-R10 `SIMULATED`; R11 `VIRTUAL DEMO` |
| A05 | Start simulator/live updates | PASS | Start returned `status=running`; readings increased from 209 to 517 |
| A06 | Occupied state | PASS | Live room output included `OCCUPIED` |
| A07 | Empty scheduled state | PASS | R01 control produced `EMPTY_SCHEDULED`, relay ON |
| A08 | Empty unscheduled state | PASS | Live output included `VACANCY_PENDING` and `WARNING` |
| A09 | Warning/cut-off | PASS | Live output included `WARNING` and `AUTO_CUT`, with relay OFF |
| A10 | Keep ON override | PASS | Relay endpoint returned `MANUAL_OVERRIDE`; automatic restore returned `AUTOMATIC` |
| A11 | Sensor fault safety | PASS | R02 reached `SENSOR_FAULT` while relay remained ON |
| A12 | Forecast and baseline | PASS | 1,918 training samples, 480 test samples, model MAE and baseline MAE returned |
| A13 | Anomaly inspection | PASS | `/api/ai` returned 4 anomaly records during the audit |
| A14 | Webcam availability | PASS | Local OpenCV probe reported webcam available |
| A15 | YOLO detection | NOT TESTED | `ultralytics` and `yolov8n.pt` are not installed locally |
| A16 | ESG PDF generation | PASS | PDF generated and read with `pdftotext` |
| A17 | Dashboard/PDF metrics | PASS | Energy and saved-kWh values matched in the same report request |
| A18 | Desktop layout | PASS | Playwright: 11 cards, no horizontal overflow, no console errors |
| A19 | Mobile layout | PASS | Playwright at 375x667: 11 cards, no horizontal overflow, no console errors |
| A20 | Regression suite | PASS | `11 passed`; compilation also passed |

## PDF inspection

The generated PDF contained:

- CampusPulse title
- Reporting period
- Total estimated energy
- Estimated energy saved
- Estimated monetary savings
- Estimated CO2e avoided
- Simulation data disclosure
- Counterfactual methodology

All values are explicitly estimated.

## Fixes made during this audit

1. Added simulation controls for `pir`, `scheduled_now`, and sensor fault demonstration.
2. Added forecast `baseline_mae`, `training_samples`, and `testing_samples`.
3. Added a reproducible scheduled-room acceptance path.
4. Preserved fault-safe relay behavior.

## Remaining limitations

- YOLO person detection was not tested because the optional dependency and model
  weights are not installed.
- Telegram delivery was not tested because credentials are unavailable.
- The webcam availability probe succeeded, but this does not prove person detection.
- Forecast metrics are currently near zero because the accumulated audit data is
  dominated by low-load/night readings; this is a limitation of the demo dataset,
  not a fabricated performance claim.
- The application has no authentication and should remain bound to localhost.

## Five-minute demonstration procedure

1. Start the server:

   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```

2. Open `http://127.0.0.1:5000` and show the 11 room cards and source labels.
3. Click **Start simulation** and point out changing occupancy, relay, power, and
   alert values.
4. Use the simulator control endpoint to show an empty scheduled room:

   ```powershell
   Invoke-WebRequest -Method Post -ContentType 'application/json' `
     -Body '{"room":1,"pir":false,"scheduled_now":true}' `
     http://127.0.0.1:5000/api/sim
   ```

   Explain that `EMPTY_SCHEDULED` keeps the relay ON.
5. Show an empty unscheduled room progressing through `VACANCY_PENDING`,
   `WARNING`, and `AUTO_CUT`.
6. Click or call Keep ON:

   ```powershell
   Invoke-WebRequest -Method Post -ContentType 'application/json' `
     -Body '{"state":"ON","reason":"Faculty demonstration override"}' `
     http://127.0.0.1:5000/api/rooms/R11/relay
   ```

7. Restore automatic mode:

   ```powershell
   Invoke-WebRequest -Method Post `
     http://127.0.0.1:5000/api/rooms/R11/automatic
   ```

8. Trigger a fault and show that the relay remains ON:

   ```powershell
   Invoke-WebRequest -Method Post -ContentType 'application/json' `
     -Body '{"room":2,"fault":true,"pir":false}' `
     http://127.0.0.1:5000/api/sim
   ```

9. Open AI Insights and explain model MAE versus the previous-reading baseline,
   then show anomaly records.
10. Open ESG Reports, download the PDF, and explain that all savings and carbon
    values are estimated from simulated data.

## Readiness decision

**READY FOR A SOFTWARE-ONLY UNIVERSITY DEMO**, with the stated webcam/YOLO and
Telegram limitations disclosed to the audience.
