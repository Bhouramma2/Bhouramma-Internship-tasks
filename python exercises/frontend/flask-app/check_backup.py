import sqlite3

conn = sqlite3.connect("users_backup_before_fix.db")

tables = conn.execute("""
SELECT name FROM sqlite_master
WHERE type = 'table'
""").fetchall()

print("Tables in backup:")

for table in tables:
    print(table[0])

print("\nWorkspaces:")

try:
    workspaces = conn.execute(
        "SELECT * FROM workspaces"
    ).fetchall()

    for workspace in workspaces:
        print(workspace)

except sqlite3.Error as e:
    print(e)

print("\nTech Workspace seats:")

try:
    seats = conn.execute("""
        SELECT id, workspace_id, seat_number, status
        FROM seats
        WHERE workspace_id = 8
    """).fetchall()

    for seat in seats:
        print(seat)

except sqlite3.Error as e:
    print(e)

conn.close()