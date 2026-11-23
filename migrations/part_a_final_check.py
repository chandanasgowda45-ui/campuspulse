"""
Final state check on campuspulse.migration-test.db after the fix.
1. FK and integrity checks (fresh connection)
2. Confirm no DEFAULT on workspace_id in any rebuilt table
3. NOT NULL workspace_id test: attempt inserts without workspace_id
4. Print final CREATE TABLE for all 13 tables
"""
import sqlite3, sys

DB = sys.argv[1] if len(sys.argv) > 1 else "campuspulse.migration-test.db"

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys = ON")

print("=" * 60)
print("PRAGMA foreign_key_check")
cur.execute("PRAGMA foreign_key_check")
fkv = cur.fetchall()
if fkv:
    print(f"  VIOLATIONS: {len(fkv)}")
    for v in fkv:
        print("  ", dict(v))
else:
    print("  OK – 0 violations")

print("\nPRAGMA integrity_check")
cur.execute("PRAGMA integrity_check")
print(" ", cur.fetchone()[0])

print("\n" + "=" * 60)
print("CREATE TABLE statements (workspace_id must have no DEFAULT)")
print("=" * 60)
TABLES = [
    "workspaces","workspace_members","settings","rooms",
    "alerts","events","audit_log","energy_readings",
    "occupancy_readings","ai_predictions","anomaly_records",
    "esg_reports","simulation_runs",
]
for t in TABLES:
    cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,))
    row = cur.fetchone()
    sql = row[0] if row else "NOT FOUND"
    # Flag any workspace_id DEFAULT that slipped through
    has_default = "workspace_id" in sql and "DEFAULT" in sql.upper() and \
                  sql.upper().index("DEFAULT") > sql.upper().index("WORKSPACE_ID")
    flag = "  <-- WARNING: workspace_id has DEFAULT" if has_default else ""
    print(f"\n-- {t}{flag}")
    print(sql)

print("\n" + "=" * 60)
print("A4: NOT NULL constraint test")
print("=" * 60)

ws_id = 1
# Get a valid room_id for FK compliance
cur.execute("SELECT id FROM rooms LIMIT 1")
room_row = cur.fetchone()
room_id = room_row[0] if room_row else 1

for table, stmt in [
    ("rooms",
     "INSERT INTO rooms (workspace_id, room_code, name, capacity, data_source) "
     "VALUES (NULL, 'TEST', 'Test Room', 30, 'SIMULATED')"),
    ("alerts",
     "INSERT INTO alerts (workspace_id, room_id, severity, category, message) "
     f"VALUES (NULL, {room_id}, 'WARNING', 'TEST', 'msg')"),
    ("energy_readings",
     f"INSERT INTO energy_readings (workspace_id, room_id, power_kw, estimated_kwh, timestamp) "
     f"VALUES (NULL, {room_id}, 1.0, 0.1, '2026-01-01')"),
]:
    cur.execute("BEGIN")
    try:
        cur.execute(stmt)
        cur.execute("ROLLBACK")
        print(f"  {table}: INSERT succeeded (WRONG – should fail)")
    except sqlite3.IntegrityError as e:
        cur.execute("ROLLBACK")
        print(f"  {table}: raised IntegrityError as expected → {e}")

print("\n" + "=" * 60)
print("A3c: rooms unique indexes")
print("=" * 60)
cur.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='rooms'")
for r in cur.fetchall():
    print(f"  {r[0]}: {r[1]}")

print("\n" + "=" * 60)
print("Row counts")
print("=" * 60)
cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
tables = [r[0] for r in cur.fetchall()]
for t in tables:
    cur.execute(f"SELECT COUNT(*) FROM {t}")
    print(f"  {t}: {cur.fetchone()[0]}")

con.close()
