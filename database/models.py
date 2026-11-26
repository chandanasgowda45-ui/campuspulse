from dataclasses import dataclass
from sqlalchemy import (
    Boolean, Column, Float, ForeignKey, Integer, MetaData, String,
    Table, Index, Text, DateTime, true, false,
)


metadata = MetaData()
rooms_table = Table(
    "rooms", metadata,
    Column("id", Integer, primary_key=True),
    Column("room_code", String(32), unique=True, nullable=False),
    Column("name", String(128), nullable=False),
    Column("capacity", Integer, nullable=False),
    Column("occupied", Boolean, nullable=False, default=False, server_default=false()),
    Column("operating_status", String(32), nullable=False, default="OFF", server_default="OFF"),
    Column("estimated_power_kw", Float, nullable=False, default=0, server_default="0"),
    Column("estimated_solar_kw", Float, nullable=False, default=0, server_default="0"),
    Column("data_source", String(32), nullable=False),
    Column("created_at", DateTime),
    Column("updated_at", DateTime),
)

Table("timetable_entries", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("weekday", Integer, nullable=False),
      Column("start_time", String(8), nullable=False),
      Column("end_time", String(8), nullable=False),
      Column("course_name", String(128)))

Table("occupancy_readings", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("occupied", Boolean, nullable=False),
      Column("occupant_count", Integer, nullable=False, default=0),
      Column("confidence", Float),
      Column("timestamp", DateTime, nullable=False))

Table("energy_readings", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("power_kw", Float, nullable=False),
      Column("estimated_kwh", Float, nullable=False),
      Column("timestamp", DateTime, nullable=False),
      Column("scheduled", Boolean, nullable=False, default=False, server_default=false()),
      *[Column(name, Float, nullable=False, default=0, server_default="0") for name in (
          "lights_kwh", "fans_kwh", "projector_kwh",
          "lights_wasted_kwh", "fans_wasted_kwh", "projector_wasted_kwh",
          "lights_saved_kwh", "fans_saved_kwh", "projector_saved_kwh")])

Table("solar_generation_estimates", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("generation_kw", Float, nullable=False),
      Column("timestamp", DateTime, nullable=False))

Table("alerts", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="SET NULL")),
      Column("severity", String(32), nullable=False),
      Column("category", String(32), nullable=False),
      Column("message", Text, nullable=False),
      Column("status", String(32), nullable=False, default="OPEN", server_default="OPEN"),
      Column("timestamp", DateTime))

Table("alert_responses", metadata,
      Column("id", Integer, primary_key=True),
      Column("alert_id", Integer, ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False),
      Column("response", String(32), nullable=False),
      Column("responded_at", DateTime))

Table("virtual_relay_events", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("state", String(16), nullable=False),
      Column("reason", String(255)),
      Column("timestamp", DateTime))

Table("ai_predictions", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE")),
      Column("prediction_type", String(32), nullable=False),
      Column("predicted_value", Float),
      Column("confidence", Float),
      Column("timestamp", DateTime))

Table("anomaly_records", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE")),
      Column("anomaly_type", String(32), nullable=False),
      Column("severity", String(32), nullable=False),
      Column("observed_value", Float),
      Column("timestamp", DateTime))

Table("esg_reports", metadata,
      Column("id", Integer, primary_key=True),
      Column("period", String(32), nullable=False),
      Column("estimated_kwh_saved", Float, nullable=False),
      Column("carbon_kg_saved", Float, nullable=False),
      Column("generated_at", DateTime))

Table("decision_events", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("previous_state", String(32)),
      Column("state", String(32), nullable=False),
      Column("relay_state", String(16), nullable=False),
      Column("reason", Text, nullable=False),
      Column("confidence", Float),
      Column("created_at", DateTime))

Table("simulation_runs", metadata,
      Column("id", Integer, primary_key=True),
      Column("status", String(32), nullable=False),
      Column("speed", Float, nullable=False, default=1),
      Column("started_at", DateTime),
      Column("stopped_at", DateTime))

Table("overrides", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("mode", String(32), nullable=False),
      Column("reason", String(255)),
      Column("active", Boolean, nullable=False, default=True, server_default=true()),
      Column("created_at", DateTime),
      Column("cleared_at", DateTime))

Table("application_settings", metadata,
      Column("key", String(64), primary_key=True),
      Column("value", String(255), nullable=False),
      Column("updated_at", DateTime))

Table("settings", metadata,
      Column("key", String(64), primary_key=True),
      Column("value", String(255), nullable=False),
      Column("updated_at", DateTime))

Table("users", metadata,
      Column("id", Integer, primary_key=True),
      Column("username", String(128), unique=True, nullable=False),
      Column("password_hash", String(255), nullable=True),
      Column("role", String(16), nullable=False, default="viewer", server_default="viewer"),
      Column("active", Boolean, nullable=False, default=True, server_default=true()),
      Column("email", String(255), unique=True, nullable=True),
      Column("email_verified", Boolean, nullable=False, default=False, server_default=false()),
      Column("full_name", String(255), nullable=True),
      Column("auth_provider", String(32), nullable=False, default="password", server_default="password"),
      Column("failed_login_count", Integer, nullable=False, default=0, server_default="0"),
      Column("locked_until", DateTime, nullable=True),
      Column("last_login", DateTime, nullable=True),
      Column("session_version", Integer, nullable=False, default=1, server_default="1"),
      Column("created_at", DateTime))

Table("otp_codes", metadata,
      Column("id", Integer, primary_key=True),
      Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
      Column("email", String(255), nullable=False),
      Column("code_hash", String(255), nullable=False),
      Column("purpose", String(32), nullable=False),
      Column("attempts", Integer, nullable=False, default=0, server_default="0"),
      Column("max_attempts", Integer, nullable=False, default=5, server_default="5"),
      Column("used", Boolean, nullable=False, default=False, server_default=false()),
      Column("expires_at", DateTime, nullable=False),
      Column("created_at", DateTime, nullable=False))

Index("idx_otp_codes_email_purpose",
      metadata.tables["otp_codes"].c.email,
      metadata.tables["otp_codes"].c.purpose)

Table("audit_log", metadata,
      Column("id", Integer, primary_key=True),
      Column("timestamp", DateTime),
      Column("action", String(64), nullable=False),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="SET NULL")),
      Column("old_value", Text),
      Column("new_value", Text),
      Column("source", String(32), nullable=False),
      Column("details", Text),
      Column("username", String(128)))

Table("events", metadata,
      Column("id", Integer, primary_key=True),
      Column("timestamp", DateTime),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="SET NULL")),
      Column("event_type", String(32), nullable=False),
      Column("message", Text, nullable=False))

Table("engine_readings", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("timestamp", DateTime, nullable=False),
      Column("power_w", Float, nullable=False),
      Column("present", Boolean, nullable=False),
      Column("loads_on", Boolean, nullable=False))

Table("room_device_profiles", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), unique=True, nullable=False),
      Column("fans_count", Integer, nullable=False, default=2, server_default="2"),
      Column("fan_watts", Float, nullable=False, default=75.0, server_default="75.0"),
      Column("lights_count", Integer, nullable=False, default=4, server_default="4"),
      Column("light_watts", Float, nullable=False, default=20.0, server_default="20.0"),
      Column("projectors_count", Integer, nullable=False, default=1, server_default="1"),
      Column("projector_watts", Float, nullable=False, default=250.0, server_default="250.0"),
      Column("standby_watts", Float, nullable=False, default=50.0, server_default="50.0"),
      Column("source", String(32), nullable=False, default="pilot", server_default="pilot"),
      Column("updated_at", DateTime))

Table("pilot_observations", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("observed_date", String(16), nullable=False),
      Column("idle_minutes", Float, nullable=False),
      Column("with_system", Boolean, nullable=False, default=True),
      Column("source", String(32), nullable=False, default="pilot", server_default="pilot"),
      Column("notes", Text),
      Column("created_at", DateTime))

Table("accuracy_spot_checks", metadata,
      Column("id", Integer, primary_key=True),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False),
      Column("timestamp", DateTime, nullable=False),
      Column("system_state", String(16), nullable=False),
      Column("actual_state", String(16), nullable=False),
      Column("is_wrongful_cutoff", Boolean, nullable=False, default=False),
      Column("source", String(32), nullable=False, default="pilot", server_default="pilot"),
      Column("username", String(128)))

Table("relay_command_log", metadata,
      Column("id", Integer, primary_key=True),
      Column("timestamp", DateTime, nullable=False),
      Column("room_id", Integer, ForeignKey("rooms.id", ondelete="SET NULL")),
      Column("device", String(32), nullable=False),
      Column("requested_state", String(16), nullable=False),
      Column("driver", String(32), nullable=False),
      Column("status", String(32), nullable=False),
      Column("latency_ms", Float, nullable=False, default=0.0),
      Column("retry_count", Integer, nullable=False, default=0),
      Column("error_details", Text))


Index("idx_occupancy_readings_room_timestamp",
      metadata.tables["occupancy_readings"].c.room_id,
      metadata.tables["occupancy_readings"].c.timestamp)
Index("idx_energy_readings_room_timestamp",
      metadata.tables["energy_readings"].c.room_id,
      metadata.tables["energy_readings"].c.timestamp)
Index("idx_audit_log_timestamp",
      metadata.tables["audit_log"].c.timestamp)


@dataclass
class Room:
    id: int
    room_code: str
    name: str
    capacity: int
    occupied: bool
    operating_status: str
    estimated_power_kw: float
    estimated_solar_kw: float
    data_source: str

