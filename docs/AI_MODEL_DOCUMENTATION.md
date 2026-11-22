# AI Model Documentation

Demand forecasting uses `RandomForestRegressor` with hour, weekday, room, schedule,
occupancy, previous power, and solar features. The implementation uses chronological
ordering and reports MAE only when enough stored readings exist.

Anomaly detection uses `IsolationForest` over power, occupancy, and schedule
features. Results are explanations based on empty-room and unscheduled-use rules.
The models operate on simulated data and must not be presented as measured forecasts.
