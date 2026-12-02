import sqlite3

conn = sqlite3.connect("users.db")

print("SEAT STATUS:")

seats = conn.execute("""
    SELECT id, seat_number, status
    FROM seats
    WHERE workspace_id = 8
    ORDER BY seat_number
""").fetchall()

for seat in seats:
    print(seat)

print("\nBOOKING DETAILS:")

bookings = conn.execute("""
    SELECT id, user_id, seat_id, booking_date, status
    FROM bookings
""").fetchall()

for booking in bookings:
    print(booking)

conn.close()