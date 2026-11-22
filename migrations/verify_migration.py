import sqlite3, sys
db = sys.argv[1] if len(sys.argv) > 1 else "campuspulse.migration-test.db"
con = sqlite3.connect(db)
cur = con.cursor()

# Verify DEFAULT ws_id filled rows (not via UPDATE but via ALTER TABLE DEFAULT)
for t in ["alerts", "events", "energy_readings", "occupancy_readings"]:
    cur.execute(f"SELECT COUNT(*), MIN(workspace_id), MAX(workspace_id) FROM {t}")
    r = cur.fetchone()
    print(f"{t}: count={r[0]}, min_ws={r[1]}, max_ws={r[2]}")

# Show audit_log NULL breakdown
cur.execute("SELECT action, COUNT(*) FROM audit_log WHERE workspace_id IS NULL GROUP BY action ORDER BY action")
print("audit_log NULL rows by action:")
for row in cur.fetchall():
    print(f"  {row[0]}: {row[1]}")

# Show rooms still have correct ids
cur.execute("SELECT id, room_code, workspace_id FROM rooms ORDER BY id")
print("rooms:")
for row in cur.fetchall():
    print(f"  id={row[0]} code={row[1]} ws={row[2]}")

con.close()
