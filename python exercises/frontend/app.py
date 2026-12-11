from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import sqlite3
import os
import re
import logging
import phonenumbers
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash

from flask import send_file
from io import BytesIO
from reportlab.lib.utils import ImageReader

import qrcode
import base64

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib import colors
from xml.sax.saxutils import escape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import (
    SimpleDocTemplate,
    Table,
    TableStyle,
    Paragraph,
    Spacer
)

app = Flask(__name__)
app.secret_key = "workspace_booking_secret_key"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "users.db")

logging.basicConfig(
    filename=os.path.join(BASE_DIR, "app.log"),
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


# ---------------- DATABASE CONNECTION ----------------

def connect_db():
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn



# ---------------- GENERATE BOOKING QR CODE ----------------

def generate_booking_qr(reference_id):

    qr = qrcode.make(f"#{reference_id}")

    buffer = BytesIO()
    qr.save(buffer, format="PNG")

    qr_code = base64.b64encode(
        buffer.getvalue()
    ).decode("utf-8")

    return qr_code



# ---------------- CREATE TABLES ----------------

def create_table():
    conn = connect_db()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'user'
        )
    """)
# Add rejection_reason column if it does not exist

    columns = [
        row["name"]
        for row in conn.execute("PRAGMA table_info(users)").fetchall()
    ]

    if "rejection_reason" not in columns:
        conn.execute("""
            ALTER TABLE users
            ADD COLUMN rejection_reason TEXT
        """)

    conn.commit()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS workspaces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_name TEXT NOT NULL,
            location TEXT NOT NULL,
            is_active INTEGER DEFAULT 1
        )
    """)


# Create workspace-specific time slots table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS workspace_time_slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            FOREIGN KEY (workspace_id)
                REFERENCES workspaces(id)
                ON DELETE CASCADE
        )
    """)


    # Create workspace-specific time slots table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS workspace_time_slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            FOREIGN KEY (workspace_id)
                REFERENCES workspaces(id)
                ON DELETE CASCADE
        )
    """)

    # CREATE WORKSPACE BOOKING DATES TABLE
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS workspace_booking_dates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            booking_date TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            FOREIGN KEY (workspace_id)
                REFERENCES workspaces(id)
                ON DELETE CASCADE,
            UNIQUE (workspace_id, booking_date)
        )
    """)

    # EXISTING SEATS TABLE
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS seats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            seat_number TEXT NOT NULL,
            status TEXT DEFAULT 'Available',
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id)
        )
    """)


    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS seats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            seat_number TEXT NOT NULL,
            status TEXT DEFAULT 'Available',
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id)
        )
    """)


    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            seat_id INTEGER NOT NULL,
            booking_date TEXT NOT NULL,
            time_slot TEXT NOT NULL DEFAULT 'Full Day',
            status TEXT DEFAULT 'Booked',
            name TEXT,
            email TEXT,
            phone_number TEXT,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (seat_id) REFERENCES seats(id)
        )
    """)

    # Add Admin/User tracking columns to bookings table
    cursor.execute("PRAGMA table_info(bookings)")
    columns = [row[1] for row in cursor.fetchall()]

    if "check_in_by" not in columns:
        cursor.execute("ALTER TABLE bookings ADD COLUMN check_in_by TEXT")

    if "check_out_by" not in columns:
        cursor.execute("ALTER TABLE bookings ADD COLUMN check_out_by TEXT")


    # Allow the same seat to be booked on different dates and time slots
    cursor.execute("""
        DROP INDEX IF EXISTS one_active_booking_per_seat
    """)

    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS unique_active_seat_date_time
        ON bookings(seat_id, booking_date, time_slot)
        WHERE status = 'Booked'
    """)


        # Store booking and cancellation activity history
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS booking_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER,
            user_name TEXT NOT NULL,
            email TEXT,
            workspace_name TEXT NOT NULL,
            seat_number TEXT NOT NULL,
            action TEXT NOT NULL,
            activity_date TEXT NOT NULL
        )
    """)

    # Add missing columns to an existing bookings table
    booking_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(bookings)").fetchall()
    }

    if "name" not in booking_columns:
        cursor.execute("ALTER TABLE bookings ADD COLUMN name TEXT")

    if "email" not in booking_columns:
        cursor.execute("ALTER TABLE bookings ADD COLUMN email TEXT")

    if "phone_number" not in booking_columns:
        cursor.execute("ALTER TABLE bookings ADD COLUMN phone_number TEXT")

    if "check_in_time" not in booking_columns:
        cursor.execute("""
        ALTER TABLE bookings
        ADD COLUMN check_in_time TEXT
    """)

    if "check_out_time" not in booking_columns:
        cursor.execute("""
        ALTER TABLE bookings
        ADD COLUMN check_out_time TEXT
    """)

    # Prevent duplicate seat numbers in one workspace
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS unique_workspace_seat
        ON seats(workspace_id, seat_number)
    """)

    # Check existing bookings table columns
    columns = [
    row["name"]
    for row in cursor.execute(
        "PRAGMA table_info(bookings)"
    ).fetchall()
]

# Add time_slot to existing database
    if "time_slot" not in columns:
        cursor.execute("""
        ALTER TABLE bookings
        ADD COLUMN time_slot TEXT NOT NULL DEFAULT 'Full Day'
    """)

# Remove old unique index
    cursor.execute("DROP INDEX IF EXISTS one_active_booking_per_seat")

# Allow one active booking per seat, date and time slot
    cursor.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_seat_date_slot
    ON bookings (seat_id, booking_date, time_slot)
    WHERE status = 'Booked'
""")

    
    # Add approval_status to existing users table
    user_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(users)"
        ).fetchall()
    }

    if "approval_status" not in user_columns:
        cursor.execute("""
            ALTER TABLE users
            ADD COLUMN approval_status TEXT DEFAULT 'Not Required'
        """)

    # Add owner_id to existing workspaces table
    workspace_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(workspaces)"
        ).fetchall()
    }

    if "owner_id" not in workspace_columns:
        cursor.execute("""
            ALTER TABLE workspaces
            ADD COLUMN owner_id INTEGER
        """)

    
    # CREATE WORKSPACE LOCATIONS TABLE
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS workspace_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            location TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            FOREIGN KEY (workspace_id)
                REFERENCES workspaces(id)
                ON DELETE CASCADE
        )
    """)

    # ADD SELECTED LOCATION COLUMN IF NOT EXISTS
    cursor.execute("PRAGMA table_info(bookings)")
    booking_columns = [row["name"] for row in cursor.fetchall()]

    if "selected_location" not in booking_columns:
        cursor.execute("""
            ALTER TABLE bookings
            ADD COLUMN selected_location TEXT
        """)

    conn.commit()
    conn.close()
    logging.info("Database tables checked successfully.")


# ---------------- HOME PAGE --------------------------------

@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("workspaces"))
    return redirect(url_for("login"))

# ---------------- REGISTER ---------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        terms = request.form.get("terms")

        if not name or not email or not phone or not password or not confirm_password:
            flash("Please fill all fields.")
            return redirect(url_for("register"))

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Please enter a valid email address.")
            return redirect(url_for("register"))

        if not re.fullmatch(r"\d{10}", phone):
            flash("Please enter a valid 10-digit phone number.")
            return redirect(url_for("register"))

        if len(password) < 6:
            flash("Password must contain at least 6 characters.")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match.")
            return redirect(url_for("register"))

        if not terms:
            flash("Please accept the Terms and Conditions.")
            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)
        conn = connect_db()

        try:
            # Add phone column if it does not already exist
            columns = [row["name"] for row in conn.execute(
                "PRAGMA table_info(users)"
            ).fetchall()]

            if "phone" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN phone TEXT")

            conn.execute("""
                INSERT INTO users (name, email, password, phone)
                VALUES (?, ?, ?, ?)
            """, (name, email, hashed_password, phone))

            conn.commit()
            flash("Registration successful. Please login.")

        except sqlite3.IntegrityError:
            conn.rollback()
            flash("Email already registered.")

        finally:
            conn.close()

        return redirect(url_for("login"))

    return render_template("register.html")




# ---------------- OPERATOR REGISTRATION ----------------

@app.route("/operator-register", methods=["GET", "POST"])
def operator_register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        terms = request.form.get("terms")

        if not name or not email or not phone or not password or not confirm_password:
            flash("Please fill all fields.")
            return redirect(url_for("operator_register"))

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Please enter a valid email address.")
            return redirect(url_for("operator_register"))

        if not re.fullmatch(r"\d{10}", phone):
            flash("Please enter a valid 10-digit phone number.")
            return redirect(url_for("operator_register"))

        if len(password) < 6:
            flash("Password must contain at least 6 characters.")
            return redirect(url_for("operator_register"))

        if password != confirm_password:
            flash("Passwords do not match.")
            return redirect(url_for("operator_register"))

        if not terms:
            flash("Please accept the Terms and Conditions.")
            return redirect(url_for("operator_register"))

        hashed_password = generate_password_hash(password)

        conn = connect_db()

        try:
            columns = [
                row["name"]
                for row in conn.execute(
                    "PRAGMA table_info(users)"
                ).fetchall()
            ]

            if "phone" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN phone TEXT")

            conn.execute("""
                INSERT INTO users
                (name, email, password, phone, role, approval_status)
                VALUES (?, ?, ?, ?, 'operator', 'Pending')
            """, (name, email, hashed_password, phone))

            conn.commit()

            flash("Operator registration submitted. Please wait for Admin approval.")

        except sqlite3.IntegrityError:
            conn.rollback()
            flash("Email already registered.")

        finally:
            conn.close()

        return redirect(url_for("operator_register"))

    return render_template("operator_register.html")



# ---------------- LOGIN -----------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        conn = connect_db()
        try:
            user = conn.execute("""
                SELECT *
                FROM users
                WHERE email = ?
            """, (email,)).fetchone()
        finally:
            conn.close()

        if user and check_password_hash(user["password"], password):

            # Block operators who are not yet approved
            if user["role"] == "operator":

                if user["approval_status"] == "Pending":
                    flash("Your registration is pending Admin approval.")

                elif user["approval_status"] == "Rejected":
                    reason = user["rejection_reason"]

                    if reason:
                        flash(
                            f"Your operator registration has been rejected. Reason: {reason}",
                            "error"
                        )
                    else:
                        flash(
                            "Your operator registration has been rejected. Please contact Admin.",
                            "error"
                        )

                else:
                    flash("Please contact Admin regarding your account.")

                return redirect(url_for("login"))

            # Allow only approved Owners
            if user["role"] == "owner":
                if user["approval_status"] != "Approved":
                    flash("Your Owner account is not approved.")
                    return redirect(url_for("login"))

            # Create login session
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_role"] = user["role"]

            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))

            elif user["role"] == "owner":
                return redirect(url_for("owner_dashboard"))

            return redirect(url_for("workspaces"))

        flash("Invalid email or password.")

    return render_template("login.html")

# ---------------- LOGOUT ------------------------------------------

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------- DASHBOARD -----------------------------------------

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("workspaces"))



# ---------------- ADMIN WORKSPACE PAGE -------------------------------

@app.route("/admin/workspaces")
def admin_workspaces():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspaces = conn.execute("""
            SELECT
                w.*,
                COUNT(s.id) AS total_seats
            FROM workspaces w
            LEFT JOIN seats s ON w.id = s.workspace_id
            GROUP BY w.id
            ORDER BY w.id DESC
        """).fetchall()

        total_workspaces = len(workspaces)

        active_workspaces = sum(
            1 for w in workspaces if w["is_active"] == 1
        )

        inactive_workspaces = total_workspaces - active_workspaces

    finally:
        conn.close()

    return render_template(
        "admin_workspaces.html",
        workspaces=workspaces,
        total_workspaces=total_workspaces,
        active_workspaces=active_workspaces,
        inactive_workspaces=inactive_workspaces
    )

# ---------------- ADD WORKSPACE ----------------

@app.route("/admin/add_workspace", methods=["POST"])
def add_workspace():
    if "user_id" not in session:
        return redirect(url_for("login"))

    workspace_name = request.form.get("workspace_name", "").strip()
    location = request.form.get("location", "").strip()

    if not workspace_name or not location:
        flash("Please fill all fields.")
        return redirect(url_for("admin_workspaces"))

    conn = connect_db()
    try:
        conn.execute("""
            INSERT INTO workspaces (workspace_name, location)
            VALUES (?, ?)
        """, (workspace_name, location))

        conn.commit()
        flash("Workspace added successfully!")

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to add workspace.")
        flash("Unable to add workspace.")

    finally:
        conn.close()

    return redirect(url_for("admin_workspaces"))



# ---------------- ACTIVATE / DEACTIVATE WORKSPACE ----------------

@app.route("/admin/toggle_workspace/<int:workspace_id>", methods=["POST"])
def toggle_workspace(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT is_active
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        if workspace is None:
            flash("Workspace not found.")
        else:
            new_status = 0 if workspace["is_active"] == 1 else 1

            conn.execute("""
                UPDATE workspaces
                SET is_active = ?
                WHERE id = ?
            """, (new_status, workspace_id))

            conn.commit()

            if new_status == 1:
                flash("Workspace activated successfully!")
            else:
                flash("Workspace deactivated successfully!")

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to update workspace status.")
        flash("Unable to update workspace status.")

    finally:
        conn.close()

    return redirect(url_for("admin_workspaces"))




# ---------------- EDIT WORKSPACE ----------------

@app.route("/admin/edit_workspace/<int:workspace_id>", methods=["GET", "POST"])
def edit_workspace(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT *
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        if workspace is None:
            flash("Workspace not found.")
            return redirect(url_for("admin_workspaces"))

        if request.method == "POST":
            workspace_name = request.form.get("workspace_name", "").strip()
            location = request.form.get("location", "").strip()

            if not workspace_name or not location:
                flash("Please fill all fields.")
                return redirect(url_for(
                    "edit_workspace",
                    workspace_id=workspace_id
                ))

            conn.execute("""
                UPDATE workspaces
                SET workspace_name = ?, location = ?
                WHERE id = ?
            """, (workspace_name, location, workspace_id))

            conn.commit()
            flash("Workspace updated successfully!")

            return redirect(url_for("admin_workspaces"))

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to edit workspace.")
        flash("Unable to update workspace.")

    finally:
        conn.close()

    return render_template("admin_edit_workspace.html", workspace=workspace)




# ---------------- DELETE WORKSPACE ----------------

@app.route("/admin/delete_workspace/<int:workspace_id>", methods=["POST"])
def delete_workspace(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        if workspace is None:
            flash("Workspace not found.")
            return redirect(url_for("admin_workspaces"))

        # Check whether this workspace has any booking history
        booking_count = conn.execute("""
            SELECT COUNT(DISTINCT b.id)
            FROM seats s
            JOIN bookings b ON s.id = b.seat_id
            WHERE s.workspace_id = ?
        """, (workspace_id,)).fetchone()[0]

        if booking_count > 0:
            flash(
                "This workspace cannot be deleted because it has booking history. "
                "You can deactivate it instead."
            )
            return redirect(url_for("admin_workspaces"))

        # Delete seats first, then delete the workspace
        conn.execute("""
            DELETE FROM seats
            WHERE workspace_id = ?
        """, (workspace_id,))

        conn.execute("""
            DELETE FROM workspaces
            WHERE id = ?
        """, (workspace_id,))

        conn.commit()

        flash("Workspace deleted successfully!")

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to delete workspace.")
        flash("Unable to delete workspace.")

    finally:
        conn.close()

    return redirect(url_for("admin_workspaces"))



# ---------------- WORKSPACES ----------------

@app.route("/workspaces")
def workspaces():

    if "user_id" not in session:
        return redirect(url_for("login"))

    search = request.args.get("search", "").strip()
    today = datetime.now().date()
    today_string = today.strftime("%Y-%m-%d")

    selected_dates_string = request.args.get("selected_dates", "")
    selected_dates = []

    try:
        if selected_dates_string:
            for value in selected_dates_string.split(","):
                value = value.strip()

                if not value:
                    continue

                parsed = datetime.strptime(value, "%Y-%m-%d").date()

                if parsed >= today and value not in selected_dates:
                    selected_dates.append(value)

        if not selected_dates:
            selected_dates = [today_string]

    except ValueError:
        selected_dates = [today_string]

    selected_dates.sort()

    booking_date = selected_dates[0]
    selected_dates_csv = ",".join(selected_dates)

    time_slot = request.args.get("time_slot", "09:00-12:00")

    slot_mapping = {
        "09:00-12:00": "09:00 AM - 12:00 PM",
        "12:00-15:00": "12:00 PM - 03:00 PM",
        "15:00-18:00": "03:00 PM - 06:00 PM",
        "18:00-21:00": "06:00 PM - 09:00 PM"
    }

    database_time_slot = slot_mapping.get(
        time_slot, "09:00 AM - 12:00 PM"
    )

    placeholders = ",".join("?" for _ in selected_dates)

    conn = connect_db()

    try:
        # GET ALL OWNER-APPROVED ACTIVE BOOKING DATES
        active_dates = conn.execute("""
            SELECT DISTINCT booking_date
            FROM workspace_booking_dates
            WHERE is_active = 1
              AND booking_date >= ?
            ORDER BY booking_date
        """, (today_string,)).fetchall()

        allowed_dates = [
            row["booking_date"] for row in active_dates
        ]

        # DISPLAY ACTIVE WORKSPACES AND THEIR ADDITIONAL LOCATIONS
        workspace_list = conn.execute(f"""
            SELECT
                w.*,

                GROUP_CONCAT(
                    DISTINCT wl.location
                ) AS additional_locations,

                COUNT(DISTINCT s.id) AS total_seats,

                COUNT(DISTINCT CASE
                    WHEN b.id IS NOT NULL THEN s.id
                END) AS booked_seats,

                COUNT(DISTINCT s.id) -
                COUNT(DISTINCT CASE
                    WHEN b.id IS NOT NULL THEN s.id
                END) AS available_seats

            FROM workspaces w

            LEFT JOIN workspace_locations wl
                ON w.id = wl.workspace_id
                AND wl.is_active = 1

            LEFT JOIN seats s
                ON w.id = s.workspace_id
                AND s.status != 'Inactive'

            LEFT JOIN bookings b
                ON s.id = b.seat_id
                AND b.booking_date IN ({placeholders})
                AND b.time_slot = ?
                AND b.status = 'Booked'

            WHERE w.is_active = 1
              AND (
                    w.workspace_name LIKE ?
                    OR w.location LIKE ?
                    OR EXISTS (
                        SELECT 1
                        FROM workspace_locations search_locations
                        WHERE search_locations.workspace_id = w.id
                          AND search_locations.is_active = 1
                          AND search_locations.location LIKE ?
                    )
              )

            GROUP BY w.id
            ORDER BY w.id

        """, (
            *selected_dates,
            database_time_slot,
            f"%{search}%",
            f"%{search}%",
            f"%{search}%"
        )).fetchall()

    finally:
        conn.close()

    return render_template(
        "workspaces.html",
        workspaces=workspace_list,
        search=search,
        booking_date=booking_date,
        selected_dates_csv=selected_dates_csv,
        selected_dates=selected_dates,
        time_slot=time_slot,
        database_time_slot=database_time_slot,
        allowed_dates=allowed_dates,
        multiple_dates=request.args.get("multiple_dates", "")
    )

# ---------------- WORKSPACE DETAILS ----------------

@app.route("/workspace/<int:workspace_id>")
def workspace_details(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT *
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

    finally:
        conn.close()

    if workspace is None:
        flash("Workspace not found.")
        return redirect(url_for("workspaces"))

    # GET THE LOCATION SELECTED BY THE USER
    selected_location = request.args.get(
        "selected_location",
        workspace["location"]
    )

    return render_template(
        "workspace_details.html",
        workspace=workspace,
        selected_location=selected_location
    )

# ---------------- DISPLAY SEATS ----------------

@app.route("/workspace/<int:workspace_id>/seats")
def display_seats(workspace_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    today = datetime.now().date()
    today_string = today.strftime("%Y-%m-%d")

    selected_dates = []
    raw_dates = request.args.get("selected_dates", "")

    for value in raw_dates.split(","):
        try:
            parsed = datetime.strptime(
                value.strip(), "%Y-%m-%d"
            ).date()

            if parsed >= today and value.strip() not in selected_dates:
                selected_dates.append(value.strip())

        except ValueError:
            continue

    if not selected_dates:
        selected_dates = [today_string]

    selected_dates.sort()

    selected_date = selected_dates[0]
    selected_dates_csv = ",".join(selected_dates)

    placeholders = ",".join("?" for _ in selected_dates)

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT *
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        if workspace is None:
            flash("Workspace not found.")
            return redirect(url_for("workspaces"))

        # GET AND VALIDATE SELECTED LOCATION
        main_location = (workspace["location"] or "").strip()

        selected_location = request.args.get(
            "selected_location",
            main_location
        ).strip()

        additional_locations = conn.execute("""
            SELECT location
            FROM workspace_locations
            WHERE workspace_id = ? AND is_active = 1
        """, (workspace_id,)).fetchall()

        valid_locations = [main_location]

        valid_locations.extend(
            (row["location"] or "").strip()
            for row in additional_locations
        )

        if selected_location not in valid_locations:
            selected_location = main_location

        # Fetch active time slots for this workspace only
        slot_rows = conn.execute("""
            SELECT id, start_time, end_time
            FROM workspace_time_slots
            WHERE workspace_id = ?
              AND is_active = 1
            ORDER BY start_time
        """, (workspace_id,)).fetchall()

        # Convert 24-hour database values into AM/PM display labels
        allowed_slots = []

        for slot in slot_rows:
            start_time = datetime.strptime(
                slot["start_time"], "%H:%M"
            ).strftime("%I:%M %p")

            end_time = datetime.strptime(
                slot["end_time"], "%H:%M"
            ).strftime("%I:%M %p")

            allowed_slots.append(
                f"{start_time} - {end_time}"
            )

        selected_time = request.args.get("time_slot", "")

        if selected_time not in allowed_slots:
            selected_time = (
                allowed_slots[0] if allowed_slots else ""
            )

        seats = conn.execute("""
            SELECT id, seat_number, status, workspace_id
            FROM seats
            WHERE workspace_id = ?
              AND status != 'Inactive'
            ORDER BY seat_number
        """, (workspace_id,)).fetchall()

        booked_seat_ids = []

        if selected_time:
            booked_rows = conn.execute(f"""
                SELECT DISTINCT seat_id
                FROM bookings
                WHERE booking_date IN ({placeholders})
                  AND time_slot = ?
                  AND status = 'Booked'
            """, (*selected_dates, selected_time)).fetchall()

            booked_seat_ids = [
                row["seat_id"] for row in booked_rows
            ]

        total_seats = len(seats)

        booked_seats = sum(
            1 for seat in seats
            if seat["id"] in booked_seat_ids
        )

        available_seats = total_seats - booked_seats

        if not allowed_slots:
            flash("No active time slots are available for this workspace.")

        return render_template(
            "seats.html",
            workspace=workspace,
            selected_location=selected_location,
            seats=seats,
            total_seats=total_seats,
            available_seats=available_seats,
            booked_seats=booked_seats,
            booked_seat_ids=booked_seat_ids,
            selected_date=selected_date,
            selected_dates=selected_dates,
            selected_dates_csv=selected_dates_csv,
            selected_time=selected_time,
            today=today_string,
            time_slots=allowed_slots
        )

    except (sqlite3.Error, ValueError):
        logging.exception("Unable to display seats.")
        flash("Unable to load seats.")
        return redirect(url_for("workspaces"))

    finally:
        conn.close()



# ---------------- BOOKING DETAILS PAGE ----------------

@app.route("/booking-details/<int:seat_id>")
def booking_details(seat_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    today = datetime.now().date()
    today_string = today.strftime("%Y-%m-%d")

    selected_dates = []
    selected_location = request.args.get(
        "selected_location", ""
    ).strip()

    raw_dates = request.args.get("selected_dates", "")

    for value in raw_dates.split(","):
        try:
            parsed = datetime.strptime(
                value.strip(), "%Y-%m-%d"
            ).date()

            if parsed >= today and value.strip() not in selected_dates:
                selected_dates.append(value.strip())

        except ValueError:
            continue

    if not selected_dates:
        selected_dates = [today_string]

    selected_dates.sort()

    selected_date = selected_dates[0]
    selected_dates_csv = ",".join(selected_dates)

    conn = connect_db()

    try:
        seat = conn.execute("""
            SELECT seats.*, workspaces.workspace_name,
                   workspaces.location
            FROM seats
            JOIN workspaces
                ON seats.workspace_id = workspaces.id
            WHERE seats.id = ?
              AND seats.status != 'Inactive'
              AND workspaces.is_active = 1
        """, (seat_id,)).fetchone()

        if seat is None:
            flash("Seat not found or inactive.")
            return redirect(url_for("workspaces"))

        # GET AND VALIDATE SELECTED LOCATION
        main_location = (seat["location"] or "").strip()

        if not selected_location:
            selected_location = main_location

        valid_locations = conn.execute("""
            SELECT location
            FROM workspace_locations
            WHERE workspace_id = ? AND is_active = 1
        """, (seat["workspace_id"],)).fetchall()

        allowed_locations = [main_location]

        allowed_locations.extend(
            (row["location"] or "").strip()
            for row in valid_locations
        )

        if selected_location not in allowed_locations:
            selected_location = main_location

        # GET LOGGED-IN USER DETAILS
        user = conn.execute("""
            SELECT name, email
            FROM users
            WHERE id = ?
        """, (session["user_id"],)).fetchone()

        if user is None:
            flash("User details not found. Please log in again.")
            return redirect(url_for("login"))

        # Fetch active slots for this workspace
        slot_rows = conn.execute("""
            SELECT start_time, end_time
            FROM workspace_time_slots
            WHERE workspace_id = ?
              AND is_active = 1
            ORDER BY start_time
        """, (seat["workspace_id"],)).fetchall()

        time_slots = []

        for slot in slot_rows:
            start_time = datetime.strptime(
                slot["start_time"], "%H:%M"
            ).strftime("%I:%M %p")

            end_time = datetime.strptime(
                slot["end_time"], "%H:%M"
            ).strftime("%I:%M %p")

            time_slots.append(
                f"{start_time} - {end_time}"
            )

        selected_time = request.args.get(
            "time_slot", ""
        ).strip()

        if selected_time not in time_slots:
            selected_time = time_slots[0] if time_slots else ""

        if not time_slots:
            flash("No active time slots are available for this workspace.")

        return render_template(
            "booking_details.html",
            seat=seat,
            selected_location=selected_location,
            user=user,
            today=today_string,
            selected_date=selected_date,
            selected_dates=selected_dates,
            selected_dates_csv=selected_dates_csv,
            selected_time=selected_time,
            time_slots=time_slots
        )

    except (sqlite3.Error, ValueError):
        logging.exception("Unable to load booking details.")
        flash("Unable to load booking details.")
        return redirect(url_for("workspaces"))

    finally:
        conn.close()

# ---------------- BOOK SEAT ----------------

@app.route("/book-seat/<int:seat_id>", methods=["POST"])
def book_seat(seat_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip()
    phone_number = request.form.get("phone_number", "").strip()
    time_slot = request.form.get("time_slot", "").strip()
    selected_location = request.form.get("selected_location", "").strip()
    today = datetime.now().date()

    if not all([name, email, phone_number, time_slot]):
        flash("Please fill all fields.")
        return redirect(url_for("workspaces"))

    # VALIDATE SELECTED DATES
    booking_dates = []
    raw_dates = request.form.get("selected_dates", "")

    try:
        for value in raw_dates.split(","):
            value = value.strip()

            if not value:
                continue

            parsed_date = datetime.strptime(value, "%Y-%m-%d").date()

            if parsed_date < today:
                raise ValueError

            if value not in booking_dates:
                booking_dates.append(value)

        if not booking_dates:
            raise ValueError

        if len(booking_dates) > 366:
            flash("You can select a maximum of 366 booking dates.")
            return redirect(url_for("workspaces"))

        booking_dates.sort()

    except ValueError:
        flash("Please select valid dates. Past dates are not allowed.")
        return redirect(url_for("workspaces"))

    # VALIDATE EMAIL
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        flash("Enter a valid email address.")
        return redirect(url_for("workspaces"))

    # VALIDATE PHONE NUMBER
    try:
        phone = phonenumbers.parse(phone_number, None)

        if not phonenumbers.is_valid_number(phone):
            flash("Please enter a valid phone number.")
            return redirect(url_for("workspaces"))

        phone_number = phonenumbers.format_number(
            phone,
            phonenumbers.PhoneNumberFormat.E164
        )

    except phonenumbers.NumberParseException:
        flash("Enter phone number with country code.")
        return redirect(url_for("workspaces"))

    conn = connect_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        # GET ACTIVE SEAT AND WORKSPACE
        seat = conn.execute("""
            SELECT seats.*
            FROM seats
            JOIN workspaces
                ON seats.workspace_id = workspaces.id
            WHERE seats.id = ?
              AND seats.status != 'Inactive'
              AND workspaces.is_active = 1
        """, (seat_id,)).fetchone()

        if seat is None:
            conn.rollback()
            flash("Seat not found or inactive.")
            return redirect(url_for("workspaces"))

        workspace_id = seat["workspace_id"]

        workspace = conn.execute("""
            SELECT location
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        additional_locations = conn.execute("""
            SELECT location
            FROM workspace_locations
            WHERE workspace_id = ? AND is_active = 1
        """, (workspace_id,)).fetchall()

        main_location = (workspace["location"] or "").strip()

        valid_locations = [main_location]

        valid_locations.extend(
            (row["location"] or "").strip()
            for row in additional_locations
        )

        if not selected_location:
            selected_location = main_location

        if selected_location not in valid_locations:
            conn.rollback()
            flash("Please select a valid workspace location.")
            return redirect(url_for("workspaces"))

        if not selected_location:
            selected_location = workspace["location"]

        if selected_location not in valid_locations:
            conn.rollback()
            flash("Please select a valid workspace location.")
            return redirect(url_for("workspaces"))

        # CHECK OWNER-APPROVED BOOKING DATES
        active_dates = conn.execute("""
            SELECT booking_date
            FROM workspace_booking_dates
            WHERE workspace_id = ?
              AND is_active = 1
        """, (workspace_id,)).fetchall()

        allowed_dates = {
            row["booking_date"] for row in active_dates
        }

        for date_value in booking_dates:
            if date_value not in allowed_dates:
                conn.rollback()
                flash(
                    f"{date_value} is not available for booking. "
                    "Please select an active booking date."
                )
                return redirect(url_for("workspaces"))

        # GET OWNER-APPROVED TIME SLOTS FOR THIS WORKSPACE
        active_slots = conn.execute("""
            SELECT start_time, end_time
            FROM workspace_time_slots
            WHERE workspace_id = ?
              AND is_active = 1
            ORDER BY start_time
        """, (workspace_id,)).fetchall()

        allowed_slots = [
            (
                datetime.strptime(slot["start_time"], "%H:%M").strftime("%I:%M %p")
                + " - " +
                datetime.strptime(slot["end_time"], "%H:%M").strftime("%I:%M %p")
            )
            for slot in active_slots
        ]

        if time_slot not in allowed_slots:
            conn.rollback()
            flash("This time slot is unavailable. Please select an active time slot.")
            return redirect(url_for(
            "booking_details",
            seat_id=seat_id,
            selected_dates=",".join(booking_dates),
            time_slot=time_slot,
            selected_location=selected_location
        ))

        # CHECK EVERY DATE BEFORE CREATING BOOKINGS
        for date_value in booking_dates:

            existing_booking = conn.execute("""
                SELECT id
                FROM bookings
                WHERE seat_id = ?
                  AND booking_date = ?
                  AND time_slot = ?
                  AND status = 'Booked'
            """, (seat_id, date_value, time_slot)).fetchone()

            if existing_booking:
                conn.rollback()

                flash(
                    f"This seat is already booked for {date_value} "
                    f"at the selected time."
                )

                return redirect(url_for(
                    "booking_details",
                    seat_id=seat_id,
                    selected_dates=",".join(booking_dates),
                    time_slot=time_slot,
                    selected_location=selected_location
                ))

        created_bookings = []

        # CREATE ONE BOOKING RECORD PER SELECTED DATE
        for date_value in booking_dates:

            cursor = conn.execute("""
                INSERT INTO bookings (
                    user_id, seat_id, booking_date, time_slot,
                    status, name, email, phone_number, selected_location
                )
                VALUES (?, ?, ?, ?, 'Booked', ?, ?, ?, ?)
            """, (
                session["user_id"],
                seat_id,
                date_value,
                time_slot,
                name,
                email,
                phone_number,
                selected_location
            ))

            booking_id = cursor.lastrowid

            booking = conn.execute("""
                SELECT
                    b.id AS booking_id,
                    b.name,
                    b.email,
                    b.phone_number,
                    b.booking_date,
                    b.time_slot,
                    b.time_slot,
                    b.status,
                    s.seat_number,
                    s.workspace_id,
                    w.workspace_name,
                    b.selected_location AS location
                FROM bookings b
                JOIN seats s ON b.seat_id = s.id
                JOIN workspaces w ON s.workspace_id = w.id
                WHERE b.id = ?
            """, (booking_id,)).fetchone()

            conn.execute("""
                INSERT INTO booking_activity (
                    booking_id, user_name, email,
                    workspace_name, seat_number,
                    action, activity_date
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                booking_id,
                name,
                email,
                booking["workspace_name"],
                booking["seat_number"],
                "Booked",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))

            created_bookings.append(booking)

        # UPDATE SEAT STATUS
        conn.execute("""
            UPDATE seats
            SET status = 'Booked'
            WHERE id = ?
        """, (seat_id,))

        conn.commit()

        # GENERATE QR CODE FOR FIRST BOOKING
        first_booking = created_bookings[0]

        qr_code = generate_booking_qr(
            first_booking["booking_id"]
        )

        flash(
            f"Successfully booked {len(created_bookings)} date(s)!"
        )

        return render_template(
            "booking_success.html",
            booking=first_booking,
            qr_code=qr_code,
            show_success=True
        )

    except sqlite3.IntegrityError:
        conn.rollback()
        logging.exception("Booking conflict")
        flash("A booking conflict occurred. Please check availability.")
        return redirect(url_for("workspaces"))

    except Exception:
        conn.rollback()
        logging.exception("Booking failed")
        flash("Booking failed. Please try again.")
        return redirect(url_for("workspaces"))

    finally:
        conn.close()


# ---------------- CHECK IN ----------------

@app.route("/check-in/<int:booking_id>", methods=["POST"])
def check_in(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT * FROM bookings
            WHERE id = ? AND user_id = ? AND status = 'Booked'
        """, (booking_id, session["user_id"])).fetchone()

        if not booking:
            flash("Booking not found or unavailable.")
            return redirect(url_for("my_bookings"))

        if booking["check_in_time"]:
            flash("You have already checked in.")
            return redirect(url_for("my_bookings"))

        # Get current date and time
        now = datetime.now()

        # Check reservation date
        booking_date = datetime.strptime(
            booking["booking_date"], "%Y-%m-%d"
        ).date()

        if now.date() < booking_date:
            flash("Check-in is allowed only on the reservation date.")
            return redirect(url_for("my_bookings"))

        if now.date() > booking_date:
            flash("Your reservation date has expired.")
            return redirect(url_for("my_bookings"))

        # Get reserved time slot
        time_slot = booking["time_slot"]

        if " - " in time_slot:
            start_time, end_time = time_slot.split(" - ")
            time_format = "%I:%M %p"
        else:
            start_time, end_time = time_slot.split("-")
            time_format = "%H:%M"

        start_datetime = datetime.strptime(
            f"{booking['booking_date']} {start_time.strip()}",
            "%Y-%m-%d " + time_format
        )

        end_datetime = datetime.strptime(
            f"{booking['booking_date']} {end_time.strip()}",
            "%Y-%m-%d " + time_format
        )

        # Validate reserved time
        if now < start_datetime:
            flash("Check-in is allowed only during your reserved time slot.")
            return redirect(url_for("my_bookings"))

        if now >= end_datetime:
            flash("Your reserved time slot has expired.")
            return redirect(url_for("my_bookings"))

        # Save check-in time
        check_in_time = now.strftime("%Y-%m-%d %H:%M:%S")

        conn.execute("""
            UPDATE bookings
            SET check_in_time = ?, check_in_by = 'User'
            WHERE id = ?
        """, (check_in_time, booking_id))

        conn.commit()
        flash("Check-in completed successfully!")

    except ValueError:
        flash("Invalid booking date or time slot.")

    finally:
        conn.close()

    return redirect(url_for("my_bookings"))



# ---------------- CHECK OUT ----------------

@app.route("/check-out/<int:booking_id>", methods=["POST"])
def check_out(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT * FROM bookings
            WHERE id = ? AND user_id = ? AND status = 'Booked'
        """, (booking_id, session["user_id"])).fetchone()

        if not booking:
            flash("Booking not found or unavailable.")
            return redirect(url_for("my_bookings"))

        if not booking["check_in_time"]:
            flash("Please check in before checking out.")
            return redirect(url_for("my_bookings"))

        if booking["check_out_time"]:
            flash("You have already checked out.")
            return redirect(url_for("my_bookings"))

        # Get current date and time
        now = datetime.now()

        # Check reservation date
        booking_date = datetime.strptime(
            booking["booking_date"], "%Y-%m-%d"
        ).date()

        if now.date() < booking_date:
            flash("Check-out is allowed only on the reservation date.")
            return redirect(url_for("my_bookings"))

        if now.date() > booking_date:
            flash("Your reservation date has expired.")
            return redirect(url_for("my_bookings"))

        # Get reserved time slot
        time_slot = booking["time_slot"]

        if " - " in time_slot:
            start_time, end_time = time_slot.split(" - ")
            time_format = "%I:%M %p"
        else:
            start_time, end_time = time_slot.split("-")
            time_format = "%H:%M"

        start_datetime = datetime.strptime(
            f"{booking['booking_date']} {start_time.strip()}",
            "%Y-%m-%d " + time_format
        )

        end_datetime = datetime.strptime(
            f"{booking['booking_date']} {end_time.strip()}",
            "%Y-%m-%d " + time_format
        )

        # Validate reserved time
        if now < start_datetime:
            flash("Check-out is allowed only during your reserved time slot.")
            return redirect(url_for("my_bookings"))

        if now >= end_datetime:
            flash("Your reserved time slot has expired.")
            return redirect(url_for("my_bookings"))

        # Save check-out time
        check_out_time = now.strftime("%Y-%m-%d %H:%M:%S")

        conn.execute("""
            UPDATE bookings
            SET check_out_time = ?, check_out_by = 'User'
            WHERE id = ?
        """, (check_out_time, booking_id))
        conn.commit()
        flash("Check-out completed successfully!")

    except ValueError:
        flash("Invalid booking date or time slot.")

    finally:
        conn.close()

    return redirect(url_for("my_bookings"))


# ---------------- MY BOOKINGS ----------------

@app.route("/my-bookings")
def my_bookings():

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        bookings = conn.execute("""
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                b.check_in_time,
                b.check_out_time,
                s.seat_number,
                w.workspace_name,
                COALESCE(NULLIF(b.selected_location, ''), w.location) AS location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.user_id = ?
            ORDER BY b.id DESC
        """, (session["user_id"],)).fetchall()

    finally:
        conn.close()

    return render_template(
        "my_bookings.html",
        bookings=bookings
    )




# ---------------- VIEW BOOKING DETAILS ----------------

@app.route("/view-booking/<int:booking_id>")
def view_booking(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                s.seat_number,
                s.workspace_id,
                w.workspace_name,
                w.location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.id = ? AND b.user_id = ?
        """, (booking_id, session["user_id"])).fetchone()

    finally:
        conn.close()

    if booking is None:
        flash("Booking not found.")
        return redirect(url_for("my_bookings"))

    # Generate QR code for this booking
    qr_code = generate_booking_qr(booking_id)

    return render_template(
        "booking_success.html",
        booking=booking,
        qr_code=qr_code,
        show_success=False
    )


# ---------------- DOWNLOAD BOOKING PDF ----------------

@app.route("/download-booking-pdf/<int:booking_id>")
def download_booking_pdf(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                b.check_in_time,
                b.check_out_time,
                s.seat_number,
                w.workspace_name,
                COALESCE(NULLIF(b.selected_location, ''), w.location) AS location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.id = ? AND b.user_id = ?
        """, (booking_id, session["user_id"])).fetchone()

    finally:
        conn.close()

    if booking is None:
        flash("Booking not found.")
        return redirect(url_for("my_bookings"))

    # Generate QR code
    qr_code = generate_booking_qr(booking_id)

    qr_image_bytes = base64.b64decode(qr_code)
    qr_image = ImageReader(BytesIO(qr_image_bytes))

    # Create PDF
    pdf_file = BytesIO()
    pdf = canvas.Canvas(pdf_file, pagesize=A4)

    width, height = A4

    # Background
    pdf.setFillColor(HexColor("#f1f5fb"))
    pdf.rect(0, 0, width, height, fill=1, stroke=0)

    # Header
    pdf.setFillColor(HexColor("#142d50"))
    pdf.roundRect(40, height - 155, width - 80, 115, 12, fill=1, stroke=0)

    pdf.setFillColor(HexColor("#ffffff"))
    pdf.setFont("Helvetica-Bold", 23)
    pdf.drawCentredString(width / 2, height - 85, "BOOK MY SEAT")

    pdf.setFont("Helvetica", 11)
    pdf.drawCentredString(
        width / 2, height - 108,
        "WORKSPACE BOOKING CONFIRMATION"
    )

    # Booking Status
    status = booking["status"] or "Unknown"

    if status == "Booked":
        pdf.setFillColor(HexColor("#198754"))
    else:
        pdf.setFillColor(HexColor("#dc3545"))

    badge_width = 160
    badge_height = 25
    badge_x = (width / 2) - (badge_width / 2)

    pdf.roundRect(
        badge_x, height - 140,
        badge_width, badge_height,
        8, fill=1, stroke=0
    )

    pdf.setFillColor(HexColor("#ffffff"))
    pdf.setFont("Helvetica-Bold", 10)

    pdf.drawCentredString(
        width / 2,
        height - 132,
        status.upper()
    )

    # Booking Reference
    pdf.setFillColor(HexColor("#ffffff"))
    pdf.roundRect(
        40, height - 225,
        width - 80, 52, 10,
        fill=1, stroke=0
    )

    pdf.setFillColor(HexColor("#718096"))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(
        60, height - 190,
        "BOOKING REFERENCE ID"
    )

    pdf.setFillColor(HexColor("#2865c7"))
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(
        60, height - 212,
        f"#{booking['booking_id']}"
    )

    # QR Code Section - Immediately Below Booking Reference
    pdf.setFillColor(HexColor("#e7f0fa"))
    pdf.roundRect(
        40, 490,
        width - 80, 115, 8,
        fill=1, stroke=0
    )

    qr_size = 85

    pdf.drawImage(
        qr_image,
        60, 505,
        width=qr_size,
        height=qr_size,
        preserveAspectRatio=True,
        mask="auto"
    )

    pdf.setFillColor(HexColor("#142d50"))
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(
        160, 565,
        "Booking Verification QR Code"
    )

    pdf.setFillColor(HexColor("#26334a"))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(
        160, 543,
        "Scan this QR code to identify your booking."
    )
    pdf.drawString(
        160, 527,
        "You can show it to the admin for booking verification."
    )

    # Details Card
    pdf.setFillColor(HexColor("#ffffff"))
    pdf.roundRect(
        40, 45,
        width - 80, 430, 10,
        fill=1, stroke=0
    )

    # Function to Draw Details Rows
    def draw_row(label, value, y):

        pdf.setFillColor(HexColor("#718096"))
        pdf.setFont("Helvetica", 10)
        pdf.drawString(65, y, label)

        pdf.setFillColor(HexColor("#26334a"))
        pdf.setFont("Helvetica-Bold", 10)
        pdf.drawString(190, y, str(value or "-"))

    # Personal Details
    pdf.setFillColor(HexColor("#142d50"))
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(60, 450, "Personal Details")

    draw_row("Name", booking["name"], 420)
    draw_row("Email", booking["email"], 390)
    draw_row("Phone Number", booking["phone_number"], 360)
    draw_row("Booking Date", booking["booking_date"], 330)

    # Divider
    pdf.setStrokeColor(HexColor("#e3e9f2"))
    pdf.line(60, 310, width - 60, 310)

    # Workspace Details
    pdf.setFillColor(HexColor("#142d50"))
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(60, 280, "Workspace Details")

    draw_row("Workspace", booking["workspace_name"], 250)
    draw_row("Location", booking["location"], 220)
    draw_row("Seat Number", booking["seat_number"], 190)
    draw_row("Time Slot", booking["time_slot"], 160)
    draw_row("Status", status, 130)
    draw_row("Check-in Time", booking["check_in_time"], 100)
    draw_row("Check-out Time", booking["check_out_time"], 70)

    # Footer
    pdf.setFillColor(HexColor("#142d50"))
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawCentredString(
        width / 2, 25,
        "Thank You for Choosing Book My Seat!"
    )

    pdf.setFillColor(HexColor("#718096"))
    pdf.setFont("Helvetica", 9)
    pdf.drawCentredString(
        width / 2, 10,
        "We look forward to seeing you."
    )

    # Save PDF
    pdf.save()
    pdf_file.seek(0)

    return send_file(
        pdf_file,
        as_attachment=True,
        download_name=f"booking_{booking_id}.pdf",
        mimetype="application/pdf"
    )


# ---------------- CANCEL BOOKING --------------------------------------

@app.route("/cancel-booking/<int:booking_id>", methods=["POST"])
def cancel_booking(booking_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        conn.execute("BEGIN IMMEDIATE")

        booking = conn.execute("""
            SELECT *
            FROM bookings
            WHERE id = ?
              AND user_id = ?
              AND status = 'Booked'
        """, (booking_id, session["user_id"])).fetchone()

        if booking is None:
            conn.rollback()
            flash("Booking not found or already cancelled.")
            return redirect(url_for("my_bookings"))

        conn.execute("""
            UPDATE bookings
            SET status = 'Cancelled'
            WHERE id = ?
              AND user_id = ?
              AND status = 'Booked'
        """, (booking_id, session["user_id"]))

        
        conn.execute("""
            UPDATE seats
            SET status = 'Available'
            WHERE id = ?
        """, (booking["seat_id"],))

        # Get workspace and seat details
        activity_details = conn.execute("""
            SELECT
                s.seat_number,
                w.workspace_name
            FROM seats s
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE s.id = ?
        """, (booking["seat_id"],)).fetchone()

        # Save cancellation activity
        if activity_details:
            conn.execute("""
                INSERT INTO booking_activity (
                    booking_id, user_name, email,
                    workspace_name, seat_number,
                    action, activity_date
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                booking["id"],
                booking["name"],
                booking["email"],
                activity_details["workspace_name"],
                activity_details["seat_number"],
                "Cancelled",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            ))

        conn.commit()
        flash("Booking cancelled successfully.")


    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to cancel booking.")
        flash("Unable to cancel booking. Please try again.")

    finally:
        conn.close()

    return redirect(url_for("my_bookings"))


# ---------------- ADMIN DASHBOARD ------------------------------------

@app.route("/admin")
def admin_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        total_workspaces = conn.execute(
            "SELECT COUNT(*) FROM workspaces"
        ).fetchone()[0]

        total_seats = conn.execute(
            "SELECT COUNT(*) FROM seats"
        ).fetchone()[0]

        total_users = conn.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        active_bookings = conn.execute(
            "SELECT COUNT(*) FROM bookings WHERE status = 'Booked'"
        ).fetchone()[0]

        # Get recent booking and cancellation activities
        recent_activities = conn.execute("""
            SELECT *
            FROM booking_activity
            ORDER BY id DESC
            LIMIT 10
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "admin_dashboard.html",
        admin_name=session.get("user_name"),
        total_workspaces=total_workspaces,
        total_seats=total_seats,
        total_users=total_users,
        active_bookings=active_bookings,
        recent_activities=recent_activities
    )


# ---------------- ADMIN OPERATOR VERIFICATION ----------------

@app.route("/admin/operators")
def admin_operators():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        operators = conn.execute("""
            SELECT
                id,
                name,
                email,
                phone,
                approval_status,
                rejection_reason
            FROM users
            WHERE role IN ('operator', 'owner')
              AND approval_status IN ('Pending', 'Rejected')
            ORDER BY id DESC
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "admin_operators.html",
        operators=operators
    )


# ---------------- APPROVE OPERATOR ----------------

@app.route("/admin/approve-operator/<int:operator_id>", methods=["POST"])
def approve_operator(operator_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        cursor = conn.execute("""
            UPDATE users
            SET role = 'owner',
                approval_status = 'Approved'
            WHERE id = ?
              AND role = 'operator'
              AND approval_status IN ('Pending', 'Rejected')
        """, (operator_id,))

        conn.commit()

        if cursor.rowcount > 0:
            flash("Operator approved successfully. They are now an Owner.")
        else:
            flash("Operator not found or already approved.")

    finally:
        conn.close()

    return redirect(url_for("admin_operators"))


# ---------------- REJECT OPERATOR ----------------

@app.route("/admin/reject-operator/<int:operator_id>", methods=["POST"])
def reject_operator(operator_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    rejection_reason = request.form.get("rejection_reason", "").strip()

    if not rejection_reason:
        flash("Please enter a rejection reason.", "error")
        return redirect(url_for("admin_operators"))

    conn = connect_db()

    try:
        cursor = conn.execute("""
            UPDATE users
            SET approval_status = 'Rejected',
                rejection_reason = ?
            WHERE id = ?
              AND role = 'operator'
              AND approval_status = 'Pending'
        """, (rejection_reason, operator_id))

        conn.commit()

        if cursor.rowcount > 0:
            flash("Operator registration rejected successfully.")
        else:
            flash("Operator not found or already approved.")

    finally:
        conn.close()

    return redirect(url_for("admin_operators"))


# ---------------- ADMIN OWNER ASSIGNMENT ----------------

@app.route("/admin/owner-assignment")
def admin_owner_assignment():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        workspaces = conn.execute("""
            SELECT
                w.id,
                w.workspace_name,
                w.location,
                w.owner_id,
                u.name AS owner_name
            FROM workspaces w
            LEFT JOIN users u
                ON w.owner_id = u.id
            ORDER BY w.id DESC
        """).fetchall()

        owners = conn.execute("""
            SELECT id, name, email
            FROM users
            WHERE role = 'owner'
              AND approval_status = 'Approved'
            ORDER BY name ASC
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "admin_owner_assignment.html",
        workspaces=workspaces,
        owners=owners
    )

# ---------------- ASSIGN OWNER TO WORKSPACE ----------------

@app.route("/admin/assign-owner/<int:workspace_id>", methods=["POST"])
def assign_workspace_owner(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    owner_id = request.form.get("owner_id", "").strip()

    if not owner_id.isdigit():
        flash("Please select a valid Owner.")
        return redirect(url_for("admin_owner_assignment"))

    conn = connect_db()

    try:
        owner = conn.execute("""
            SELECT id
            FROM users
            WHERE id = ?
              AND role = 'owner'
              AND approval_status = 'Approved'
        """, (int(owner_id),)).fetchone()

        if not owner:
            flash("Selected Owner is not approved.")
            return redirect(url_for("admin_owner_assignment"))

        workspace = conn.execute("""
            SELECT id
            FROM workspaces
            WHERE id = ?
        """, (workspace_id,)).fetchone()

        if not workspace:
            flash("Workspace not found.")
            return redirect(url_for("admin_owner_assignment"))

        # CHECK WHETHER OWNER IS ALREADY ASSIGNED
        existing_assignment = conn.execute("""
            SELECT id
            FROM workspaces
            WHERE owner_id = ?
              AND id != ?
        """, (int(owner_id), workspace_id)).fetchone()

        if existing_assignment:
            flash(
                "Owner Assignment Restricted: This owner is already assigned to another workspace. Please select a different owner.",
                "error"
            )
            return redirect(url_for("admin_owner_assignment"))
        
        # ASSIGN OWNER TO WORKSPACE
        conn.execute("""
            UPDATE workspaces
            SET owner_id = ?
            WHERE id = ?
        """, (int(owner_id), workspace_id))

        conn.commit()

        flash(
            "Assignment Successful: The owner has been successfully assigned to this workspace.",
            "success"
        )

    finally:
        conn.close()

    return redirect(url_for("admin_owner_assignment"))


# ---------------- OWNER DASHBOARD ----------------

@app.route("/owner/dashboard")
def owner_dashboard():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspaces = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE owner_id = ?
            ORDER BY id DESC
        """, (session["user_id"],)).fetchall()

    finally:
        conn.close()

    return render_template(
        "owner_dashboard.html",
        workspaces=workspaces
    )


# ---------------- OWNER LOCATION MANAGEMENT ----------------

@app.route("/owner/manage-locations/<int:workspace_id>")
def owner_manage_locations(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT *
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if not workspace:
            return "403 Forbidden - Workspace not assigned", 403

        locations = conn.execute("""
            SELECT *
            FROM workspace_locations
            WHERE workspace_id = ?
            ORDER BY id DESC
        """, (workspace_id,)).fetchall()

    finally:
        conn.close()

    return render_template(
        "owner_manage_locations.html",
        workspace=workspace,
        locations=locations
    )



# ---------------- OWNER LOCATION ACTIONS ----------------

# UPDATE EXISTING WORKSPACE LOCATION
@app.route("/owner/update-main-location/<int:workspace_id>", methods=["POST"])
def owner_update_main_location(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden", 403

    location = request.form.get("location", "").strip()

    if not location:
        return "Location cannot be empty", 400

    conn = connect_db()

    try:
        result = conn.execute("""
            UPDATE workspaces
            SET location = ?
            WHERE id = ? AND owner_id = ?
        """, (location, workspace_id, session["user_id"]))

        if result.rowcount == 0:
            conn.rollback()
            return "Workspace not assigned to this owner", 403

        conn.commit()

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_locations",
        workspace_id=workspace_id
    ))


# ADD NEW LOCATION
@app.route("/owner/add-location/<int:workspace_id>", methods=["POST"])
def owner_add_location(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden", 403

    location = request.form.get("location", "").strip()

    if not location:
        return "Location cannot be empty", 400

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if not workspace:
            return "403 Forbidden", 403

        existing = conn.execute("""
            SELECT id FROM workspace_locations
            WHERE workspace_id = ?
            AND LOWER(location) = LOWER(?)
        """, (workspace_id, location)).fetchone()

        if existing:
            return "Location already exists", 400

        conn.execute("""
            INSERT INTO workspace_locations
            (workspace_id, location)
            VALUES (?, ?)
        """, (workspace_id, location))

        conn.commit()

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_locations",
        workspace_id=workspace_id
    ))


# EDIT ADDITIONAL LOCATION
@app.route("/owner/edit-location/<int:location_id>", methods=["POST"])
def owner_edit_location(location_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden", 403

    location = request.form.get("location", "").strip()

    if not location:
        return "Location cannot be empty", 400

    conn = connect_db()

    try:
        existing = conn.execute("""
            SELECT workspace_id
            FROM workspace_locations
            WHERE id = ?
            AND workspace_id IN (
                SELECT id FROM workspaces
                WHERE owner_id = ?
            )
        """, (location_id, session["user_id"])).fetchone()

        if not existing:
            return "403 Forbidden", 403

        conn.execute("""
            UPDATE workspace_locations
            SET location = ?
            WHERE id = ?
        """, (location, location_id))

        conn.commit()

        workspace_id = existing["workspace_id"]

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_locations",
        workspace_id=workspace_id
    ))


# DELETE ADDITIONAL LOCATION
@app.route("/owner/delete-location/<int:location_id>", methods=["POST"])
def owner_delete_location(location_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden", 403

    conn = connect_db()

    try:
        existing = conn.execute("""
            SELECT workspace_id
            FROM workspace_locations
            WHERE id = ?
            AND workspace_id IN (
                SELECT id FROM workspaces
                WHERE owner_id = ?
            )
        """, (location_id, session["user_id"])).fetchone()

        if not existing:
            return "403 Forbidden", 403

        workspace_id = existing["workspace_id"]

        conn.execute("""
            DELETE FROM workspace_locations
            WHERE id = ?
        """, (location_id,))

        conn.commit()

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_locations",
        workspace_id=workspace_id
    ))


# ---------------- OWNER MANAGE MY WORKSPACES ----------------

@app.route("/owner/manage-workspaces")
def owner_manage_workspaces():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspaces = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE owner_id = ?
            ORDER BY id DESC
        """, (session["user_id"],)).fetchall()

    finally:
        conn.close()

    return render_template(
        "owner_manage_workspaces.html",
        workspaces=workspaces
    )



# ---------------- OWNER MANAGE INDIVIDUAL WORKSPACE ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>")
def owner_manage_workspace(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

    finally:
        conn.close()

    if workspace is None:
        return "Workspace not found or not assigned to you", 404

    return render_template(
        "owner_manage_workspace.html",
        workspace=workspace
    )

# ---------------- ADMIN QR VERIFICATION ----------------

@app.route("/admin/qr-verification")
def admin_qr_verification():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    return render_template("qr_verification.html")


# ---------------- ADMIN BOOKING QR VERIFICATION ----------------

@app.route("/admin/verify-booking/<int:reference_id>")
def verify_booking(reference_id):

    if "user_id" not in session:
        return jsonify({"error": "Please log in."}), 401

    if session.get("user_role") != "admin":
        return jsonify({"error": "Admin access only."}), 403

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT
                b.id AS reference_id,
                b.name AS user_name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                b.check_in_time,
                b.check_out_time,
                b.check_in_by,
                b.check_out_by,
                s.seat_number,
                w.workspace_name AS workspace,
                COALESCE(NULLIF(b.selected_location, ''), w.location) AS location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.id = ?
        """, (reference_id,)).fetchone()

    finally:
        conn.close()

    if booking is None:
        return jsonify({"error": "Booking Not Found"}), 404

    return jsonify({
        "reference_id": booking["reference_id"],
        "user_name": booking["user_name"],
        "email": booking["email"],
        "phone_number": booking["phone_number"],
        "workspace": booking["workspace"],
        "location": booking["location"],
        "seat_number": booking["seat_number"],
        "booking_date": booking["booking_date"],
        "time_slot": booking["time_slot"],
        "status": booking["status"],
        "check_in_time": booking["check_in_time"],
        "check_out_time": booking["check_out_time"],
        "checked_in_by": booking["check_in_by"] or "Not recorded",
        "checked_out_by": booking["check_out_by"] or "Not recorded"
    })

# ---------------- ADMIN BOOKINGS ----------------

@app.route("/admin/bookings")
def admin_bookings():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    search_id = request.args.get("search_id", "").strip()
    booking_date = request.args.get("booking_date", "").strip()
    workspace_id = request.args.get("workspace_id", "").strip()
    status = request.args.get("status", "").strip()
    checkin = request.args.get("checkin", "").strip()

    page = request.args.get("page", 1, type=int)
    page = max(page, 1)

    per_page = 10
    offset = (page - 1) * per_page

    conn = connect_db()

    try:

        # Booking summary

        summary = conn.execute("""
            SELECT
                COUNT(*) AS total_bookings,

                SUM(CASE
                    WHEN b.status = 'Booked'
                    AND b.check_out_time IS NULL
                    THEN 1 ELSE 0
                END) AS active_bookings,

                SUM(CASE
                    WHEN b.status = 'Cancelled'
                    THEN 1 ELSE 0
                END) AS cancelled_bookings,

                SUM(CASE
                    WHEN b.check_out_time IS NOT NULL
                    THEN 1 ELSE 0
                END) AS completed_bookings,

                COUNT(DISTINCT b.email) AS total_people,

                SUM(CASE
                    WHEN b.check_in_time IS NOT NULL
                    THEN 1 ELSE 0
                END) AS total_checkins,

                SUM(CASE
                    WHEN b.check_out_time IS NOT NULL
                    THEN 1 ELSE 0
                END) AS total_checkouts

            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            WHERE (? = '' OR s.workspace_id = ?)
        """, (workspace_id, workspace_id)).fetchone()



        # Available workspaces
        workspaces = conn.execute("""
            SELECT id, workspace_name
            FROM workspaces
            ORDER BY workspace_name
        """).fetchall()

        # Dynamic filters
        conditions = ["CAST(b.id AS TEXT) LIKE ?"]
        params = [f"%{search_id}%"]

        if booking_date:
            conditions.append("b.booking_date = ?")
            params.append(booking_date)

        if workspace_id:
            conditions.append("w.id = ?")
            params.append(workspace_id)

        if status:
            conditions.append("b.status = ?")
            params.append(status)

        if checkin == "checked_in":
            conditions.append("b.check_in_time IS NOT NULL")
        elif checkin == "not_checked_in":
            conditions.append("b.check_in_time IS NULL")

        where_clause = " AND ".join(conditions)

        # Total filtered records
        total_records = conn.execute(f"""
            SELECT COUNT(*)
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE {where_clause}
        """, params).fetchone()[0]

        total_pages = max(1, (total_records + per_page - 1) // per_page)

        if page > total_pages:
            page = total_pages
            offset = (page - 1) * per_page

        # Booking history
        bookings = conn.execute(f"""
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                b.check_in_time,
                b.check_out_time,
                s.seat_number,
                w.workspace_name,
                COALESCE(NULLIF(b.selected_location, ''), w.location) AS location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE {where_clause}
            ORDER BY b.id DESC
            LIMIT ? OFFSET ?
        """, params + [per_page, offset]).fetchall()

        
        # Workspace analytics - combine duplicate workspace names
        workspace_analytics = conn.execute("""
            SELECT
                MIN(TRIM(w.workspace_name)) AS workspace_name,
                COUNT(b.id) AS booking_count
            FROM workspaces w
            LEFT JOIN seats s ON w.id = s.workspace_id
            LEFT JOIN bookings b ON s.id = b.seat_id
            GROUP BY LOWER(TRIM(w.workspace_name))
            ORDER BY booking_count DESC
        """).fetchall()

        return render_template(
            "admin_bookings.html",
            bookings=bookings,
            search_id=search_id,
            booking_date=booking_date,
            workspace_id=workspace_id,
            status=status,
            checkin=checkin,
            workspaces=workspaces,
            summary=summary,
            workspace_analytics=workspace_analytics,
            page=page,
            total_pages=total_pages,
            total_records=total_records
        )

    finally:
        conn.close()


# ---------------- ADMIN BOOKINGS PDF EXPORT ----------------

@app.route("/admin/export-bookings-pdf")
def admin_export_bookings_pdf():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        # Get complete booking history
        bookings = conn.execute("""
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                b.check_in_time,
                b.check_out_time,
                s.seat_number,
                w.workspace_name,
                COALESCE(NULLIF(b.selected_location, ''), w.location) AS location
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            ORDER BY b.id DESC
        """).fetchall()

        # Booking summary
        summary = conn.execute("""
            SELECT
                COUNT(*) AS total_bookings,
                COUNT(DISTINCT email) AS total_people,

                SUM(CASE WHEN status = 'Booked'
                    THEN 1 ELSE 0 END) AS active_bookings,

                SUM(CASE WHEN status = 'Cancelled'
                    THEN 1 ELSE 0 END) AS cancelled_bookings,

                SUM(CASE WHEN check_in_time IS NOT NULL
                    THEN 1 ELSE 0 END) AS total_checkins,

                SUM(CASE WHEN check_out_time IS NOT NULL
                    THEN 1 ELSE 0 END) AS total_checkouts

            FROM bookings
        """).fetchone()

    finally:
        conn.close()

    # Create PDF
    buffer = BytesIO()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        rightMargin=24,
        leftMargin=24,
        topMargin=30,
        bottomMargin=30
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "PDFTitle",
        parent=styles["Title"],
        textColor=HexColor("#102d59"),
        alignment=TA_CENTER,
        fontSize=18,
        spaceAfter=12
    )

    story = []

    story.append(Paragraph("BOOK MY SEAT", title_style))
    story.append(Paragraph(
        "Complete Booking History Report",
        styles["Heading2"]
    ))

    story.append(Spacer(1, 12))

    # Summary details
    summary_data = [
        ["Total Bookings", "Unique People", "Active",
         "Cancelled", "Check-Ins", "Check-Outs"],

        [
            str(summary["total_bookings"] or 0),
            str(summary["total_people"] or 0),
            str(summary["active_bookings"] or 0),
            str(summary["cancelled_bookings"] or 0),
            str(summary["total_checkins"] or 0),
            str(summary["total_checkouts"] or 0)
        ]
    ]

    summary_table = Table(
        summary_data,
        colWidths=[120, 120, 100, 100, 100, 100]
    )

    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), HexColor("#102d59")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 1), (-1, 1), HexColor("#edf2f8")),
        ("TEXTCOLOR", (0, 1), (-1, 1), HexColor("#26364a")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 7),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")
    ]))

    story.append(summary_table)
    story.append(Spacer(1, 20))

    story.append(Paragraph(
        "Booking Details",
        styles["Heading2"]
    ))

    # Booking table headings
    headers = [
        "Reference",
        "Name",
        "Email",
        "Phone",
        "Workspace",
        "Location",
        "Seat",
        "Date",
        "Time Slot",
        "Check-In",
        "Check-Out",
        "Status"
    ]

    table_data = [headers]

    # Add all bookings
    cell_style = ParagraphStyle(
        "CellStyle",
        parent=styles["Normal"],
        fontSize=6,
        leading=8,
        wordWrap="CJK"
    )

    for booking in bookings:

        values = [
            booking["booking_id"],
            booking["name"],
            booking["email"],
            booking["phone_number"],
            booking["workspace_name"],
            booking["location"],
            booking["seat_number"],
            booking["booking_date"],
            booking["time_slot"],
            booking["check_in_time"],
            booking["check_out_time"],
            booking["status"]
        ]

        row = [
            Paragraph(
                escape(str(value if value is not None else "-")),
                cell_style
            )
            for value in values
        ]

        table_data.append(row)

    # Display message when there are no bookings
    if not bookings:
        story.append(Paragraph(
            "No booking records found.",
            styles["Normal"]
        ))
    else:
        booking_table = Table(
            table_data,
            colWidths=[
                40, 65, 95, 75, 70, 70,
                35, 55, 75, 55, 55, 50
            ],
            repeatRows=1
        )

        booking_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#102d59")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 7),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.white, HexColor("#edf2f8")]),
            ("PADDING", (0, 0), (-1, -1), 4)
        ]))

        story.append(booking_table)

    # Generate PDF
    pdf.build(story)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="Book_My_Seat_Booking_History.pdf",
        mimetype="application/pdf"
    )


# ---------------- ADMIN EDIT BOOKING ----------------

@app.route("/admin/edit-booking/<int:booking_id>", methods=["GET", "POST"])
def admin_edit_booking(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT b.*, s.seat_number, w.workspace_name
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.id = ?
        """, (booking_id,)).fetchone()

        if booking is None:
            return "Booking not found", 404

        if request.method == "POST":

            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone_number", "").strip()
            date = request.form.get("booking_date", "").strip()
            time_slot = request.form.get("time_slot", "").strip()

            if not all([name, email, phone, date, time_slot]):
                return "Please fill all fields."

            if time_slot not in [
                "09:00 AM - 12:00 PM",
                "12:00 PM - 03:00 PM",
                "03:00 PM - 06:00 PM",
                "06:00 PM - 09:00 PM"
            ]:
                return "Invalid time slot."

            if booking["status"] != "Booked":
                return "Only active bookings can be edited."

            existing = conn.execute("""
                SELECT id FROM bookings
                WHERE seat_id = ?
                AND booking_date = ?
                AND time_slot = ?
                AND status = 'Booked'
                AND id != ?
            """, (
                booking["seat_id"], date, time_slot, booking_id
            )).fetchone()

            if existing:
                return "This seat is already booked for that date and time."

            conn.execute("""
                UPDATE bookings
                SET name = ?, email = ?, phone_number = ?,
                    booking_date = ?, time_slot = ?
                WHERE id = ?
            """, (name, email, phone, date, time_slot, booking_id))

            conn.commit()

            return redirect(url_for("admin_bookings"))

        return render_template(
            "admin_edit_booking.html",
            booking=booking
        )

    finally:
        conn.close()



# ---------------- ADMIN CANCEL BOOKING ----------------

@app.route("/admin/cancel-booking/<int:booking_id>", methods=["POST"])
def admin_cancel_booking(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        conn.execute("""
            UPDATE bookings
            SET status = 'Cancelled'
            WHERE id = ? AND status = 'Booked'
        """, (booking_id,))

        conn.commit()

        return redirect(url_for("admin_bookings"))

    finally:
        conn.close()

# ---------------- ADMIN MANAGE SEATS ----------------

@app.route("/admin/seats")
def admin_seats():

    # Check whether user is logged in
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Check whether user is admin
    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        seats = conn.execute("""
            SELECT
                seats.id,
                seats.seat_number,
                seats.status,
                seats.workspace_id,
                workspaces.workspace_name
            FROM seats
            JOIN workspaces ON seats.workspace_id = workspaces.id
            ORDER BY seats.id DESC
        """).fetchall()

        workspaces = conn.execute("""
            SELECT *
            FROM workspaces
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "admin_seats.html",
        seats=seats,
        workspaces=workspaces
    )

# ---------------- ADD ADMIN SEAT ----------------

@app.route("/admin/seats/add", methods=["POST"])
def add_admin_seat():

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    seat_number = request.form.get("seat_number", "").strip()
    workspace_id = request.form.get("workspace_id", "").strip()

    if not seat_number or not workspace_id:
        flash("Please enter a seat number and select a workspace.")
        return redirect(url_for("admin_seats"))

    conn = connect_db()

    try:
        workspace = conn.execute(
            "SELECT id FROM workspaces WHERE id = ? AND is_active = 1",
            (workspace_id,)
        ).fetchone()

        if workspace is None:
            flash("Please select a valid active workspace.")
            return redirect(url_for("admin_seats"))

        conn.execute("""
            INSERT INTO seats (workspace_id, seat_number, status)
            VALUES (?, ?, 'Available')
        """, (workspace_id, seat_number))

        conn.commit()
        flash("Seat added successfully!")

    except sqlite3.IntegrityError:
        conn.rollback()
        flash("Seat number already exists in this workspace.")

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to add seat.")
        flash("Unable to add seat.")

    finally:
        conn.close()

    return redirect(url_for("admin_seats"))


# ---------------- UPDATE SEAT ----------------

@app.route("/admin/seats/update/<int:seat_id>", methods=["POST"])
def update_admin_seat(seat_id):

    # Check whether user is logged in
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Check whether user is admin
    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    seat_number = request.form.get("seat_number", "").strip()
    workspace_id = request.form.get("workspace_id", "").strip()

    if not seat_number or not workspace_id:
        return "Please fill all fields correctly"

    conn = connect_db()

    try:
        seat = conn.execute(
            "SELECT status FROM seats WHERE id = ?",
            (seat_id,)
        ).fetchone()

        if seat is None:
            return "Seat not found"

        if seat["status"] != "Available":
            return "Only available seats can be updated"

        conn.execute("""
            UPDATE seats
            SET seat_number = ?, workspace_id = ?
            WHERE id = ?
        """, (seat_number, workspace_id, seat_id))

        conn.commit()
        flash("Seat updated successfully!")
        return redirect(url_for("admin_seats"))

    except sqlite3.IntegrityError:
        conn.rollback()
        return "Seat number already exists in this workspace"

    finally:
        conn.close()

# ---------------- DEACTIVATE SEAT ----------------

@app.route("/admin/seats/deactivate/<int:seat_id>", methods=["POST"])
def deactivate_admin_seat(seat_id):

    # Check whether user is logged in
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Check whether user is admin
    if session.get("user_role") != "admin":
        return "403 Forbidden - Admin access only", 403

    conn = connect_db()

    try:
        seat = conn.execute(
            "SELECT status FROM seats WHERE id = ?",
            (seat_id,)
        ).fetchone()

        if seat is None:
            return "Seat not found"

        if seat["status"] == "Booked":
            return "Cannot deactivate a booked seat"

        conn.execute("""
            UPDATE seats
            SET status = 'Inactive'
            WHERE id = ?
        """, (seat_id,))

        conn.commit()
        flash("Seat deactivated successfully!")
        return redirect(url_for("admin_seats"))

    finally:
        conn.close()



# ---------------- OWNER MANAGE SEATS ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>/seats")
def owner_manage_seats(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        seats = conn.execute("""
            SELECT id, seat_number, status, workspace_id
            FROM seats
            WHERE workspace_id = ?
            ORDER BY id DESC
        """, (workspace_id,)).fetchall()

    finally:
        conn.close()

    return render_template(
        "owner_manage_seats.html",
        workspace=workspace,
        seats=seats
    )


# ---------------- OWNER ADD SEAT ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>/seats/add",
           methods=["POST"])
def owner_add_seat(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    seat_number = request.form.get("seat_number", "").strip()

    if not seat_number:
        flash("Please enter a seat number.")
        return redirect(url_for(
            "owner_manage_seats", workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        conn.execute("""
            INSERT INTO seats (workspace_id, seat_number, status)
            VALUES (?, ?, 'Available')
        """, (workspace_id, seat_number))

        conn.commit()
        flash("Seat added successfully!")

    except sqlite3.IntegrityError:
        conn.rollback()
        flash("This seat number already exists in this workspace.")

    except sqlite3.Error:
        conn.rollback()
        logging.exception("Unable to add owner seat.")
        flash("Unable to add seat.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_seats", workspace_id=workspace_id
    ))


# ---------------- OWNER UPDATE SEAT ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>/seats/update/<int:seat_id>",
           methods=["POST"])
def owner_update_seat(workspace_id, seat_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    seat_number = request.form.get("seat_number", "").strip()

    if not seat_number:
        flash("Please enter a seat number.")
        return redirect(url_for(
            "owner_manage_seats", workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        seat = conn.execute("""
            SELECT seats.id, seats.status
            FROM seats
            JOIN workspaces ON seats.workspace_id = workspaces.id
            WHERE seats.id = ?
              AND seats.workspace_id = ?
              AND workspaces.owner_id = ?
        """, (seat_id, workspace_id, session["user_id"])).fetchone()

        if seat is None:
            return "Seat not found or not assigned to your workspace", 404

        if seat["status"] != "Available":
            flash("Only available seats can be updated.")
            return redirect(url_for(
                "owner_manage_seats", workspace_id=workspace_id
            ))

        conn.execute("""
            UPDATE seats
            SET seat_number = ?
            WHERE id = ?
        """, (seat_number, seat_id))

        conn.commit()
        flash("Seat updated successfully!")

    except sqlite3.IntegrityError:
        conn.rollback()
        flash("This seat number already exists in this workspace.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_seats", workspace_id=workspace_id
    ))


# ---------------- OWNER DEACTIVATE SEAT ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>/seats/deactivate/<int:seat_id>",
           methods=["POST"])
def owner_deactivate_seat(workspace_id, seat_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        seat = conn.execute("""
            SELECT seats.id, seats.status
            FROM seats
            JOIN workspaces ON seats.workspace_id = workspaces.id
            WHERE seats.id = ?
              AND seats.workspace_id = ?
              AND workspaces.owner_id = ?
        """, (seat_id, workspace_id, session["user_id"])).fetchone()

        if seat is None:
            return "Seat not found or not assigned to your workspace", 404

        if seat["status"] != "Available":
            flash("Only available seats can be deactivated.")
            return redirect(url_for(
                "owner_manage_seats", workspace_id=workspace_id
            ))

        conn.execute("""
            UPDATE seats
            SET status = 'Inactive'
            WHERE id = ?
        """, (seat_id,))

        conn.commit()
        flash("Seat deactivated successfully!")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_seats", workspace_id=workspace_id
    ))


# ---------------- OWNER ACTIVATE SEAT ----------------

@app.route("/owner/manage-workspace/<int:workspace_id>/seats/activate/<int:seat_id>",
           methods=["POST"])
def owner_activate_seat(workspace_id, seat_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        seat = conn.execute("""
            SELECT seats.id, seats.status
            FROM seats
            JOIN workspaces ON seats.workspace_id = workspaces.id
            WHERE seats.id = ?
              AND seats.workspace_id = ?
              AND workspaces.owner_id = ?
        """, (seat_id, workspace_id, session["user_id"])).fetchone()

        if seat is None:
            return "Seat not found or not assigned to your workspace", 404

        if seat["status"] != "Inactive":
            flash("Only inactive seats can be activated.")
            return redirect(url_for(
                "owner_manage_seats", workspace_id=workspace_id
            ))

        conn.execute("""
            UPDATE seats
            SET status = 'Available'
            WHERE id = ?
        """, (seat_id,))

        conn.commit()
        flash("Seat activated successfully!")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_seats", workspace_id=workspace_id
    ))


# ---------------- OWNER TIME SLOT MANAGEMENT ----------------

def format_slot_time(value):
    return datetime.strptime(value, "%H:%M").strftime("%I:%M %p")


def time_slot_overlaps(conn, workspace_id, start_time, end_time, exclude_id=None):
    query = """
        SELECT COUNT(*) AS total
        FROM workspace_time_slots
        WHERE workspace_id = ?
          AND is_active = 1
          AND start_time < ?
          AND end_time > ?
    """
    params = [workspace_id, end_time, start_time]

    if exclude_id is not None:
        query += " AND id != ?"
        params.append(exclude_id)

    return conn.execute(query, params).fetchone()["total"] > 0


# VIEW TIME SLOTS
@app.route("/owner/manage-workspace/<int:workspace_id>/time-slots")
def owner_manage_time_slots(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        # Add the existing four default slots for older workspaces
        existing_slots = conn.execute("""
            SELECT COUNT(*) AS total
            FROM workspace_time_slots
            WHERE workspace_id = ?
        """, (workspace_id,)).fetchone()["total"]

        if existing_slots == 0:
            default_slots = [
                ("09:00", "12:00"),
                ("12:00", "15:00"),
                ("15:00", "18:00"),
                ("18:00", "21:00")
            ]

            for start_time, end_time in default_slots:
                conn.execute("""
                    INSERT INTO workspace_time_slots (
                        workspace_id, start_time, end_time, is_active
                    )
                    VALUES (?, ?, ?, 1)
                """, (workspace_id, start_time, end_time))

            conn.commit()

        slots = conn.execute("""
            SELECT id, start_time, end_time, is_active
            FROM workspace_time_slots
            WHERE workspace_id = ?
            ORDER BY start_time
        """, (workspace_id,)).fetchall()

        return render_template(
            "owner_manage_time_slots.html",
            workspace=workspace,
            slots=slots
        )

    finally:
        conn.close()


# ADD TIME SLOT
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/time-slots/add",
    methods=["POST"]
)
def owner_add_time_slot(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()

    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")

        if end <= start:
            flash("End time must be later than start time.")
            return redirect(url_for(
                "owner_manage_time_slots", workspace_id=workspace_id
            ))

    except ValueError:
        flash("Please enter valid start and end times.")
        return redirect(url_for(
            "owner_manage_time_slots", workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        if time_slot_overlaps(conn, workspace_id, start_time, end_time):
            flash("This time slot overlaps an existing active time slot.")
        else:
            conn.execute("""
                INSERT INTO workspace_time_slots (
                    workspace_id, start_time, end_time, is_active
                )
                VALUES (?, ?, ?, 1)
            """, (workspace_id, start_time, end_time))

            conn.commit()
            flash("Time slot added successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_time_slots", workspace_id=workspace_id
    ))


# EDIT TIME SLOT
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/time-slots/update/<int:slot_id>",
    methods=["POST"]
)
def owner_update_time_slot(workspace_id, slot_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    start_time = request.form.get("start_time", "").strip()
    end_time = request.form.get("end_time", "").strip()

    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")

        if end <= start:
            flash("End time must be later than start time.")
            return redirect(url_for(
                "owner_manage_time_slots", workspace_id=workspace_id
            ))

    except ValueError:
        flash("Please enter valid start and end times.")
        return redirect(url_for(
            "owner_manage_time_slots", workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        slot = conn.execute("""
            SELECT ts.*
            FROM workspace_time_slots ts
            JOIN workspaces w ON w.id = ts.workspace_id
            WHERE ts.id = ?
              AND ts.workspace_id = ?
              AND w.owner_id = ?
        """, (slot_id, workspace_id, session["user_id"])).fetchone()

        if slot is None:
            return "Time slot not found or not assigned to you", 404

        old_label = (
            f"{format_slot_time(slot['start_time'])} - "
            f"{format_slot_time(slot['end_time'])}"
        )

        # Preserve the time of existing active bookings
        existing_bookings = conn.execute("""
            SELECT COUNT(*) AS total
            FROM bookings b
            JOIN seats s ON s.id = b.seat_id
            WHERE s.workspace_id = ?
              AND b.time_slot = ?
              AND b.status = 'Booked'
        """, (workspace_id, old_label)).fetchone()["total"]

        if existing_bookings:
            flash(
                "This slot has active bookings. It cannot be edited "
                "until those bookings are no longer active."
            )

        elif slot["is_active"] and time_slot_overlaps(
            conn, workspace_id, start_time, end_time, slot_id
        ):
            flash("This time slot overlaps another active time slot.")

        else:
            conn.execute("""
                UPDATE workspace_time_slots
                SET start_time = ?, end_time = ?
                WHERE id = ? AND workspace_id = ?
            """, (start_time, end_time, slot_id, workspace_id))

            conn.commit()
            flash("Time slot updated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_time_slots", workspace_id=workspace_id
    ))


# DEACTIVATE TIME SLOT
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/time-slots/deactivate/<int:slot_id>",
    methods=["POST"]
)
def owner_deactivate_time_slot(workspace_id, slot_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        slot = conn.execute("""
            SELECT ts.id
            FROM workspace_time_slots ts
            JOIN workspaces w ON w.id = ts.workspace_id
            WHERE ts.id = ?
              AND ts.workspace_id = ?
              AND w.owner_id = ?
        """, (slot_id, workspace_id, session["user_id"])).fetchone()

        if slot is None:
            return "Time slot not found or not assigned to you", 404

        conn.execute("""
            UPDATE workspace_time_slots
            SET is_active = 0
            WHERE id = ? AND workspace_id = ?
        """, (slot_id, workspace_id))

        conn.commit()
        flash("Time slot deactivated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_time_slots", workspace_id=workspace_id
    ))


# ACTIVATE TIME SLOT
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/time-slots/activate/<int:slot_id>",
    methods=["POST"]
)
def owner_activate_time_slot(workspace_id, slot_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        slot = conn.execute("""
            SELECT ts.*
            FROM workspace_time_slots ts
            JOIN workspaces w ON w.id = ts.workspace_id
            WHERE ts.id = ?
              AND ts.workspace_id = ?
              AND w.owner_id = ?
        """, (slot_id, workspace_id, session["user_id"])).fetchone()

        if slot is None:
            return "Time slot not found or not assigned to you", 404

        if time_slot_overlaps(
            conn, workspace_id,
            slot["start_time"], slot["end_time"], slot_id
        ):
            flash("This slot overlaps another active time slot.")
        else:
            conn.execute("""
                UPDATE workspace_time_slots
                SET is_active = 1
                WHERE id = ? AND workspace_id = ?
            """, (slot_id, workspace_id))

            conn.commit()
            flash("Time slot activated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_time_slots", workspace_id=workspace_id
    ))




# ---------------- OWNER BOOKING DATE MANAGEMENT ----------------

# VIEW BOOKING DATES
@app.route("/owner/manage-workspace/<int:workspace_id>/booking-dates")
def owner_manage_booking_dates(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id, workspace_name, location
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        booking_dates = conn.execute("""
            SELECT id, booking_date, is_active
            FROM workspace_booking_dates
            WHERE workspace_id = ?
            ORDER BY booking_date
        """, (workspace_id,)).fetchall()

        return render_template(
            "owner_manage_booking_dates.html",
            workspace=workspace,
            booking_dates=booking_dates,
            today=datetime.now().strftime("%Y-%m-%d")
        )

    finally:
        conn.close()


# ADD BOOKING DATE
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/booking-dates/add",
    methods=["POST"]
)
def owner_add_booking_date(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    booking_date = request.form.get("booking_date", "").strip()

    try:
        parsed_date = datetime.strptime(
            booking_date, "%Y-%m-%d"
        ).date()

        if parsed_date < datetime.now().date():
            flash("Past booking dates are not allowed.")
            return redirect(url_for(
                "owner_manage_booking_dates",
                workspace_id=workspace_id
            ))

    except ValueError:
        flash("Please select a valid booking date.")
        return redirect(url_for(
            "owner_manage_booking_dates",
            workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT id FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            return "Workspace not found or not assigned to you", 404

        try:
            conn.execute("""
                INSERT INTO workspace_booking_dates (
                    workspace_id, booking_date, is_active
                )
                VALUES (?, ?, 1)
            """, (workspace_id, booking_date))

            conn.commit()
            flash("Booking date added successfully.")

        except sqlite3.IntegrityError:
            flash("This booking date already exists.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_booking_dates",
        workspace_id=workspace_id
    ))


# EDIT BOOKING DATE
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/booking-dates/update/<int:date_id>",
    methods=["POST"]
)
def owner_update_booking_date(workspace_id, date_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    new_date = request.form.get("booking_date", "").strip()

    try:
        parsed_date = datetime.strptime(
            new_date, "%Y-%m-%d"
        ).date()

        if parsed_date < datetime.now().date():
            flash("Past booking dates are not allowed.")
            return redirect(url_for(
                "owner_manage_booking_dates",
                workspace_id=workspace_id
            ))

    except ValueError:
        flash("Please select a valid date.")
        return redirect(url_for(
            "owner_manage_booking_dates",
            workspace_id=workspace_id
        ))

    conn = connect_db()

    try:
        date_row = conn.execute("""
            SELECT bd.*
            FROM workspace_booking_dates bd
            JOIN workspaces w ON w.id = bd.workspace_id
            WHERE bd.id = ?
              AND bd.workspace_id = ?
              AND w.owner_id = ?
        """, (date_id, workspace_id, session["user_id"])).fetchone()

        if date_row is None:
            return "Booking date not found or not assigned to you", 404

        existing = conn.execute("""
            SELECT id
            FROM workspace_booking_dates
            WHERE workspace_id = ?
              AND booking_date = ?
              AND id != ?
        """, (workspace_id, new_date, date_id)).fetchone()

        if existing:
            flash("This booking date already exists.")

        else:
            old_date = date_row["booking_date"]

            existing_bookings = conn.execute("""
                SELECT COUNT(*) AS total
                FROM bookings b
                JOIN seats s ON s.id = b.seat_id
                WHERE s.workspace_id = ?
                  AND b.booking_date = ?
                  AND b.status = 'Booked'
            """, (workspace_id, old_date)).fetchone()["total"]

            if existing_bookings:
                flash("This date has active bookings and cannot be edited.")

            else:
                conn.execute("""
                    UPDATE workspace_booking_dates
                    SET booking_date = ?
                    WHERE id = ? AND workspace_id = ?
                """, (new_date, date_id, workspace_id))

                conn.commit()
                flash("Booking date updated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_booking_dates",
        workspace_id=workspace_id
    ))


# DEACTIVATE BOOKING DATE
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/booking-dates/deactivate/<int:date_id>",
    methods=["POST"]
)
def owner_deactivate_booking_date(workspace_id, date_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        date_row = conn.execute("""
            SELECT bd.id
            FROM workspace_booking_dates bd
            JOIN workspaces w ON w.id = bd.workspace_id
            WHERE bd.id = ?
              AND bd.workspace_id = ?
              AND w.owner_id = ?
        """, (date_id, workspace_id, session["user_id"])).fetchone()

        if date_row is None:
            return "Booking date not found or not assigned to you", 404

        conn.execute("""
            UPDATE workspace_booking_dates
            SET is_active = 0
            WHERE id = ? AND workspace_id = ?
        """, (date_id, workspace_id))

        conn.commit()
        flash("Booking date deactivated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_booking_dates",
        workspace_id=workspace_id
    ))


# ACTIVATE BOOKING DATE
@app.route(
    "/owner/manage-workspace/<int:workspace_id>/booking-dates/activate/<int:date_id>",
    methods=["POST"]
)
def owner_activate_booking_date(workspace_id, date_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return "403 Forbidden - Owner access only", 403

    conn = connect_db()

    try:
        date_row = conn.execute("""
            SELECT bd.*
            FROM workspace_booking_dates bd
            JOIN workspaces w ON w.id = bd.workspace_id
            WHERE bd.id = ?
              AND bd.workspace_id = ?
              AND w.owner_id = ?
        """, (date_id, workspace_id, session["user_id"])).fetchone()

        if date_row is None:
            return "Booking date not found or not assigned to you", 404

        if datetime.strptime(
            date_row["booking_date"], "%Y-%m-%d"
        ).date() < datetime.now().date():

            flash("Past booking dates cannot be activated.")

        else:
            conn.execute("""
                UPDATE workspace_booking_dates
                SET is_active = 1
                WHERE id = ? AND workspace_id = ?
            """, (date_id, workspace_id))

            conn.commit()
            flash("Booking date activated successfully.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_booking_dates",
        workspace_id=workspace_id
    ))


# ---------------- OWNER BOOKING MANAGEMENT ----------------

@app.route("/owner/manage-bookings/<int:workspace_id>")
def owner_manage_bookings(workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        workspace = conn.execute("""
            SELECT *
            FROM workspaces
            WHERE id = ? AND owner_id = ?
        """, (workspace_id, session["user_id"])).fetchone()

        if workspace is None:
            flash("You are not authorized to manage this workspace.")
            return redirect(url_for("owner_dashboard"))

        search = request.args.get("search", "").strip()
        booking_date = request.args.get("booking_date", "")
        status = request.args.get("status", "").strip()

        query = """
            SELECT
                b.id AS booking_id,
                b.name,
                b.email,
                b.phone_number,
                b.booking_date,
                b.time_slot,
                b.status,
                s.seat_number
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            WHERE s.workspace_id = ?
        """

        params = [workspace_id]

        if search:
            query += """
                AND (
                    b.name LIKE ?
                    OR b.email LIKE ?
                    OR s.seat_number LIKE ?
                )
            """
            params.extend([
                f"%{search}%",
                f"%{search}%",
                f"%{search}%"
            ])

        if booking_date:
            query += " AND b.booking_date = ?"
            params.append(booking_date)

        if status:
            query += " AND b.status = ?"
            params.append(status)

        query += " ORDER BY b.booking_date DESC, b.id DESC"

        bookings = conn.execute(query, params).fetchall()

        summary = conn.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN b.status = 'Booked' THEN 1 ELSE 0 END) AS booked,
                SUM(CASE WHEN b.status = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled,
                SUM(CASE WHEN b.status = 'Completed' THEN 1 ELSE 0 END) AS completed
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            WHERE s.workspace_id = ?
        """, (workspace_id,)).fetchone()

        return render_template(
            "owner_manage_bookings.html",
            workspace=workspace,
            bookings=bookings,
            summary=summary,
            search=search,
            booking_date=booking_date,
            status=status
        )

    finally:
        conn.close()


# ---------------- OWNER CANCEL BOOKING ----------------

@app.route("/owner/cancel-booking/<int:booking_id>/<int:workspace_id>", methods=["POST"])
def owner_cancel_booking(booking_id, workspace_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "owner":
        return redirect(url_for("login"))

    conn = connect_db()

    try:
        booking = conn.execute("""
            SELECT b.id, b.seat_id, b.status
            FROM bookings b
            JOIN seats s ON b.seat_id = s.id
            JOIN workspaces w ON s.workspace_id = w.id
            WHERE b.id = ?
              AND w.id = ?
              AND w.owner_id = ?
        """, (
            booking_id,
            workspace_id,
            session["user_id"]
        )).fetchone()

        if booking is None:
            flash("Booking not found or access denied.")
            return redirect(url_for(
                "owner_manage_bookings",
                workspace_id=workspace_id
            ))

        if booking["status"] != "Booked":
            flash("Only active bookings can be cancelled.")
            return redirect(url_for(
                "owner_manage_bookings",
                workspace_id=workspace_id
            ))

        conn.execute("""
            UPDATE bookings
            SET status = 'Cancelled'
            WHERE id = ?
        """, (booking_id,))

        other_bookings = conn.execute("""
            SELECT COUNT(*) AS total
            FROM bookings
            WHERE seat_id = ?
              AND status = 'Booked'
        """, (booking["seat_id"],)).fetchone()["total"]

        if other_bookings == 0:
            conn.execute("""
                UPDATE seats
                SET status = 'Available'
                WHERE id = ?
            """, (booking["seat_id"],))

        conn.commit()
        flash("Booking cancelled successfully.")

    except Exception:
        conn.rollback()
        logging.exception("Owner booking cancellation failed")
        flash("Unable to cancel booking.")

    finally:
        conn.close()

    return redirect(url_for(
        "owner_manage_bookings",
        workspace_id=workspace_id
    ))


# ---------------- ERROR HANDLERS ----------------

@app.errorhandler(404)
def page_not_found(error):
    logging.warning("Page not found: %s", request.path)
    return "Page Not Found", 404


@app.errorhandler(500)
def server_error(error):
    logging.exception("Internal Server Error")
    return "Something went wrong. Check app.log for details.", 500


# ---------------- RUN APPLICATION ----------------

if __name__ == "__main__":
    create_table()
    app.run(host="0.0.0.0", port=5000, debug=False)


