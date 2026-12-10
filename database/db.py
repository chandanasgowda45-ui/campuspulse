import re
import sqlite3
import datetime
from pathlib import Path
from threading import Lock

# Register explicit sqlite3 datetime/date adapters and converters (Python 3.12+ clean compatibility)
sqlite3.register_adapter(datetime.datetime, lambda d: d.isoformat(" "))
sqlite3.register_adapter(datetime.date, lambda d: d.isoformat())
sqlite3.register_converter("timestamp", lambda b: datetime.datetime.fromisoformat(b.decode()))
sqlite3.register_converter("datetime", lambda b: datetime.datetime.fromisoformat(b.decode()))
sqlite3.register_converter("date", lambda b: datetime.date.fromisoformat(b.decode()))

from flask import g, current_app
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from database.models import metadata


_engines = {}
_engines_lock = Lock()


class CompatibleRow:
    def __init__(self, mapping):
        self._mapping = dict(mapping)

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self._mapping.values())[key]
        return self._mapping[key]

    def keys(self):
        return self._mapping.keys()

    def __iter__(self):
        return iter(self._mapping.values())

    def __len__(self):
        return len(self._mapping)

    def get(self, key, default=None):
        return self._mapping.get(key, default)


class CompatibleResult:
    def __init__(self, result):
        self._result = result

    def fetchall(self):
        if self._result is None:
            return []
        return [CompatibleRow(dict(row._mapping)) for row in self._result.fetchall()]

    def fetchone(self):
        if self._result is None:
            return None
        row = self._result.fetchone()
        return CompatibleRow(dict(row._mapping)) if row is not None else None

    def __iter__(self):
        if self._result is None:
            return iter(())
        return iter(CompatibleRow(dict(row._mapping))
                    for row in self._result.fetchall())


class StaticResult:
    def __init__(self, rows):
        self.rows = [CompatibleRow(row) for row in rows]

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def __iter__(self):
        return iter(self.rows)


class DatabaseConnection:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def _convert_placeholders(statement):
        params = []

        def replace(_match):
            index = len(params)
            params.append(index)
            return f":p{index}"

        converted = re.sub(r"\?", replace, statement)
        return converted, params

    def execute(self, statement, params=None):
        statement = str(statement).strip()
        try:
            pragma_match = re.match(
                r"PRAGMA\s+table_info\(([^)]+)\)", statement, flags=re.I
            )
            if pragma_match and self.connection.dialect.name == "sqlite":
                table_name = pragma_match.group(1)
                rows = inspect(self.connection).get_columns(table_name)
                return StaticResult([
                    {"name": row["name"], "type": str(row["type"]),
                     "notnull": row["nullable"] is False}
                    for row in rows
                ])
            if isinstance(params, dict):
                sql = statement
                bound = params
            elif isinstance(params, (tuple, list)):
                sql, indexes = self._convert_placeholders(statement)
                bound = {f"p{index}": value for index, value in zip(indexes, params)}
            else:
                sql = statement
                bound = params

            if "INSERT OR IGNORE INTO" in sql.upper():
                if self.connection.dialect.name == "sqlite":
                    sql = re.sub(
                        r"INSERT\s+OR\s+IGNORE\s+INTO",
                        "INSERT OR IGNORE INTO",
                        sql,
                        flags=re.IGNORECASE,
                    )
                else:
                    sql = re.sub(
                        r"INSERT\s+OR\s+IGNORE\s+INTO",
                        "INSERT INTO",
                        sql,
                        flags=re.IGNORECASE,
                    )
                    sql = f"{sql} ON CONFLICT DO NOTHING"
                result = self.connection.execute(text(sql), bound or {})
                if hasattr(result, "returns_rows") and not result.returns_rows:
                    return CompatibleResult(None)
                return CompatibleResult(result)

            result = self.connection.execute(text(sql), bound or {})
            return CompatibleResult(result)
        except SQLAlchemyError:
            self.connection.rollback()
            raise

    def executemany(self, statement, rows):
        try:
            sql, _ = self._convert_placeholders(statement)
            return self.connection.execute(text(sql), rows)
        except SQLAlchemyError:
            self.connection.rollback()
            raise

    def executescript(self, script):
        for statement in script.split(";"):
            statement = statement.strip()
            if statement:
                self.execute(statement)

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


def _database_url():
    url = current_app.config.get("DATABASE_URL")
    if url:
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url
    path = Path(current_app.config.get("DATABASE_PATH", "campuspulse.db"))
    if not path.is_absolute():
        path = Path(current_app.root_path) / path
    return f"sqlite:///{path.as_posix()}"


def get_engine():
    url = _database_url()
    with _engines_lock:
        if url not in _engines:
            if url.startswith("sqlite"):
                engine = create_engine(url, pool_pre_ping=True)
            else:
                engine = create_engine(
                    url,
                    pool_pre_ping=True,
                    pool_size=10,
                    max_overflow=20,
                    pool_recycle=1800,
                )
            _engines[url] = engine
        return _engines[url]


def get_db():
    if "db" not in g:
        g.db = DatabaseConnection(get_engine().connect())
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        if _error is not None:
            db.rollback()
        db.close()


def write_audit_log(db, action, room_id=None, old_value=None,
                    new_value=None, source="api", details="", username=None):
    if username is None:
        try:
            from flask_login import current_user
            if current_user.is_authenticated:
                username = current_user.username
        except Exception:
            pass
    db.execute(
        """INSERT INTO audit_log
           (action, room_id, old_value, new_value, source, details, username)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (action, room_id, old_value, new_value, source, details, username),
    )


def init_db():
    engine = get_engine()
    metadata.create_all(engine)

    # Additive tables for Pilot Mode & Relay Gateway
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS room_device_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER UNIQUE NOT NULL,
                fans_count INTEGER NOT NULL DEFAULT 2,
                fan_watts FLOAT NOT NULL DEFAULT 75.0,
                lights_count INTEGER NOT NULL DEFAULT 4,
                light_watts FLOAT NOT NULL DEFAULT 20.0,
                projectors_count INTEGER NOT NULL DEFAULT 1,
                projector_watts FLOAT NOT NULL DEFAULT 250.0,
                standby_watts FLOAT NOT NULL DEFAULT 50.0,
                source VARCHAR(32) NOT NULL DEFAULT 'pilot',
                updated_at DATETIME,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS pilot_observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                observed_date VARCHAR(16) NOT NULL,
                idle_minutes FLOAT NOT NULL,
                with_system BOOLEAN NOT NULL DEFAULT 1,
                source VARCHAR(32) NOT NULL DEFAULT 'pilot',
                notes TEXT,
                created_at DATETIME,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS accuracy_spot_checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                timestamp DATETIME NOT NULL,
                system_state VARCHAR(16) NOT NULL,
                actual_state VARCHAR(16) NOT NULL,
                is_wrongful_cutoff BOOLEAN NOT NULL DEFAULT 0,
                source VARCHAR(32) NOT NULL DEFAULT 'pilot',
                username VARCHAR(128),
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS relay_command_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp DATETIME NOT NULL,
                room_id INTEGER,
                device VARCHAR(32) NOT NULL,
                requested_state VARCHAR(16) NOT NULL,
                driver VARCHAR(32) NOT NULL,
                status VARCHAR(32) NOT NULL,
                latency_ms FLOAT NOT NULL DEFAULT 0.0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                error_details TEXT,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE SET NULL
            )
        """)

        connection.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS user_rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                room_id INTEGER,
                block VARCHAR(64),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
            )
        """)
        for col, ctype, default in [
            ("room_type", "VARCHAR(32)", "'classroom'"),
            ("camera_enabled", "BOOLEAN", "1"),
            ("privacy_zone", "BOOLEAN", "0"),
            ("control_mode", "VARCHAR(32)", "'AUTO'"),
            ("hold_until", "DATETIME", "NULL"),
            ("closing_time", "VARCHAR(8)", "'18:30'"),
            ("ai_status", "VARCHAR(32)", "'OK'"),
            ("last_ai_heartbeat", "DATETIME", "NULL"),
        ]:
            if col not in {c["name"] for c in inspect(engine).get_columns("rooms")}:
                connection.exec_driver_sql(f"ALTER TABLE rooms ADD COLUMN {col} {ctype} DEFAULT {default}")
        for col, ctype, default in [
            ("ac_count", "INTEGER", "1"),
            ("ac_watts", "FLOAT", "1500.0"),
        ]:
            if col not in {c["name"] for c in inspect(engine).get_columns("room_device_profiles")}:
                connection.exec_driver_sql(f"ALTER TABLE room_device_profiles ADD COLUMN {col} {ctype} DEFAULT {default}")
    inspector = inspect(engine)
    if "energy_readings" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("energy_readings")}
        extras = (
            "scheduled", "lights_kwh", "fans_kwh", "projector_kwh",
            "lights_wasted_kwh", "fans_wasted_kwh", "projector_wasted_kwh",
            "lights_saved_kwh", "fans_saved_kwh", "projector_saved_kwh",
        )
        for column in extras:
            if column not in columns:
                with engine.begin() as connection:
                    type_name = "BOOLEAN" if column == "scheduled" else "FLOAT"
                    default = "FALSE" if column == "scheduled" else "0"
                    connection.exec_driver_sql(
                        f"ALTER TABLE energy_readings ADD COLUMN {column} {type_name} "
                        f"NOT NULL DEFAULT {default}"
                    )

    if "users" in inspector.get_table_names():
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        user_extras = (
            ("email", "VARCHAR(255)", "NULL"),
            ("email_verified", "BOOLEAN", "0"),
            ("full_name", "VARCHAR(255)", "NULL"),
            ("auth_provider", "VARCHAR(32)", "'password'"),
            ("failed_login_count", "INTEGER", "0"),
            ("locked_until", "DATETIME", "NULL"),
            ("last_login", "DATETIME", "NULL"),
            ("session_version", "INTEGER", "1"),
        )
        for column, type_name, default in user_extras:
            if column not in user_columns:
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        f'ALTER TABLE "users" ADD COLUMN "{column}" {type_name} DEFAULT {default}'
                    )

    if engine.dialect.name == "sqlite":
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql(
                'CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique ON users(email) WHERE email IS NOT NULL'
            )
    else:
        with engine.begin() as connection:
            defaults = (
                ("rooms", "occupied", "BOOLEAN", "false"),
                ("rooms", "operating_status", "TEXT", "'OFF'"),
                ("rooms", "estimated_power_kw", "DOUBLE PRECISION", "0"),
                ("rooms", "estimated_solar_kw", "DOUBLE PRECISION", "0"),
                ("occupancy_readings", "occupant_count", "INTEGER", "0"),
                ("alerts", "status", "TEXT", "'OPEN'"),
                ("overrides", "active", "BOOLEAN", "true"),
                ("users", "active", "BOOLEAN", "true"),
                ("energy_readings", "scheduled", "BOOLEAN", "false"),
                ("simulation_runs", "speed", "DOUBLE PRECISION", "1"),
            )
            for table, column, type_name, default in defaults:
                connection.exec_driver_sql(
                    f'ALTER TABLE "{table}" ALTER COLUMN "{column}" '
                    f"SET DEFAULT {default}"
                )
    db = get_db()
    db.execute("""
        CREATE TABLE IF NOT EXISTS user_rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            room_id INTEGER,
            block VARCHAR(64),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
        )
    """)
    inspector = inspect(engine)
    room_cols = {c["name"] for c in inspector.get_columns("rooms")}
    for col, ctype, default in [
        ("room_type", "VARCHAR(32)", "'classroom'"),
        ("camera_enabled", "BOOLEAN", "1"),
        ("privacy_zone", "BOOLEAN", "0"),
        ("control_mode", "VARCHAR(32)", "'AUTO'"),
        ("hold_until", "DATETIME", "NULL"),
        ("closing_time", "VARCHAR(8)", "'18:30'"),
        ("ai_status", "VARCHAR(32)", "'OK'"),
        ("last_ai_heartbeat", "DATETIME", "NULL"),
    ]:
        if col not in room_cols:
            db.execute(f"ALTER TABLE rooms ADD COLUMN {col} {ctype} DEFAULT {default}")
    prof_cols = {c["name"] for c in inspector.get_columns("room_device_profiles")}
    for col, ctype, default in [
        ("ac_count", "INTEGER", "1"),
        ("ac_watts", "FLOAT", "1500.0"),
    ]:
        if col not in prof_cols:
            db.execute(f"ALTER TABLE room_device_profiles ADD COLUMN {col} {ctype} DEFAULT {default}")
    for table_name in ("occupancy_readings", "energy_readings", "audit_log"):
        if table_name not in inspector.get_table_names():
            continue
    db.commit()


def record_event(db, room_id, event_type, message, timestamp=None):
    db.execute(
        """INSERT INTO events
           (timestamp, room_id, event_type, message)
           VALUES (?, ?, ?, ?)""",
        (timestamp, room_id, event_type, message),
    )
    db.commit()


def record_reading(db, room_id, timestamp, power_w, present, loads_on):
    db.execute(
        """INSERT INTO engine_readings
           (room_id, timestamp, power_w, present, loads_on)
           VALUES (?, ?, ?, ?, ?)""",
        (room_id, timestamp, power_w, int(present), int(loads_on)),
    )
    db.commit()


def normalize_database_url(url: str) -> str:
    """Normalize postgres:// or postgresql:// URLs to postgresql+psycopg://."""
    if not url:
        return url
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    if url.startswith("postgresql://") and "+psycopg" not in url:
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    return url
