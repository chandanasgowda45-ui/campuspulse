"""
Fix stale FK on alert_responses: rebuild it so it references alerts (not _old_alerts).
Then run the full fresh-copy migration test for Part A5.
"""
import sqlite3, sys, shutil
from pathlib import Path

DB = sys.argv[1] if len(sys.argv) > 1 else "campuspulse.migration-test.db"

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys = OFF")

# Check if _old_alerts ghost lingers in sqlite_master for alert_responses
cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='alert_responses'")
row = cur.fetchone()
if row:
    print("Current alert_responses DDL:")
    print(row[0])

# Get current seq
cur.execute("SELECT seq FROM sqlite_sequence WHERE name='alert_responses'")
seq_row = cur.fetchone()
seq = seq_row[0] if seq_row else None

# Count rows
cur.execute("SELECT COUNT(*) FROM alert_responses")
before = cur.fetchone()[0]

# Rebuild
cur.execute("ALTER TABLE alert_responses RENAME TO _old_alert_responses")
cur.execute("""
    CREATE TABLE alert_responses (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        alert_id     INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
        response     TEXT    NOT NULL,
        responded_at TIMESTAMP
    )
""")
cur.execute("""
    INSERT INTO alert_responses (id, alert_id, response, responded_at)
    SELECT id, alert_id, response, responded_at FROM _old_alert_responses
""")
cur.execute("SELECT COUNT(*) FROM alert_responses")
after = cur.fetchone()[0]
cur.execute("DROP TABLE _old_alert_responses")

# Restore seq
if seq is not None:
    cur.execute("SELECT 1 FROM sqlite_sequence WHERE name='alert_responses'")
    if cur.fetchone():
        cur.execute("UPDATE sqlite_sequence SET seq=? WHERE name='alert_responses'", (seq,))
    else:
        cur.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('alert_responses', ?)", (seq,))

con.commit()
print(f"\nRebuilt alert_responses: {before} → {after} rows")

cur.execute("PRAGMA foreign_keys = ON")
cur.execute("PRAGMA foreign_key_check")
fkv = cur.fetchall()
if fkv:
    print(f"FK VIOLATIONS: {len(fkv)}")
    for v in fkv:
        print(" ", dict(v))
else:
    print("PRAGMA foreign_key_check: OK (0 violations)")

cur.execute("PRAGMA integrity_check")
print("PRAGMA integrity_check:", cur.fetchone()[0])

print("\nNew alert_responses DDL:")
cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='alert_responses'")
print(cur.fetchone()[0])

con.close()
