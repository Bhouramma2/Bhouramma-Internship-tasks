import sqlite3
import os

print("Database path:")
print(os.path.abspath("users.db"))

conn = sqlite3.connect("users.db")

tables = conn.execute("""
SELECT name FROM sqlite_master
WHERE type = 'table'
""").fetchall()

print("\nTables in database:")
for table in tables:
    print(table[0])

conn.close()

import sqlite3

conn = sqlite3.connect("users.db")

print("Tech Workspace seats:")

seats = conn.execute("""
SELECT id, workspace_id, seat_number, status
FROM seats
WHERE workspace_id = 8
ORDER BY seat_number, id
""").fetchall()

for seat in seats:
    print(seat)

conn.close()

