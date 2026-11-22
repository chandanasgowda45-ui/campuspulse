# Database Design

Core tables are `rooms`, `timetable_entries`, `occupancy_readings`,
`energy_readings`, `solar_generation_estimates`, `alerts`, `alert_responses`,
`virtual_relay_events`, `decision_events`, `overrides`, `events`, and
`engine_readings`.

Foreign keys are enabled on Flask connections. Room and time indexes support room
history, alert status, and decision lookups. `init_db()` is idempotent and adds the
`energy_readings.scheduled` column for older databases.
