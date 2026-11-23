"""Part A – inspect and fix campuspulse.migration-test.db"""
import sqlite3, sys, textwrap

DB = sys.argv[1] if len(sys.argv) > 1 else "campuspulse.migration-test.db"

INSPECT_TABLES = [
    "workspaces", "workspace_members", "settings", "rooms",
    "alerts", "events", "audit_log", "energy_readings",
    "occupancy_readings", "ai_predictions", "anomaly_records",
    "esg_reports", "simulation_runs",
]

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()

print("=" * 70)
print("A1: CREATE TABLE statements from sqlite_master")
print("=" * 70)
for t in INSPECT_TABLES:
    cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,))
    row = cur.fetchone()
    if row:
        print(f"\n-- {t}")
        print(row[0])
    else:
        print(f"\n-- {t}: NOT FOUND")

print("\n" + "=" * 70)
print("A3a: workspaces Sample Campus row")
print("=" * 70)
cur.execute("SELECT * FROM workspaces")
for r in cur.fetchall():
    for k in r.keys():
        print(f"  {k}: {r[k]}")

print("\nA3b: workspace_members")
cur.execute("SELECT * FROM workspace_members")
for r in cur.fetchall():
    for k in r.keys():
        print(f"  {k}: {r[k]}")

print("\nA3c: Unique indexes on rooms")
cur.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='rooms'")
for r in cur.fetchall():
    print(f"  {r[0]}: {r[1]}")

con.close()
print("\nDone.")
