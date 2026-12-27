from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import sqlite3
from pathlib import Path
from datetime import datetime
import os
import sys
import threading
import webbrowser

# PyInstaller stores read-only web assets in _MEIPASS. Keep the SQLite database
# in a writable per-user folder when running as a packaged desktop executable.
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
BASE_DIR = Path(__file__).resolve().parent
if getattr(sys, "frozen", False):
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CarePointHospital"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
else:
    DATA_DIR = BASE_DIR
DB_PATH = DATA_DIR / "hospital.db"
app = Flask(__name__, template_folder=str(RESOURCE_DIR / "templates"),
            static_folder=str(RESOURCE_DIR / "static"))
app.secret_key = os.environ.get("SECRET_KEY", "carepoint-development-key-change-before-deployment")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)

@app.context_processor
def inject_template_values():
    return {"today": datetime.now().date().isoformat()}

@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('patient','admin')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            available INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL,
            doctor_id INTEGER NOT NULL,
            appointment_date TEXT NOT NULL,
            appointment_time TEXT NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            created_at TEXT NOT NULL,
            FOREIGN KEY(patient_id) REFERENCES users(id),
            FOREIGN KEY(doctor_id) REFERENCES doctors(id)
        );
        """)
        count = db.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
        if count == 0:
            db.executemany(
                "INSERT INTO doctors(full_name,specialty,email) VALUES(?,?,?)",
                [
                    ("Dr. Olivia Bennett", "Cardiology", "olivia.bennett@example.test"),
                    ("Dr. Ethan Carter", "Dermatology", "ethan.carter@example.test"),
                    ("Dr. Sophia Mitchell", "Pediatrics", "sophia.mitchell@example.test"),
                    ("Dr. Noah Wilson", "General Medicine", "noah.wilson@example.test"),
                ],
            )
        admin = db.execute("SELECT id FROM users WHERE email = ?", ("admin@hospital.test",)).fetchone()
        if not admin:
            db.execute(
                "INSERT INTO users(full_name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                ("System Administrator", "admin@hospital.test",
                 generate_password_hash("Admin123!"), "admin", datetime.now().isoformat(timespec="seconds"))
            )

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Administrator access is required.", "warning")
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapped

init_db()

@app.route("/")
def index():
    with get_db() as db:
        doctors = db.execute("SELECT * FROM doctors WHERE available=1 ORDER BY full_name").fetchall()
    return render_template("index.html", doctors=doctors)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 8:
            flash("Enter your name, a valid email, and a password of at least 8 characters.", "danger")
            return render_template("register.html")
        try:
            with get_db() as db:
                db.execute(
                    "INSERT INTO users(full_name,email,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                    (name, email, generate_password_hash(password), "patient",
                     datetime.now().isoformat(timespec="seconds"))
                )
            flash("Your patient account has been created. You can now sign in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("An account with this email already exists.", "danger")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db() as db:
            user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["name"] = user["full_name"]
            session["role"] = user["role"]
            return redirect(url_for("admin_dashboard" if user["role"] == "admin" else "patient_dashboard"))
        flash("The email or password is incorrect.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("index"))

@app.route("/patient")
@login_required
def patient_dashboard():
    if session.get("role") != "patient":
        return redirect(url_for("admin_dashboard"))
    with get_db() as db:
        appointments = db.execute("""
            SELECT a.*, d.full_name AS doctor_name, d.specialty
            FROM appointments a JOIN doctors d ON a.doctor_id=d.id
            WHERE a.patient_id=? ORDER BY a.appointment_date DESC, a.appointment_time DESC
        """, (session["user_id"],)).fetchall()
    return render_template("patient.html", appointments=appointments)

@app.route("/book", methods=["GET", "POST"])
@login_required
def book():
    if session.get("role") != "patient":
        return redirect(url_for("admin_dashboard"))
    with get_db() as db:
        doctors = db.execute("SELECT * FROM doctors WHERE available=1 ORDER BY full_name").fetchall()
        if request.method == "POST":
            doctor_id = request.form.get("doctor_id", type=int)
            date = request.form.get("appointment_date", "")
            time = request.form.get("appointment_time", "")
            reason = request.form.get("reason", "").strip()
            try:
                selected_date = datetime.strptime(date, "%Y-%m-%d").date()
                if selected_date < datetime.now().date():
                    raise ValueError
            except ValueError:
                flash("Choose a valid date that is not in the past.", "danger")
                return render_template("book.html", doctors=doctors)
            if not doctor_id or not time or not reason:
                flash("Please complete every field.", "danger")
                return render_template("book.html", doctors=doctors)
            doctor = db.execute("SELECT id FROM doctors WHERE id=? AND available=1", (doctor_id,)).fetchone()
            if not doctor:
                flash("Please select an available doctor.", "danger")
                return render_template("book.html", doctors=doctors, today=datetime.now().date().isoformat())
            conflict = db.execute("""
                SELECT id FROM appointments
                WHERE doctor_id=? AND appointment_date=? AND appointment_time=? AND status!='Cancelled'
            """, (doctor_id, date, time)).fetchone()
            if conflict:
                flash("That time slot is already booked. Please choose another time.", "danger")
                return render_template("book.html", doctors=doctors, today=datetime.now().date().isoformat())
            db.execute("""
                INSERT INTO appointments(patient_id,doctor_id,appointment_date,appointment_time,reason,status,created_at)
                VALUES(?,?,?,?,?,'Pending',?)
            """, (session["user_id"], doctor_id, date, time, reason, datetime.now().isoformat(timespec="seconds")))
            flash("Your appointment request has been submitted.", "success")
            return redirect(url_for("patient_dashboard"))
    return render_template("book.html", doctors=doctors, today=datetime.now().date().isoformat())

@app.route("/cancel/<int:appointment_id>", methods=["POST"])
@login_required
def cancel_appointment(appointment_id):
    with get_db() as db:
        appointment = db.execute("SELECT * FROM appointments WHERE id=?", (appointment_id,)).fetchone()
        if not appointment or (session.get("role") == "patient" and appointment["patient_id"] != session["user_id"]):
            flash("Appointment not found.", "danger")
        elif appointment["status"] in ("Completed", "Cancelled"):
            flash("This appointment can no longer be cancelled.", "warning")
        else:
            db.execute("UPDATE appointments SET status='Cancelled' WHERE id=?", (appointment_id,))
            flash("Appointment cancelled.", "success")
    return redirect(url_for("admin_dashboard" if session.get("role") == "admin" else "patient_dashboard"))

@app.route("/admin")
@login_required
@admin_required
def admin_dashboard():
    with get_db() as db:
        appointments = db.execute("""
            SELECT a.*, u.full_name AS patient_name, u.email AS patient_email,
                   d.full_name AS doctor_name, d.specialty
            FROM appointments a
            JOIN users u ON a.patient_id=u.id
            JOIN doctors d ON a.doctor_id=d.id
            ORDER BY a.appointment_date DESC, a.appointment_time DESC
        """).fetchall()
        doctors = db.execute("SELECT * FROM doctors ORDER BY full_name").fetchall()
        patients_count = db.execute("SELECT COUNT(*) FROM users WHERE role='patient'").fetchone()[0]
        pending_count = db.execute("SELECT COUNT(*) FROM appointments WHERE status='Pending'").fetchone()[0]
    return render_template("admin.html", appointments=appointments, doctors=doctors,
                           patients_count=patients_count, pending_count=pending_count)

@app.route("/admin/appointment/<int:appointment_id>/status", methods=["POST"])
@login_required
@admin_required
def update_status(appointment_id):
    status = request.form.get("status")
    if status not in ("Pending", "Confirmed", "Completed", "Cancelled"):
        flash("Invalid appointment status.", "danger")
    else:
        with get_db() as db:
            db.execute("UPDATE appointments SET status=? WHERE id=?", (status, appointment_id))
        flash("Appointment status updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/doctor", methods=["POST"])
@login_required
@admin_required
def add_doctor():
    name = request.form.get("full_name", "").strip()
    specialty = request.form.get("specialty", "").strip()
    email = request.form.get("email", "").strip().lower()
    if not name or not specialty or not email:
        flash("Complete all doctor fields.", "danger")
    else:
        try:
            with get_db() as db:
                db.execute("INSERT INTO doctors(full_name,specialty,email) VALUES(?,?,?)", (name,specialty,email))
            flash("Doctor added.", "success")
        except sqlite3.IntegrityError:
            flash("A doctor with that email already exists.", "danger")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/doctor/<int:doctor_id>/availability", methods=["POST"])
@login_required
@admin_required
def toggle_doctor(doctor_id):
    with get_db() as db:
        db.execute("UPDATE doctors SET available=CASE available WHEN 1 THEN 0 ELSE 1 END WHERE id=?", (doctor_id,))
    flash("Doctor availability updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404

if __name__ == "__main__":
    init_db()
    if getattr(sys, "frozen", False):
        # Packaged desktop mode: launch a local web server and open the browser.
        try:
            from waitress import serve
            threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:5000")).start()
            serve(app, host="127.0.0.1", port=5000)
        except ImportError:
            app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
    else:
        app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
