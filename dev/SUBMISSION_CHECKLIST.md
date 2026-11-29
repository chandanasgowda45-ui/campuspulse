# CampusPulse — Pre-Submission Verification Checklist

Verify each of the following points before final project submission or presentation:

- [ ] **1. Pytest Suite**: Run `pytest -q` and confirm `94 passed` with 0 failures, 0 skips, and 0 warnings.
- [ ] **2. Clean Repository**: Confirm no `.env`, `*.db`, or `*.backup*` files are tracked in Git (`git status`).
- [ ] **3. Local Hardware Run**: Run `.\run.ps1 -ShowCameraWindow` on laptop to verify webcam capture, OpenCV desktop preview, and live R11 people detection.
- [ ] **4. Cloud Hosted Mode**: In deployed mode (`CAMERA_MODE=simulated`), verify `/healthz` returns `{"status":"ok"}` without requiring camera hardware or GPU libraries.
- [ ] **5. Guest Demo Access**: Verify clicking "Continue as guest (demo)" logs into the dashboard with read-only protections against setting changes.
- [ ] **6. Pilot Mode**: Open `/pilot`, check the baseline vs pilot comparison card, and test the "Reset Pilot Data" button.
- [ ] **7. Relay Gateway**: Open `/relay-gateway`, switch active drivers, and verify the "Simulate Relay Fault" trigger executes 3 retries and logs FAIL-SAFE.
- [ ] **8. 3D Digital Twin**: Open `/rooms-3d`, click rooms, and verify camera fly-in and the "Low effects" toggle.
- [ ] **9. What-If Simulator**: Open `/whatif`, slide the vacancy delay from 1 to 30 minutes, and observe the live trade-off curve.
- [ ] **10. Privacy & ESG**: Verify `/privacy` reports 0 disk images and `/esg/print` displays printable ESG metrics with AI executive summary.
