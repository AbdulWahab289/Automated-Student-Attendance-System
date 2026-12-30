"""Web application. Run:  python app.py"""
import base64
import binascii
import calendar
import csv
import hmac
import logging
import mimetypes
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import mysql.connector
from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

import attendance_service
import backup
import config
import pdf_reports
from database.db_connection import database
from face_attendance import CameraSession, process_frame
from face_engine import get_engine
from web_student_registration import (RegistrationError, delete_student, has_face,
                                      import_students, register_new_student)

# Windows may not know these types, and browsers refuse a script sent with the wrong one.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("text/javascript", ".js")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD", ""),
    MAX_CONTENT_LENGTH=20 * 1024 * 1024,
    MAX_FORM_MEMORY_SIZE=20 * 1024 * 1024,
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_HTTPONLY=True,
)

camera_sessions = {}
camera_sessions_lock = threading.Lock()


def camera_session():
    key = session.setdefault("camera", secrets.token_hex(16))
    with camera_sessions_lock:
        now = time.time()
        for old in [k for k, v in camera_sessions.items() if now - v.last_seen > 3600]:
            del camera_sessions[old]
        state = camera_sessions.setdefault(key, CameraSession())
        state.last_seen = now
    return state


def parse_date(value, default=None):
    """Return (date, error). An empty value gives the default, or today."""
    default = default or date.today()
    if not value:
        return default, None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date(), None
    except ValueError:
        return default, "That date is not valid, so the default is shown."


def date_range():
    """The From and To dates of a report: the last 30 days unless chosen."""
    end, end_error = parse_date(request.args.get("to"))
    start, start_error = parse_date(request.args.get("from"), end - timedelta(days=29))
    error = end_error or start_error
    if start > end:
        start, end = end, start
    return start, end, error


@app.template_filter("clock")
def clock(value, status):
    """Arrival time as HH:MM. Absent and excused students never arrived."""
    if value is None or status not in config.ATTENDED:
        return "--"
    minutes = int(value.total_seconds()) // 60
    return f"{minutes // 60:02}:{minutes % 60:02}"


# What the door screen may reach until the password is typed again.
KIOSK_PAGES = {"kiosk", "exit_kiosk", "process_camera_frame", "stop_attendance", "live_status",
               "login", "logout"}


@app.before_request
def allow_large_restore():
    if request.endpoint == "restore_backup" and session.get("admin"):
        request.max_content_length = 500 * 1024 * 1024


@app.before_request
def protect():
    if request.endpoint in ("static", None):
        return None
    if request.method == "POST":
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()) or not sent:
            abort(400, "Your page has expired. Reload it and try again.")
    if request.endpoint != "login" and not session.get("admin"):
        if request.is_json:
            return jsonify({"success": False, "message": "Please sign in again."}), 401
        return redirect(url_for("login"))
    if session.get("kiosk") and request.endpoint not in KIOSK_PAGES:
        return redirect(url_for("kiosk"))
    return None


@app.context_processor
def course_list():
    """For the course switcher in the sidebar."""
    if not session.get("admin"):
        return {}
    try:
        with database() as cursor:
            current = attendance_service.get_settings(cursor)["course_name"]
            return {"courses": attendance_service.courses(cursor), "current_course": current}
    except mysql.connector.Error:
        return {"courses": [], "current_course": ""}


@app.context_processor
def csrf():
    return {"csrf_token": session.setdefault("csrf", secrets.token_hex(16))}


@app.errorhandler(mysql.connector.Error)
def database_error(error):
    app.logger.error("Database error: %s", error)
    message = "The database is not available. Check that MySQL is running, then try again."
    if request.is_json:
        return jsonify({"success": False, "status": "SYSTEM_ERROR", "message": message}), 503
    return render_template("error.html", title="Database problem", message=message), 503


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def http_error(error):
    message = "Something went wrong." if error.code == 500 else error.description
    if request.is_json:
        return jsonify({"success": False, "status": "SYSTEM_ERROR", "message": message}), error.code
    return render_template("error.html", title=f"Error {error.code}", message=message), error.code


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        expected = app.config["ADMIN_PASSWORD"]
        given = request.form.get("password", "")
        if expected and hmac.compare_digest(given.encode(), expected.encode()):
            session.clear()
            session["admin"] = True
            return redirect(url_for("home"))
        time.sleep(1)     # slows down password guessing
        flash("Wrong password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def home():
    with database() as cursor:
        stats = attendance_service.dashboard(cursor)
    return render_template("index.html", stats=stats)


@app.route("/students")
def students():
    with database() as cursor:
        summaries, _ = attendance_service.overview(cursor)
    for student in summaries:
        student["has_face"] = has_face(student["registration_number"])
    return render_template("students.html", students=summaries)


@app.route("/students/<int:student_id>")
def student_profile(student_id):
    try:
        month = datetime.strptime(request.args.get("month", ""), "%Y-%m").date()
    except ValueError:
        month = date.today().replace(day=1)
    month = min(max(month, date(2000, 1, 1)), date(2100, 1, 1))
    with database() as cursor:
        summaries, _ = attendance_service.overview(cursor)
        student = next((s for s in summaries if s["id"] == student_id), None)
        if not student:
            abort(404, "That student does not exist.")
        history = [row for row in attendance_service.records(cursor) if row[0] == student_id]
    student["has_face"] = has_face(student["registration_number"])
    statuses = {row[3]: row[5] for row in history}
    weeks = [[(day, statuses.get(day)) if day.month == month.month else None for day in week]
             for week in calendar.Calendar().monthdatescalendar(month.year, month.month)]
    return render_template(
        "student.html", student=student, history=history[:60], weeks=weeks, month=month,
        previous=(month - timedelta(days=1)).strftime("%Y-%m"),
        following=(month + timedelta(days=32)).strftime("%Y-%m"),
        today=date.today(), statuses=config.STATUSES)


@app.route("/students/<int:student_id>/photo")
def student_photo(student_id):
    """One of the student's own registration photos, or the drawn avatar."""
    with database() as cursor:
        cursor.execute("SELECT registration_number FROM students WHERE id = %s", (student_id,))
        row = cursor.fetchone()
    folder = Path(config.DATASET_DIR) / row[0] if row else None
    photos = sorted(folder.glob("*.jpg")) if folder and folder.is_dir() else []
    response = send_file(photos[0] if photos else Path(app.static_folder) / "img" / "avatar.webp")
    response.headers["Cache-Control"] = "private, no-cache"
    return response


@app.route("/students/<int:student_id>/name", methods=["POST"])
def rename_student(student_id):
    name = " ".join(request.form.get("name", "").split())
    if not name or len(name) > 100:
        flash("Enter a name of up to 100 characters.", "error")
    else:
        with database() as cursor:
            cursor.execute("UPDATE students SET name = %s WHERE id = %s", (name, student_id))
        flash("Name saved.")
    return redirect(url_for("student_profile", student_id=student_id))


@app.route("/students/<int:student_id>/status", methods=["POST"])
def change_status(student_id):
    day, error = parse_date(request.form.get("date"))
    try:
        if error:
            raise ValueError("That date is not valid.")
        flash(attendance_service.set_status(student_id, day, request.form.get("status", "")))
    except ValueError as problem:
        flash(str(problem), "error")
    if request.form.get("back") == "home":
        return redirect(url_for("home"))
    return redirect(url_for("student_profile", student_id=student_id, month=day.strftime("%Y-%m")))


@app.route("/students/<int:student_id>/delete", methods=["POST"])
def remove_student(student_id):
    flash(delete_student(student_id))
    return redirect(url_for("students"))


@app.route("/register-student", methods=["GET", "POST"])
def register_student():
    if request.method == "GET":
        waiting = None
        with database() as cursor:     # a student imported from a list, who needs a face
            cursor.execute("SELECT name, registration_number FROM students WHERE id = %s",
                           (request.args.get("student", 0, type=int),))
            waiting = cursor.fetchone()
        return render_template("register_student.html", needed=config.IMAGES_NEEDED, waiting=waiting)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "message": "Invalid request."}), 400
    result = register_new_student(data.get("name"), data.get("registration_number"), data.get("images"))
    return jsonify(result), 200 if result["success"] else 422


@app.route("/live-attendance")
def live_attendance():
    return render_template("live_attendance.html")


@app.route("/process-frame", methods=["POST"])
def process_camera_frame():
    data = request.get_json(silent=True)
    try:
        frame = base64.b64decode(data["image"].split(",", 1)[1], validate=True)
    except (TypeError, KeyError, AttributeError, IndexError, binascii.Error, ValueError):
        abort(400, "Invalid camera frame.")
    state = camera_session()
    with state.lock:
        if time.time() - state.last_frame < 0.2:
            return jsonify({"status": "BUSY", "message": None})
        state.last_frame = time.time()
        return jsonify(process_frame(frame, state))


@app.route("/stop-attendance", methods=["POST"])
def stop_attendance():
    state = camera_session()
    with state.lock:
        state.reset()
        state.done = state.hold = None
    return jsonify({"status": "RESET"})


@app.route("/attendance-reports")
def attendance_reports():
    start, end, error = date_range()
    view = "summary" if request.args.get("view") == "summary" else "records"
    with database() as cursor:
        rows = attendance_service.records(cursor, start, end)
        summaries, _ = attendance_service.overview(cursor, start, end)
    return render_template("attendance_reports.html", records=rows, summaries=summaries, view=view,
                           start=start, end=end, today=date.today(), week=date.today() - timedelta(days=6),
                           month=date.today() - timedelta(days=29), error=error)


@app.route("/attendance-reports/export")
def export_attendance():
    everything = not (request.args.get("from") or request.args.get("to"))
    start, end, error = date_range()
    if error:
        abort(400, "That date is not valid.")
    if everything:
        start = end = None
    period = "all" if everything else f"{start}_to_{end}"
    with database() as cursor:
        if request.args.get("view") == "summary":
            name, body = f"summary_{period}.csv", attendance_service.summary_csv(
                attendance_service.overview(cursor, start, end)[0])
        else:
            name, body = f"attendance_{period}.csv", attendance_service.to_csv(
                attendance_service.records(cursor, start, end))
    return Response(body, mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.route("/absent-students", methods=["GET", "POST"])
def absent_students():
    if request.method == "POST":
        selected, error = parse_date(request.form.get("date"))
        if error:
            abort(400, "That date is not valid.")
        saved, reason = attendance_service.mark_absentees(selected)
        flash(reason or f"{saved} student(s) recorded as absent.")
        return redirect(url_for("absent_students", date=selected.isoformat()))
    selected, error = parse_date(request.args.get("date"))
    with database() as cursor:
        settings = attendance_service.get_settings(cursor)
        rows, reason = attendance_service.missing_students(cursor, selected)
        day_status = attendance_service.day_info(cursor, settings, selected)[1]
    return render_template("absent_students.html", students=rows, reason=reason, error=error,
                           selected_date=selected, day_status=day_status, course=settings["course_name"])


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        try:
            save_settings(request.form)
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("settings"))
        flash("Settings saved.")
        return redirect(url_for("settings"))
    with database() as cursor:
        current = attendance_service.get_settings(cursor)
        cursor.execute("SELECT school_date, day_status, course_id FROM school_days WHERE course_id IN (0, %s)"
                       " ORDER BY school_date DESC LIMIT 30",
                       (attendance_service.course_id(cursor, current),))
        school_days = cursor.fetchall()
    return render_template("settings.html", settings=current, school_days=school_days,
                           weekdays=config.WEEKDAYS)


def save_settings(form):
    days = form.getlist("lecture_days")
    end_time = form.get("lecture_end_time", "")
    grace = form.get("grace_period", "")
    course = " ".join(form.get("course_name", "").split())
    school_date = form.get("school_date", "")
    day_status = form.get("day_status", "")
    start_time = form.get("lecture_start_time", "")
    late_after = form.get("late_after", config.DEFAULT_SETTINGS["late_after"])
    minimum = form.get("min_attendance", config.DEFAULT_SETTINGS["min_attendance"])

    if not days or any(day not in config.WEEKDAYS for day in days):
        raise ValueError("Select at least one lecture day.")
    try:
        datetime.strptime(end_time, "%H:%M")
    except ValueError:
        raise ValueError("Enter the lecture ending time as HH:MM.") from None
    if not (grace.isascii() and grace.isdigit()) or int(grace) > 180:
        raise ValueError("Grace period must be a whole number from 0 to 180.")
    if start_time:
        try:
            datetime.strptime(start_time, "%H:%M")
        except ValueError:
            raise ValueError("Enter the lecture start time as HH:MM, or leave it empty.") from None
    for label, value, limit in (("Late after", late_after, 180), ("Minimum attendance", minimum, 100)):
        if not (value.isascii() and value.isdigit()) or int(value) > limit:
            raise ValueError(f"{label} must be a whole number from 0 to {limit}.")
    if not course or len(course) > 100:
        raise ValueError("Course name is required (at most 100 characters).")
    if school_date:
        if day_status not in ("Working", "Holiday"):
            raise ValueError("Choose Working or Holiday for the selected date.")
        try:
            school_date = datetime.strptime(school_date, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("The school date is not valid.") from None

    with database() as cursor:
        current = attendance_service.get_settings(cursor)
        number = attendance_service.course_id(cursor, current)
        if course != current["course_name"]:
            # Renaming keeps the same course id, so enrolments are not lost.
            cursor.execute("SELECT course_id FROM courses WHERE course_name = %s", (course,))
            other = cursor.fetchone()
            if other and other[0] != number:
                raise ValueError("Another course already has that name.")
            cursor.execute("UPDATE courses SET course_name = %s WHERE course_id = %s", (course, number))
        if school_date:
            only = number if form.get("this_course_only") else 0
            cursor.execute(
                """INSERT INTO school_days (school_date, day_status, course_id) VALUES (%s, %s, %s) AS new
                   ON DUPLICATE KEY UPDATE day_status = new.day_status""", (school_date, day_status, only))
            if not only:     # a date for every course replaces one saved for this course
                cursor.execute("DELETE FROM school_days WHERE school_date = %s AND course_id = %s",
                               (school_date, number))
        timetable = {"lecture_days": ",".join(days), "lecture_end_time": end_time,
                     "grace_period": str(int(grace)), "lecture_start_time": start_time,
                     "late_after": str(int(late_after)), "min_attendance": str(int(minimum))}
        cursor.execute(f"UPDATE courses SET {', '.join(f'{key} = %s' for key in timetable)} WHERE course_id = %s",
                       [*timetable.values(), number])
        cursor.execute("REPLACE INTO system_settings VALUES ('course_name', %s)", (course,))


# ---- courses -----------------------------------------------------------------
def _try(action, *args):
    """Run a change and show what it says, or why it was refused."""
    try:
        flash(action(*args))
        return True
    except (ValueError, backup.BackupError) as problem:
        flash(str(problem), "error")
        return False


@app.route("/courses")
def courses():
    with database() as cursor:
        current = attendance_service.get_settings(cursor)
        chosen = request.args.get("edit", type=int) or attendance_service.course_id(cursor, current)
        everyone = attendance_service.enrolment(cursor, chosen)
    return render_template("courses.html", chosen=chosen, everyone=everyone)


@app.route("/courses/add", methods=["POST"])
def add_course():
    _try(attendance_service.add_course, request.form.get("name", ""))
    return redirect(url_for("courses"))


@app.route("/courses/switch", methods=["POST"])
def switch_course():
    _try(attendance_service.switch_course, request.form.get("course", 0, type=int))
    with camera_sessions_lock:
        for state in camera_sessions.values():
            state.reset()
            state.done = state.hold = None
    return redirect(url_for("home"))


@app.route("/courses/<int:number>/delete", methods=["POST"])
def delete_course(number):
    _try(attendance_service.delete_course, number)
    return redirect(url_for("courses"))


@app.route("/courses/<int:number>/students", methods=["POST"])
def course_students(number):
    _try(attendance_service.set_enrolment, number, request.form.getlist("student", type=int))
    return redirect(url_for("courses", edit=number))


# ---- door screen and classroom ------------------------------------------------
@app.route("/live-status")
def live_status():
    with database() as cursor:
        stats = attendance_service.dashboard(cursor)
    return jsonify({
        "course": stats["course"], "present": stats["present"], "total": stats["total_students"],
        "students": [{"id": s["id"], "name": s["name"], "status": s["status"]} for s in stats["roster"]],
    })


@app.route("/kiosk", methods=["GET", "POST"])
def kiosk():
    if request.method == "POST":
        session["kiosk"] = True
        return redirect(url_for("kiosk"))
    if not session.get("kiosk"):
        return redirect(url_for("live_attendance"))
    return render_template("kiosk.html")


@app.route("/kiosk/exit", methods=["POST"])
def exit_kiosk():
    if hmac.compare_digest(request.form.get("password", "").encode(), app.config["ADMIN_PASSWORD"].encode()):
        session.pop("kiosk", None)
        return redirect(url_for("live_attendance"))
    time.sleep(1)
    flash("Wrong password.", "error")
    return redirect(url_for("kiosk"))


@app.route("/classroom")
def classroom():
    return render_template("classroom.html")


@app.route("/insights")
def insights():
    with database() as cursor:
        data = attendance_service.insights(cursor)
    return render_template("insights.html", data=data)


# ---- PDF, import and backup ----------------------------------------------------
def _download(body, name, mimetype):
    return Response(body, mimetype=mimetype, headers={"Content-Disposition": f"attachment; filename={name}"})


@app.route("/attendance-reports/pdf")
def report_pdf():
    start, end, error = date_range()
    if error:
        abort(400, "That date is not valid.")
    with database() as cursor:
        current = attendance_service.get_settings(cursor)
        summaries, _ = attendance_service.overview(cursor, start, end)
    body = pdf_reports.class_report(current["course_name"], f"{start:%d %b %Y} to {end:%d %b %Y}",
                                    summaries, current["min_attendance"])
    return _download(body, f"class_report_{start}_to_{end}.pdf", "application/pdf")


@app.route("/students/<int:student_id>/pdf")
def student_pdf(student_id):
    with database() as cursor:
        current = attendance_service.get_settings(cursor)
        summaries, _ = attendance_service.overview(cursor)
        student = next((s for s in summaries if s["id"] == student_id), None)
        if not student:
            abort(404, "That student does not exist.")
        history = [row for row in attendance_service.records(cursor) if row[0] == student_id]
    photos = sorted((Path(config.DATASET_DIR) / student["registration_number"]).glob("*.jpg"))
    body = pdf_reports.student_report(current["course_name"], student, history, photos[0] if photos else None)
    return _download(body, f"student_{student['registration_number']}.pdf", "application/pdf")


@app.route("/data")
def data():
    return render_template("data.html")


@app.route("/data/sample.csv")
def sample_csv():
    return _download("name,registration_number\nAyesha Khan,F2024001\nBilal Ahmed,F2024002\n", "students.csv", "text/csv")


@app.route("/data/import", methods=["POST"])
def import_list():
    file = request.files.get("file")
    content = file.read(1_000_001) if file else b""
    if not content or len(content) > 1_000_000:
        flash("Choose a CSV file smaller than 1 MB.", "error")
        return redirect(url_for("data"))
    try:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252")        # CSV saved by Excel on Windows
        added, joined, problems = import_students(text)
    except (UnicodeDecodeError, csv.Error):
        flash("That file is not a readable CSV file.", "error")
        return redirect(url_for("data"))
    except RegistrationError as problem:
        flash(str(problem), "error")
        return redirect(url_for("data"))
    flash(f"{added} student(s) added and {joined} existing student(s) joined this course.")
    if problems:
        more = f" And {len(problems) - 5} more." if len(problems) > 5 else ""
        flash(" ".join(problems[:5]) + more, "error")
    return redirect(url_for("students"))


@app.route("/data/backup", methods=["POST"])
def download_backup():
    return _download(backup.create(), f"attendease_backup_{date.today()}.zip", "application/zip")


@app.route("/data/restore", methods=["POST"])
def restore_backup():
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Choose a backup file.", "error")
    else:
        _try(backup.restore, file.stream)
    return redirect(url_for("data"))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if not app.config["ADMIN_PASSWORD"]:
        raise SystemExit("Set the ADMIN_PASSWORD environment variable first (see README).")
    get_engine().train()    # keeps the model in step with the database
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), threaded=True)
