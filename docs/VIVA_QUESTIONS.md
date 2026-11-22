# Technical Viva Questions

1. **Why is the system software-only?**  
   To demonstrate control logic safely without mains hardware.
2. **Which rooms are simulated?**  
   R01-R10.
3. **What is R11?**  
   The virtual demonstration room and optional webcam target.
4. **Why are savings estimated?**  
   The project uses assumed loads and simulated readings, not utility meters.
5. **How is occupancy used?**  
   It determines room state and whether a relay decision is safe.
6. **What prevents a fault cut-off?**  
   Fault state forces the relay decision to remain ON.
7. **What happens when a scheduled room is empty?**  
   It remains operational and produces a reminder.
8. **What happens during a warning?**  
   The dashboard exposes a pending response before automatic cut-off.
9. **How can faculty prevent a cut-off?**  
   The Keep ON override records a manual mode and lockout.
10. **How is CO2e calculated?**  
    Estimated saved kWh multiplied by the configured emission factor.
11. **Why use SQLite?**  
    It is portable and sufficient for a local demonstration.
12. **Why use Random Forest?**  
    It handles mixed numeric features and nonlinear energy patterns.
13. **Why use a chronological split?**  
    It avoids using future observations to predict earlier ones.
14. **What does Isolation Forest detect?**  
    Readings that differ from normal power, occupancy, and schedule patterns.
15. **What is the standby baseline?**  
    The assumed 0.12 kW residual load used in the estimate.
16. **Are webcam images stored?**  
    No application path stores image frames.
17. **Does the app require Telegram?**  
    No; missing credentials leave local alerts operational.
18. **How are SQL inputs protected?**  
    Route queries use parameterized SQLite statements.
19. **What is the main deployment limitation?**  
    The prototype has no authentication and is intended for localhost demos.
20. **What would production require?**  
    Meter calibration, authenticated access, stronger concurrency controls,
    validated camera deployment, and independent ESG verification.
