import sqlite3
import app

email = input("Enter your registered email: ").strip()

conn = sqlite3.connect(app.DATABASE)

cursor = conn.execute(
    "UPDATE users SET role = 'admin' WHERE email = ?",
    (email,)
)

conn.commit()

if cursor.rowcount == 1:
    print("Your account is now an ADMIN!")
else:
    print("Email not found. Please check your email.")

conn.close()