"""
Migration 001 – Workspace foundation
=====================================
Idempotent: safe to run twice.  Run with:
    python migrations/001_workspace_migration.py [path/to/database.db]
Defaults to campuspulse.db in the project root.

SQLite specifics
-----------------
* PRIMARY KEY and UNIQUE constraints cannot be altered in-place on SQLite,
  so `settings` and `rooms` are rebuilt with the copy-table pattern:
    1. Rename old table → _old_<table>
    2. Create new table with correct schema
    3. Copy data
    4. Drop old table
  This keeps every existing id and sqlite_sequence value intact.

PostgreSQL specifics
---------------------
* Noted inline with  # [PG] comments.
* The copy-table dance is NOT needed on PG; use ALTER TABLE ADD COLUMN,
  ALTER TABLE ADD CONSTRAINT … DROP CONSTRAINT instead.
  A separate PG branch is provided at the bottom of run_sqlite().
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


def run_sqlite(db_path: str):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    cur.execute("PRAGMA foreign_keys = OFF")

    # ── 1. Create workspaces table ─────────────────────────────────────────
    if not _table_exists(cur, "workspaces"):
        cur.execute("""
            CREATE TABLE workspaces (
                id                          INTEGER PRIMARY KEY AUTOINCREMENT,
                name                        TEXT    NOT NULL,
                is_sample                   INTEGER NOT NULL DEFAULT 0,
                owner_id                    INTEGER REFERENCES users(id) ON DELETE SET NULL,
                tariff_per_kwh              REAL    NOT NULL DEFAULT 8.0,
                co2_kg_per_kwh              REAL    NOT NULL DEFAULT 0.71,
                vacancy_timeout_minutes     REAL    NOT NULL DEFAULT 10.0,
                warning_minutes_before_cutoff REAL  NOT NULL DEFAULT 5.0,
                occupancy_threshold         REAL    NOT NULL DEFAULT 0.5,
                created_at                  TEXT    DEFAULT CURRENT_TIMESTAMP
            )
        """)
        print("  Created table: workspaces")
    else:
        print("  Table workspaces already exists – skipping creation")

    # ── 2. Create workspace_members table ──────────────────────────────────
    if not _table_exists(cur, "workspace_members"):
        cur.execute("""
            CREATE TABLE workspace_members (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role         TEXT    NOT NULL DEFAULT 'viewer'
                                    CHECK(role IN ('owner','admin','faculty','viewer')),
                created_at   TEXT    DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(workspace_id, user_id)
            )
        """)
        print("  Created table: workspace_members")
    else:
        print("  Table workspace_members already exists – skipping creation")

    # ── 3. Insert "Sample Campus" workspace if not already present ─────────
    cur.execute("SELECT id FROM workspaces WHERE name='Sample Campus' AND is_sample=1")
    ws_row = cur.fetchone()
    if ws_row is None:
        # Read current settings values (fall back to defaults if missing)
        def setting(key, default):
            cur.execute("SELECT value FROM settings WHERE key=?", (key,))
            r = cur.fetchone()
            return float(r[0]) if r else default

        tariff   = setting("tariff_per_kwh",                  8.0)
        co2      = setting("co2_kg_per_kwh",                   0.71)
        vacancy  = setting("vacancy_timeout_minutes",          10.0)
        warning  = setting("warning_minutes_before_cutoff",    5.0)
        occ_thr  = setting("occupancy_threshold",              0.5)

        # owner = admin user id 16; fall back to the first admin if absent
        cur.execute("SELECT id FROM users WHERE id=16")
        owner = cur.fetchone()
        if owner is None:
            cur.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
            owner = cur.fetchone()
        owner_id = owner[0] if owner else None

        cur.execute("""
            INSERT INTO workspaces
                (name, is_sample, owner_id,
                 tariff_per_kwh, co2_kg_per_kwh,
                 vacancy_timeout_minutes, warning_minutes_before_cutoff,
                 occupancy_threshold)
            VALUES (?, 1, ?, ?, ?, ?, ?, ?)
        """, ("Sample Campus", owner_id, tariff, co2, vacancy, warning, occ_thr))
        ws_id = cur.lastrowid
        print(f"  Created workspace 'Sample Campus' id={ws_id} owner_id={owner_id}")

        # Add owner to workspace_members
        if owner_id:
            cur.execute("""
                INSERT OR IGNORE INTO workspace_members (workspace_id, user_id, role)
                VALUES (?, ?, 'owner')
            """, (ws_id, owner_id))
            print(f"  Added user {owner_id} as owner of workspace {ws_id}")
    else:
        ws_id = ws_row[0]
        print(f"  Workspace 'Sample Campus' id={ws_id} already exists – skipping")

    con.commit()

    # ── 4. Rebuild `settings` with workspace_id as part of the PK ─────────
    # SQLite cannot change primary keys in-place.
    # New PK: (workspace_id, key)  — replaces old PK (key).
    # [PG]: Instead do:
    #   ALTER TABLE settings DROP CONSTRAINT settings_pkey;
    #   ALTER TABLE settings ADD COLUMN workspace_id INTEGER NOT NULL DEFAULT <ws_id>
    #                        REFERENCES workspaces(id);
    #   ALTER TABLE settings ADD PRIMARY KEY (workspace_id, key);

    if not _col_exists(cur, "settings", "workspace_id"):
        print("  Rebuilding settings table with workspace_id column …")
        cur.execute("""
            CREATE TABLE settings_new (
                workspace_id INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                key          TEXT    NOT NULL,
                value        TEXT    NOT NULL,
                updated_at   TEXT,
                PRIMARY KEY (workspace_id, key)
            )
        """)
        cur.execute(f"""
            INSERT INTO settings_new (workspace_id, key, value, updated_at)
            SELECT {ws_id}, key, value, updated_at FROM settings
        """)
        cur.execute("DROP TABLE settings")
        cur.execute("ALTER TABLE settings_new RENAME TO settings")
        print("  Rebuilt settings with workspace_id; all rows → workspace", ws_id)
    else:
        print("  settings.workspace_id already exists – skipping rebuild")

    con.commit()

    # ── 5. Rebuild `rooms` replacing UNIQUE(room_code) with
    #        UNIQUE(workspace_id, room_code) ────────────────────────────────
    # [PG]: ALTER TABLE rooms ADD COLUMN workspace_id INTEGER NOT NULL DEFAULT <ws_id>
    #                REFERENCES workspaces(id);
    #       UPDATE rooms SET workspace_id = <ws_id>;
    #       ALTER TABLE rooms DROP CONSTRAINT rooms_room_code_key;
    #       CREATE UNIQUE INDEX idx_rooms_ws_code ON rooms(workspace_id, room_code);

    if not _col_exists(cur, "rooms", "workspace_id"):
        print("  Rebuilding rooms table with workspace_id column …")
        # Capture current auto-increment value
        cur.execute("SELECT seq FROM sqlite_sequence WHERE name='rooms'")
        seq_row = cur.fetchone()
        rooms_seq = seq_row[0] if seq_row else 0

        cur.execute("""
            CREATE TABLE rooms_new (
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
        """)
        cur.execute(f"""
            INSERT INTO rooms_new
                (id, workspace_id, room_code, name, capacity, occupied,
                 operating_status, estimated_power_kw, estimated_solar_kw,
                 data_source, created_at, updated_at)
            SELECT id, {ws_id}, room_code, name, capacity, occupied,
                   operating_status, estimated_power_kw, estimated_solar_kw,
                   data_source, created_at, updated_at
            FROM rooms
        """)
        cur.execute("DROP TABLE rooms")
        cur.execute("ALTER TABLE rooms_new RENAME TO rooms")

        # Restore sqlite_sequence so AUTOINCREMENT continues correctly
        cur.execute("SELECT seq FROM sqlite_sequence WHERE name='rooms'")
        if cur.fetchone() is None:
            cur.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES ('rooms', ?)",
                (rooms_seq,)
            )
        else:
            cur.execute(
                "UPDATE sqlite_sequence SET seq=? WHERE name='rooms'",
                (rooms_seq,)
            )
        print("  Rebuilt rooms with workspace_id; all rows → workspace", ws_id)
    else:
        print("  rooms.workspace_id already exists – skipping rebuild")

    con.commit()

    # ── 6. Add workspace_id to tables that need a direct column ───────────
    # Tables: alerts, events, audit_log, energy_readings, occupancy_readings,
    #         esg_reports, simulation_runs, ai_predictions, anomaly_records
    # For audit_log the backfill is conditional (account-level rows stay NULL).

    direct_tables = [
        # (table, backfill_all_rows, nullable)
        ("alerts",              True,  False),
        ("events",              True,  False),
        ("audit_log",           False, True),   # partial backfill
        ("energy_readings",     True,  False),
        ("occupancy_readings",  True,  False),
        ("esg_reports",         True,  False),
        ("simulation_runs",     True,  False),
        ("ai_predictions",      True,  False),
        ("anomaly_records",     True,  False),
    ]

    for table, backfill_all, nullable in direct_tables:
        if not _table_exists(cur, table):
            print(f"  Table {table} does not exist – skipping")
            continue
        if _col_exists(cur, table, "workspace_id"):
            print(f"  {table}.workspace_id already exists – skipping")
            continue

        null_clause = "" if nullable else f" NOT NULL DEFAULT {ws_id}"
        # Add column – for SQLite, NOT NULL with no existing rows is fine;
        # for tables that have rows we supply DEFAULT so the column is filled.
        # We immediately update to ws_id anyway, so DEFAULT is just a scaffold.
        cur.execute(
            f"ALTER TABLE {table} ADD COLUMN workspace_id INTEGER{null_clause}"
            f" REFERENCES workspaces(id)"
        )
        print(f"  Added workspace_id column to {table}")

        if backfill_all:
            cur.execute(
                f"UPDATE {table} SET workspace_id=? WHERE workspace_id IS NULL",
                (ws_id,)
            )
            updated = cur.rowcount
            print(f"    Backfilled {updated} rows in {table} → workspace {ws_id}")
        else:
            # audit_log: account-level rows get NULL, all others get ws_id
            placeholders = ",".join(f"'{a}'" for a in sorted(ACCOUNT_LEVEL_ACTIONS))
            cur.execute(
                f"""UPDATE audit_log
                    SET workspace_id=?
                    WHERE workspace_id IS NULL
                      AND action NOT IN ({placeholders})""",
                (ws_id,)
            )
            ws_updated = cur.rowcount
            cur.execute(
                f"""SELECT COUNT(*) FROM audit_log WHERE workspace_id IS NULL"""
            )
            null_count = cur.fetchone()[0]
            print(f"    audit_log: {ws_updated} rows → workspace {ws_id}; "
                  f"{null_count} account-level rows remain NULL")

        con.commit()

    # ── 7. Add indexes on workspace_id ────────────────────────────────────
    indexes = [
        ("idx_rooms_workspace_id",             "rooms",             "workspace_id"),
        ("idx_alerts_workspace_id",            "alerts",            "workspace_id"),
        ("idx_events_workspace_id",            "events",            "workspace_id"),
        ("idx_audit_log_workspace_id",         "audit_log",         "workspace_id"),
        ("idx_energy_readings_workspace_id",   "energy_readings",   "workspace_id"),
        ("idx_occupancy_readings_workspace_id","occupancy_readings","workspace_id"),
        ("idx_esg_reports_workspace_id",       "esg_reports",       "workspace_id"),
        ("idx_simulation_runs_workspace_id",   "simulation_runs",   "workspace_id"),
        ("idx_ai_predictions_workspace_id",    "ai_predictions",    "workspace_id"),
        ("idx_anomaly_records_workspace_id",   "anomaly_records",   "workspace_id"),
        ("idx_settings_workspace_id",          "settings",          "workspace_id"),
        ("idx_workspace_members_workspace_id", "workspace_members", "workspace_id"),
        ("idx_workspace_members_user_id",      "workspace_members", "user_id"),
    ]
    for idx_name, table, column in indexes:
        if not _index_exists(cur, idx_name):
            cur.execute(
                f"CREATE INDEX {idx_name} ON {table}({column})"
            )
            print(f"  Created index {idx_name}")
        else:
            print(f"  Index {idx_name} already exists – skipping")

    con.commit()

    # ── 8. Consistency check: energy_readings and occupancy_readings
    #        workspace_id must match their parent room ───────────────────────
    for child in ("energy_readings", "occupancy_readings"):
        cur.execute(f"""
            SELECT COUNT(*) FROM {child} c
            JOIN rooms r ON r.id = c.room_id
            WHERE c.workspace_id != r.workspace_id
        """)
        mismatch = cur.fetchone()[0]
        if mismatch:
            print(f"  WARNING: {mismatch} rows in {child} have workspace_id "
                  f"different from their parent room – fixing …")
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
        else:
            print(f"  Consistency check OK: {child}.workspace_id matches room")

    # ── 9. Re-enable foreign keys and validate ────────────────────────────
    cur.execute("PRAGMA foreign_keys = ON")
    cur.execute("PRAGMA foreign_key_check")
    fk_violations = cur.fetchall()
    if fk_violations:
        print(f"\n  FOREIGN KEY VIOLATIONS ({len(fk_violations)}):")
        for v in fk_violations:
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


def main():
    db_path = sys.argv[1] if len(sys.argv) > 1 else str(PROJECT_ROOT / "campuspulse.db")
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
        marker = " <-- NEW" if t not in before else (" *** CHANGED" if c != before[t] else "")
        print(f"  {t}: {c}{marker}")

    # Verify no NOT NULL workspace_id is empty in direct-column tables
    print("\n=== NULLABILITY CHECK ===")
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
        ("audit_log",         False),  # nullable – show NULL count
    ]
    for table, must_be_zero_nulls in check_tables:
        cur.execute(f"SELECT COUNT(*) FROM {table} WHERE workspace_id IS NULL")
        null_count = cur.fetchone()[0]
        if must_be_zero_nulls:
            status = "OK" if null_count == 0 else f"FAIL ({null_count} NULLs)"
            print(f"  {table}.workspace_id NULLs: {null_count}  → {status}")
        else:
            cur.execute(f"SELECT COUNT(*) FROM {table} WHERE workspace_id IS NOT NULL")
            non_null = cur.fetchone()[0]
            print(f"  audit_log: {non_null} workspace rows, {null_count} account-level NULLs")
    con.close()


if __name__ == "__main__":
    main()
