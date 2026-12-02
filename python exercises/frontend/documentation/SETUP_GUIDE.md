# Book My Seat – Setup Guide

## 1. Project Overview

Book My Seat is a workspace booking web application developed using Python and Flask.

Users can register, log in, view available workspaces, book seats, and manage their bookings.

Administrators can manage workspaces and seats.

## 2. Technologies Used

- Python
- Flask
- SQLite Database
- HTML
- CSS
- JavaScript

## 3. Project Requirements

Install the following:

- Python 3
- Visual Studio Code
- Web browser

## 4. Project Folder

Main application folder:

`python exercises/frontend/`

Important files:

- `app.py` – Main Flask application.
- `users.db` – SQLite database.
- `templates/` – HTML pages.
- `static/` – CSS and other static files.
- `tests/` – Application test cases.

## 5. Install Flask

Open the VS Code terminal and run:

```bash
python -m pip install Flask
```

## 6. Run the Application

Open the terminal and navigate to the frontend folder:

```bash
cd "python exercises/frontend"
```

Start the Flask application:

```bash
python app.py
```

## 7. Open the Application

Open your browser and visit:

`http://127.0.0.1:5000/`

The application will open.

## 8. User Access

- Register a new account.
- Log in using your email and password.
- View available workspaces.
- Select and book an available seat.
- View or cancel your bookings.

## 9. Administrator Access

Administrators can:

- View the admin dashboard.
- Manage seats.
- Add seats.
- Update available seats.
- Deactivate seats.

Admin pages are restricted using role-based access control.

## 10. Run Unit Tests

From the frontend folder, execute:

```bash
python -m unittest discover -s tests -t . -v
```

The tests verify important application functionality, including registration, login, booking, cancellation, and admin access.

## 11. Stop the Application

Press `Ctrl + C` in the terminal to stop the Flask server.
