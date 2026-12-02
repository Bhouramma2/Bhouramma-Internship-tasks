import sqlite3

conn = sqlite3.connect("users.db")

bookings = conn.execute("""
SELECT * FROM bookings
""").fetchall()

print("Existing bookings:")

for booking in bookings:
    print(booking)

conn.close()
