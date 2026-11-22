import sqlite3
con = sqlite3.connect("campuspulse.db")
cur = con.cursor()
cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('workspaces','workspace_members')")
print("workspaces tables in live DB:", [r[0] for r in cur.fetchall()])
cur.execute("PRAGMA integrity_check")
print("integrity:", cur.fetchone()[0])
con.close()
