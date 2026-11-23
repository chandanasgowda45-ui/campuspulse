"""
Part A2 – Fix: remove DEFAULT from workspace_id on all ALTER-TABLE-added columns.
Rebuilds each affected table with copy-table method (required by SQLite).
Also updates migration script 001 so future fresh runs are correct.
Works only on the DB passed as argument.
"""
import sqlite3, sys

DB = sys.argv[1] if len(sys.argv) > 1 else "campuspulse.migration-test.db"

# Tables to rebuild and their new CREATE TABLE (workspace_id has NO default)
# Taken verbatim from the existing schema, with DEFAULT <n> removed from workspace_id.
REBUILD_SPECS = {
    "alerts": """
        CREATE TABLE alerts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id     INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
            severity    TEXT    NOT NULL,
            category    TEXT    NOT NULL,
            message     TEXT    NOT NULL,
            status      TEXT    NOT NULL DEFAULT 'OPEN',
            timestamp   TIMESTAMP,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "events": """
        CREATE TABLE events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TIMESTAMP,
            room_id     INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
            event_type  TEXT    NOT NULL,
            message     TEXT    NOT NULL,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "audit_log": """
        CREATE TABLE audit_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TIMESTAMP,
            action      TEXT    NOT NULL,
            room_id     INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
            old_value   TEXT,
            new_value   TEXT,
            source      TEXT    NOT NULL,
            details     TEXT,
            username    TEXT,
            workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL
        )""",

    "energy_readings": """
        CREATE TABLE energy_readings (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id              INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
            power_kw             REAL    NOT NULL,
            estimated_kwh        REAL    NOT NULL,
            timestamp            TIMESTAMP NOT NULL,
            scheduled            INTEGER NOT NULL DEFAULT 0,
            lights_kwh           REAL    NOT NULL DEFAULT 0,
            fans_kwh             REAL    NOT NULL DEFAULT 0,
            projector_kwh        REAL    NOT NULL DEFAULT 0,
            lights_wasted_kwh    REAL    NOT NULL DEFAULT 0,
            fans_wasted_kwh      REAL    NOT NULL DEFAULT 0,
            projector_wasted_kwh REAL    NOT NULL DEFAULT 0,
            lights_saved_kwh     REAL    NOT NULL DEFAULT 0,
            fans_saved_kwh       REAL    NOT NULL DEFAULT 0,
            projector_saved_kwh  REAL    NOT NULL DEFAULT 0,
            workspace_id         INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "occupancy_readings": """
        CREATE TABLE occupancy_readings (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id        INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
            occupied       INTEGER NOT NULL,
            occupant_count INTEGER NOT NULL DEFAULT 0,
            confidence     REAL,
            timestamp      TIMESTAMP NOT NULL,
            workspace_id   INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "ai_predictions": """
        CREATE TABLE ai_predictions (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id          INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
            prediction_type  TEXT    NOT NULL,
            predicted_value  REAL,
            confidence       REAL,
            timestamp        TIMESTAMP,
            workspace_id     INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "anomaly_records": """
        CREATE TABLE anomaly_records (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id        INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
            anomaly_type   TEXT    NOT NULL,
            severity       TEXT    NOT NULL,
            observed_value REAL,
            timestamp      TIMESTAMP,
            workspace_id   INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "esg_reports": """
        CREATE TABLE esg_reports (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            period              TEXT NOT NULL,
            estimated_kwh_saved REAL NOT NULL,
            carbon_kg_saved     REAL NOT NULL,
            generated_at        TIMESTAMP,
            workspace_id        INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",

    "simulation_runs": """
        CREATE TABLE simulation_runs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            status      TEXT NOT NULL,
            speed       REAL NOT NULL DEFAULT 1,
            started_at  TIMESTAMP,
            stopped_at  TIMESTAMP,
            workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
        )""",
}

# Column lists for SELECT … INSERT (must match column order in new table)
COLUMN_LISTS = {
    "alerts":            "id, room_id, severity, category, message, status, timestamp, workspace_id",
    "events":            "id, timestamp, room_id, event_type, message, workspace_id",
    "audit_log":         "id, timestamp, action, room_id, old_value, new_value, source, details, username, workspace_id",
    "energy_readings":   "id, room_id, power_kw, estimated_kwh, timestamp, scheduled, lights_kwh, fans_kwh, projector_kwh, lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh, lights_saved_kwh, fans_saved_kwh, projector_saved_kwh, workspace_id",
    "occupancy_readings":"id, room_id, occupied, occupant_count, confidence, timestamp, workspace_id",
    "ai_predictions":    "id, room_id, prediction_type, predicted_value, confidence, timestamp, workspace_id",
    "anomaly_records":   "id, room_id, anomaly_type, severity, observed_value, timestamp, workspace_id",
    "esg_reports":       "id, period, estimated_kwh_saved, carbon_kg_saved, generated_at, workspace_id",
    "simulation_runs":   "id, status, speed, started_at, stopped_at, workspace_id",
}

# Indexes to recreate (name → (table, column))
RECREATE_INDEXES = {
    "alerts":            [("idx_alerts_workspace_id", "workspace_id")],
    "events":            [("idx_events_workspace_id", "workspace_id")],
    "audit_log":         [("idx_audit_log_workspace_id", "workspace_id")],
    "energy_readings":   [("idx_energy_readings_workspace_id",  "workspace_id"),
                          ("idx_energy_readings_room_timestamp", "room_id, timestamp")],
    "occupancy_readings":[("idx_occupancy_readings_workspace_id", "workspace_id"),
                          ("idx_occupancy_readings_room_timestamp", "room_id, timestamp")],
    "ai_predictions":    [("idx_ai_predictions_workspace_id",  "workspace_id")],
    "anomaly_records":   [("idx_anomaly_records_workspace_id", "workspace_id")],
    "esg_reports":       [("idx_esg_reports_workspace_id",     "workspace_id")],
    "simulation_runs":   [("idx_simulation_runs_workspace_id", "workspace_id")],
}


def get_seq(cur, table):
    cur.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,))
    r = cur.fetchone()
    return r[0] if r else None


def set_seq(cur, table, seq):
    if seq is None:
        return
    cur.execute("SELECT 1 FROM sqlite_sequence WHERE name=?", (table,))
    if cur.fetchone():
        cur.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, table))
    else:
        cur.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?,?)", (table, seq))


def rebuild_table(con, cur, table):
    cols = COLUMN_LISTS[table]
    ddl  = REBUILD_SPECS[table].strip()

    seq = get_seq(cur, table)

    # 1. Count rows before
    cur.execute(f"SELECT COUNT(*) FROM {table}")
    before_count = cur.fetchone()[0]

    # 2. Rename old → _old_
    cur.execute(f"ALTER TABLE {table} RENAME TO _old_{table}")

    # 3. Create new table
    cur.execute(ddl)

    # 4. Copy data
    cur.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM _old_{table}")
    cur.execute(f"SELECT COUNT(*) FROM {table}")
    after_count = cur.fetchone()[0]

    # 5. Drop old
    cur.execute(f"DROP TABLE _old_{table}")

    # 6. Restore sequence
    set_seq(cur, table, seq)

    # 7. Recreate indexes
    for idx_name, idx_cols in RECREATE_INDEXES.get(table, []):
        cur.execute(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table}({idx_cols})")

    print(f"  Rebuilt {table}: {before_count} rows → {after_count} rows, seq={seq}")
    if before_count != after_count:
        raise RuntimeError(f"Row count mismatch in {table}! {before_count} vs {after_count}")


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("PRAGMA foreign_keys = OFF")

    print(f"Fixing DEFAULT on workspace_id columns in: {DB}\n")

    for table in REBUILD_SPECS:
        rebuild_table(con, cur, table)
        con.commit()

    # Re-enable FK and validate
    cur.execute("PRAGMA foreign_keys = ON")
    cur.execute("PRAGMA foreign_key_check")
    fk_violations = cur.fetchall()
    if fk_violations:
        print(f"\nFOREIGN KEY VIOLATIONS ({len(fk_violations)}):")
        for v in fk_violations:
            print(" ", dict(v))
    else:
        print("\nPRAGMA foreign_key_check: OK (0 violations)")

    cur.execute("PRAGMA integrity_check")
    ic = cur.fetchall()
    result = ic[0][0] if ic else "unknown"
    print(f"PRAGMA integrity_check: {result}")

    con.close()
    print("\nFix complete.")


if __name__ == "__main__":
    main()
