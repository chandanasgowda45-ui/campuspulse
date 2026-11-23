"""
Migration 001 – Workspace foundation
=====================================
Idempotent: safe to run twice.  Run with:
    python migrations/001_workspace_migration.py [path/to/database.db]
Defaults to campuspulse.db in the project root.

SQLite specifics
-----------------
* PRIMARY KEY and UNIQUE constraints cannot be altered in-place on SQLite,
  so affected tables are rebuilt with the copy-table pattern:
    1. Rename old table → _old_<table>
    2. Create new table with correct schema
    3. Copy data
    4. Drop old table
  This keeps every existing id and sqlite_sequence value intact.
* workspace_id columns have NO DEFAULT – an insert that omits workspace_id
  will fail with NOT NULL constraint failed immediately.

PostgreSQL specifics (noted inline)
-------------------------------------
  Search for  # [PG]  comments for the equivalent ALTER TABLE statements.
"""

import sys
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ACCOUNT_LEVEL_ACTIONS = frozenset({
    "login", "logout", "otp_sent", "otp_verified", "otp_failed",
    "password_change", "registration", "email_verified",
    "account_locked", "account_unlocked",
})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _col_exists(cur, table, column):
    cur.execute(f"PRAGMA table_info({table})")
    return any(row[1] == column for row in cur.fetchall())


def _table_exists(cur, table):
    cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    )
    return cur.fetchone() is not None


def _index_exists(cur, name):
    cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (name,)
    )
    return cur.fetchone() is not None


def _get_seq(cur, table):
    cur.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,))
    r = cur.fetchone()
    return r[0] if r else None


def _set_seq(cur, table, seq):
    if seq is None:
        return
    cur.execute("SELECT 1 FROM sqlite_sequence WHERE name=?", (table,))
    if cur.fetchone():
        cur.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (seq, table))
    else:
        cur.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES (?,?)", (table, seq)
        )


def _rebuild(con, cur, table, ddl, insert_cols, select_expr=None, extra_indexes=None):
    """Copy-table rebuild that keeps ids, sequences, and re-creates indexes.

    insert_cols: comma-separated column names for the INSERT target.
    select_expr: comma-separated SELECT expressions (may include literals/CASE).
                 Defaults to insert_cols (plain column copy).
    """
    if select_expr is None:
        select_expr = insert_cols
    seq = _get_seq(cur, table)
    cur.execute(f"SELECT COUNT(*) FROM {table}")
    before = cur.fetchone()[0]

    cur.execute(f"ALTER TABLE {table} RENAME TO _old_{table}")
    cur.execute(ddl)
    cur.execute(
        f"INSERT INTO {table} ({insert_cols}) SELECT {select_expr} FROM _old_{table}"
    )
    cur.execute(f"SELECT COUNT(*) FROM {table}")
    after = cur.fetchone()[0]
    if before != after:
        raise RuntimeError(f"Row-count mismatch in {table}: {before} vs {after}")
    cur.execute(f"DROP TABLE _old_{table}")
    _set_seq(cur, table, seq)
    for idx_name, idx_cols in (extra_indexes or []):
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table}({idx_cols})"
        )
    con.commit()
    print(f"  Rebuilt {table}: {after} rows, seq={seq}")


# ---------------------------------------------------------------------------
# Main migration
# ---------------------------------------------------------------------------

def run_sqlite(db_path: str):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("PRAGMA foreign_keys = OFF")

    # ── 1. Create workspaces ───────────────────────────────────────────────
    if not _table_exists(cur, "workspaces"):
        cur.execute("""
            CREATE TABLE workspaces (
                id                            INTEGER PRIMARY KEY AUTOINCREMENT,
                name                          TEXT    NOT NULL,
                is_sample                     INTEGER NOT NULL DEFAULT 0,
                owner_id                      INTEGER REFERENCES users(id) ON DELETE SET NULL,
                tariff_per_kwh                REAL    NOT NULL DEFAULT 8.0,
                co2_kg_per_kwh                REAL    NOT NULL DEFAULT 0.71,
                vacancy_timeout_minutes       REAL    NOT NULL DEFAULT 10.0,
                warning_minutes_before_cutoff REAL    NOT NULL DEFAULT 5.0,
                occupancy_threshold           REAL    NOT NULL DEFAULT 0.5,
                created_at                    TEXT    DEFAULT CURRENT_TIMESTAMP
            )
        """)
        print("  Created table: workspaces")
    else:
        print("  Table workspaces already exists – skipping")

    # ── 2. Create workspace_members ────────────────────────────────────────
    if not _table_exists(cur, "workspace_members"):
        cur.execute("""
            CREATE TABLE workspace_members (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                user_id      INTEGER NOT NULL REFERENCES users(id)      ON DELETE CASCADE,
                role         TEXT    NOT NULL DEFAULT 'viewer'
                                    CHECK(role IN ('owner','admin','faculty','viewer')),
                created_at   TEXT    DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(workspace_id, user_id)
            )
        """)
        print("  Created table: workspace_members")
    else:
        print("  Table workspace_members already exists – skipping")

    # ── 3. Insert "Sample Campus" workspace ────────────────────────────────
    cur.execute(
        "SELECT id FROM workspaces WHERE name='Sample Campus' AND is_sample=1"
    )
    ws_row = cur.fetchone()
    if ws_row is None:
        def _setting(key, default):
            cur.execute("SELECT value FROM settings WHERE key=?", (key,))
            r = cur.fetchone()
            return float(r[0]) if r else default

        tariff  = _setting("tariff_per_kwh",                8.0)
        co2     = _setting("co2_kg_per_kwh",                0.71)
        vacancy = _setting("vacancy_timeout_minutes",       10.0)
        warning = _setting("warning_minutes_before_cutoff", 5.0)
        occ     = _setting("occupancy_threshold",            0.5)

        cur.execute("SELECT id FROM users WHERE id=16")
        owner = cur.fetchone()
        if owner is None:
            cur.execute(
                "SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1"
            )
            owner = cur.fetchone()
        owner_id = owner[0] if owner else None

        cur.execute("""
            INSERT INTO workspaces
                (name, is_sample, owner_id,
                 tariff_per_kwh, co2_kg_per_kwh,
                 vacancy_timeout_minutes, warning_minutes_before_cutoff,
                 occupancy_threshold)
            VALUES (?,1,?,?,?,?,?,?)
        """, ("Sample Campus", owner_id, tariff, co2, vacancy, warning, occ))
        ws_id = cur.lastrowid
        print(
            f"  Created workspace 'Sample Campus' id={ws_id} owner_id={owner_id}"
        )
        if owner_id:
            cur.execute("""
                INSERT OR IGNORE INTO workspace_members (workspace_id, user_id, role)
                VALUES (?,?,'owner')
            """, (ws_id, owner_id))
            print(f"  Added user {owner_id} as owner of workspace {ws_id}")
    else:
        ws_id = ws_row[0]
        print(f"  Workspace 'Sample Campus' id={ws_id} already exists – skipping")

    con.commit()

    # ── 4. Rebuild settings with (workspace_id, key) PK ───────────────────
    # [PG]: ALTER TABLE settings DROP CONSTRAINT settings_pkey;
    #       ALTER TABLE settings ADD COLUMN workspace_id INTEGER NOT NULL
    #           REFERENCES workspaces(id);
    #       UPDATE settings SET workspace_id = <ws_id>;
    #       ALTER TABLE settings ADD PRIMARY KEY (workspace_id, key);
    if not _col_exists(cur, "settings", "workspace_id"):
        _rebuild(
            con, cur,
            table="settings",
            ddl=f"""
                CREATE TABLE settings (
                    workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                    key          TEXT    NOT NULL,
                    value        TEXT    NOT NULL,
                    updated_at   TEXT,
                    PRIMARY KEY (workspace_id, key)
                )
            """,
            cols=f"{ws_id} AS workspace_id, key, value, updated_at",
        )
    else:
        print("  settings.workspace_id already exists – skipping rebuild")

    # ── 5. Rebuild rooms with UNIQUE(workspace_id, room_code) ─────────────
    # [PG]: ALTER TABLE rooms ADD COLUMN workspace_id INTEGER NOT NULL
    #           REFERENCES workspaces(id);
    #       UPDATE rooms SET workspace_id = <ws_id>;
    #       ALTER TABLE rooms DROP CONSTRAINT rooms_room_code_key;
    #       CREATE UNIQUE INDEX idx_rooms_ws_code ON rooms(workspace_id, room_code);
    if not _col_exists(cur, "rooms", "workspace_id"):
        _rebuild(
            con, cur,
            table="rooms",
            ddl="""
                CREATE TABLE rooms (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id        INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                    room_code           TEXT    NOT NULL,
                    name                TEXT    NOT NULL,
                    capacity            INTEGER NOT NULL,
                    occupied            INTEGER NOT NULL DEFAULT 0,
                    operating_status    TEXT    NOT NULL DEFAULT 'OFF',
                    estimated_power_kw  REAL    NOT NULL DEFAULT 0,
                    estimated_solar_kw  REAL    NOT NULL DEFAULT 0,
                    data_source         TEXT    NOT NULL,
                    created_at          TEXT,
                    updated_at          TEXT,
                    UNIQUE(workspace_id, room_code)
                )
            """,
            cols=f"id, {ws_id} AS workspace_id, room_code, name, capacity, occupied, "
                 "operating_status, estimated_power_kw, estimated_solar_kw, "
                 "data_source, created_at, updated_at",
            extra_indexes=[("idx_rooms_workspace_id", "workspace_id")],
        )
    else:
        print("  rooms.workspace_id already exists – skipping rebuild")

    # ── 6. Rebuild tables that need workspace_id WITHOUT any default ───────
    # Each gets its own schema; audit_log is nullable (account-level rows = NULL).
    # [PG]: For each table:
    #   ALTER TABLE <t> ADD COLUMN workspace_id INTEGER [NOT NULL]
    #       REFERENCES workspaces(id);
    #   UPDATE <t> SET workspace_id = <ws_id> [WHERE action NOT IN (...)];

    DIRECT = [
        # (table, nullable, DDL, col_list, extra_indexes)
        (
            "alerts", False,
            """
            CREATE TABLE alerts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id      INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
                severity     TEXT    NOT NULL,
                category     TEXT    NOT NULL,
                message      TEXT    NOT NULL,
                status       TEXT    NOT NULL DEFAULT 'OPEN',
                timestamp    TIMESTAMP,
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, room_id, severity, category, message, status, timestamp",
            [("idx_alerts_workspace_id", "workspace_id")],
        ),
        (
            "events", False,
            """
            CREATE TABLE events (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp    TIMESTAMP,
                room_id      INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
                event_type   TEXT    NOT NULL,
                message      TEXT    NOT NULL,
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, timestamp, room_id, event_type, message",
            [("idx_events_workspace_id", "workspace_id")],
        ),
        (
            "audit_log", True,  # nullable
            """
            CREATE TABLE audit_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp    TIMESTAMP,
                action       TEXT    NOT NULL,
                room_id      INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
                old_value    TEXT,
                new_value    TEXT,
                source       TEXT    NOT NULL,
                details      TEXT,
                username     TEXT,
                workspace_id INTEGER REFERENCES workspaces(id) ON DELETE SET NULL
            )""",
            "id, timestamp, action, room_id, old_value, new_value, source, details, username",
            [("idx_audit_log_workspace_id", "workspace_id")],
        ),
        (
            "energy_readings", False,
            """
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
            "id, room_id, power_kw, estimated_kwh, timestamp, scheduled, "
            "lights_kwh, fans_kwh, projector_kwh, "
            "lights_wasted_kwh, fans_wasted_kwh, projector_wasted_kwh, "
            "lights_saved_kwh, fans_saved_kwh, projector_saved_kwh",
            [("idx_energy_readings_workspace_id",    "workspace_id"),
             ("idx_energy_readings_room_timestamp",  "room_id, timestamp")],
        ),
        (
            "occupancy_readings", False,
            """
            CREATE TABLE occupancy_readings (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id        INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                occupied       INTEGER NOT NULL,
                occupant_count INTEGER NOT NULL DEFAULT 0,
                confidence     REAL,
                timestamp      TIMESTAMP NOT NULL,
                workspace_id   INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, room_id, occupied, occupant_count, confidence, timestamp",
            [("idx_occupancy_readings_workspace_id",   "workspace_id"),
             ("idx_occupancy_readings_room_timestamp", "room_id, timestamp")],
        ),
        (
            "ai_predictions", False,
            """
            CREATE TABLE ai_predictions (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id          INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
                prediction_type  TEXT    NOT NULL,
                predicted_value  REAL,
                confidence       REAL,
                timestamp        TIMESTAMP,
                workspace_id     INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, room_id, prediction_type, predicted_value, confidence, timestamp",
            [("idx_ai_predictions_workspace_id", "workspace_id")],
        ),
        (
            "anomaly_records", False,
            """
            CREATE TABLE anomaly_records (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id        INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
                anomaly_type   TEXT    NOT NULL,
                severity       TEXT    NOT NULL,
                observed_value REAL,
                timestamp      TIMESTAMP,
                workspace_id   INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, room_id, anomaly_type, severity, observed_value, timestamp",
            [("idx_anomaly_records_workspace_id", "workspace_id")],
        ),
        (
            "esg_reports", False,
            """
            CREATE TABLE esg_reports (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                period              TEXT NOT NULL,
                estimated_kwh_saved REAL NOT NULL,
                carbon_kg_saved     REAL NOT NULL,
                generated_at        TIMESTAMP,
                workspace_id        INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, period, estimated_kwh_saved, carbon_kg_saved, generated_at",
            [("idx_esg_reports_workspace_id", "workspace_id")],
        ),
        (
            "simulation_runs", False,
            """
            CREATE TABLE simulation_runs (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                status       TEXT NOT NULL,
                speed        REAL NOT NULL DEFAULT 1,
                started_at   TIMESTAMP,
                stopped_at   TIMESTAMP,
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE
            )""",
            "id, status, speed, started_at, stopped_at",
            [("idx_simulation_runs_workspace_id", "workspace_id")],
        ),
    ]

    for table, nullable, ddl, base_cols, extra_idx in DIRECT:
        if not _table_exists(cur, table):
            print(f"  Table {table} does not exist – skipping")
            continue
        if _col_exists(cur, table, "workspace_id"):
            print(f"  {table}.workspace_id already exists – skipping rebuild")
            continue

        # Backfill value for the new column during copy
        if not nullable:
            # Every existing row goes to Sample Campus
            full_cols = base_cols + f", {ws_id} AS workspace_id"
        else:
            # audit_log: set workspace_id = ws_id for workspace actions, NULL for account actions
            placeholders = ",".join(f"'{a}'" for a in sorted(ACCOUNT_LEVEL_ACTIONS))
            full_cols = (
                base_cols
                + f", CASE WHEN action NOT IN ({placeholders}) THEN {ws_id} ELSE NULL END AS workspace_id"
            )

        _rebuild(con, cur, table, ddl.strip(), full_cols, extra_idx)

    # ── 7. Rebuild alert_responses to fix its FK to alerts ─────────────────
    # The original DDL may still reference "_old_alerts" if alerts was rebuilt.
    cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='alert_responses'")
    ar_sql = (cur.fetchone() or {"sql": ""})[0] or ""
    if "_old_alerts" in ar_sql or "alert_responses" not in ar_sql:
        needs_ar_rebuild = True
    else:
        needs_ar_rebuild = False

    if needs_ar_rebuild:
        _rebuild(
            con, cur,
            table="alert_responses",
            ddl="""
                CREATE TABLE alert_responses (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    alert_id     INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
                    response     TEXT    NOT NULL,
                    responded_at TIMESTAMP
                )
            """,
            cols="id, alert_id, response, responded_at",
        )
    else:
        print("  alert_responses FK is clean – skipping rebuild")

    # ── 8. Remaining workspace_id indexes ──────────────────────────────────
    extra_indexes = [
        ("idx_settings_workspace_id",          "settings",          "workspace_id"),
        ("idx_workspace_members_workspace_id", "workspace_members", "workspace_id"),
        ("idx_workspace_members_user_id",      "workspace_members", "user_id"),
    ]
    for idx_name, table, column in extra_indexes:
        if not _index_exists(cur, idx_name):
            cur.execute(f"CREATE INDEX {idx_name} ON {table}({column})")
            print(f"  Created index {idx_name}")
        else:
            print(f"  Index {idx_name} already exists – skipping")

    con.commit()

    # ── 9. Consistency check ───────────────────────────────────────────────
    for child in ("energy_readings", "occupancy_readings"):
        cur.execute(f"""
            SELECT COUNT(*) FROM {child} c
            JOIN rooms r ON r.id = c.room_id
            WHERE c.workspace_id != r.workspace_id
        """)
        mismatch = cur.fetchone()[0]
        if mismatch:
            cur.execute(f"""
                UPDATE {child}
                SET workspace_id = (
                    SELECT r.workspace_id FROM rooms r WHERE r.id = {child}.room_id
                )
                WHERE workspace_id != (
                    SELECT r.workspace_id FROM rooms r WHERE r.id = {child}.room_id
                )
            """)
            con.commit()
            print(f"  Fixed {mismatch} workspace_id mismatches in {child}")
        else:
            print(f"  Consistency OK: {child}.workspace_id matches room")

    # ── 10. Final PRAGMA checks ────────────────────────────────────────────
    cur.execute("PRAGMA foreign_keys = ON")
    cur.execute("PRAGMA foreign_key_check")
    fkv = cur.fetchall()
    if fkv:
        print(f"\n  FOREIGN KEY VIOLATIONS ({len(fkv)}):")
        for v in fkv:
            print("   ", dict(v))
    else:
        print("  PRAGMA foreign_key_check: OK (0 violations)")

    cur.execute("PRAGMA integrity_check")
    ic = cur.fetchall()
    result = ic[0][0] if ic else "unknown"
    print(f"  PRAGMA integrity_check: {result}")
    if result != "ok":
        for row in ic:
            print("   ", row[0])

    con.close()
    print("\nMigration 001 completed successfully.")


def _row_counts(db_path: str) -> dict:
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r[0] for r in cur.fetchall()]
    counts = {}
    for t in tables:
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        counts[t] = cur.fetchone()[0]
    con.close()
    return counts


def _null_checks(db_path: str):
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    check_tables = [
        ("rooms",             True),
        ("alerts",            True),
        ("events",            True),
        ("energy_readings",   True),
        ("occupancy_readings",True),
        ("ai_predictions",    True),
        ("anomaly_records",   True),
        ("esg_reports",       True),
        ("simulation_runs",   True),
        ("settings",          True),
        ("audit_log",         False),
    ]
    for table, must_be_zero in check_tables:
        cur.execute(f"SELECT COUNT(*) FROM {table} WHERE workspace_id IS NULL")
        null_count = cur.fetchone()[0]
        if must_be_zero:
            status = "OK" if null_count == 0 else f"FAIL ({null_count} NULLs)"
            print(f"  {table}.workspace_id NULLs: {null_count}  → {status}")
        else:
            cur.execute(f"SELECT COUNT(*) FROM {table} WHERE workspace_id IS NOT NULL")
            non_null = cur.fetchone()[0]
            cur.execute(
                "SELECT action, COUNT(*) FROM audit_log "
                "WHERE workspace_id IS NULL GROUP BY action ORDER BY action"
            )
            by_action = {r[0]: r[1] for r in cur.fetchall()}
            print(
                f"  audit_log: {non_null} workspace rows, "
                f"{null_count} account-level NULLs {by_action}"
            )
    con.close()


def main():
    db_path = (
        sys.argv[1] if len(sys.argv) > 1
        else str(PROJECT_ROOT / "campuspulse.db")
    )
    print(f"Database: {db_path}\n")

    print("=== BEFORE ===")
    before = _row_counts(db_path)
    for t, c in sorted(before.items()):
        print(f"  {t}: {c}")

    print("\n=== MIGRATING ===")
    run_sqlite(db_path)

    print("\n=== AFTER ===")
    after = _row_counts(db_path)
    for t, c in sorted(after.items()):
        marker = (
            " <-- NEW" if t not in before
            else (" *** CHANGED" if c != before[t] else "")
        )
        print(f"  {t}: {c}{marker}")

    print("\n=== NULLABILITY CHECK ===")
    _null_checks(db_path)


if __name__ == "__main__":
    main()
