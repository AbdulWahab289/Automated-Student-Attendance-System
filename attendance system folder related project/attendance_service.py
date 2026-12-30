"""Attendance rules shared by the web pages and the command line scripts."""
import csv
import io
from datetime import date, datetime, timedelta

import mysql.connector

import config
from database.db_connection import database


def get_settings(cursor):
    """The app settings, with the timetable of the open course."""
    cursor.execute("SELECT setting_name, setting_value FROM system_settings")
    settings = {**config.DEFAULT_SETTINGS, **dict(cursor.fetchall())}
    cursor.execute(f"SELECT {', '.join(config.COURSE_FIELDS)} FROM courses WHERE course_name = %s",
                   (settings["course_name"],))
    row = cursor.fetchone()
    if row:
        settings.update({k: v for k, v in zip(config.COURSE_FIELDS, row) if v is not None})
    return settings


def course_id(cursor, settings):
    cursor.execute("SELECT course_id FROM courses WHERE course_name = %s", (settings["course_name"],))
    row = cursor.fetchone()
    return row[0] if row else None


def day_info(cursor, settings, day):
    """(is_class_day, description). A date saved in Settings overrides the weekly schedule."""
    cursor.execute("""SELECT day_status FROM school_days WHERE school_date = %s AND course_id IN (0, %s)
                      ORDER BY course_id DESC LIMIT 1""", (day, course_id(cursor, settings)))
    row = cursor.fetchone()
    if row:
        return row[0] == "Working", row[0]
    if day.strftime("%A") in settings["lecture_days"].split(","):
        return True, "Lecture day"
    return False, "Not a lecture day"


def arrival_status(settings, now):
    """"Late" once the allowed minutes after the lecture start have passed."""
    if not settings["lecture_start_time"]:
        return "Present"
    begins = datetime.combine(now.date(), datetime.strptime(settings["lecture_start_time"], "%H:%M").time())
    return "Late" if now > begins + timedelta(minutes=int(settings["late_after"])) else "Present"


def lecture_closes(settings, day):
    end = datetime.strptime(settings["lecture_end_time"], "%H:%M").time()
    return datetime.combine(day, end) + timedelta(minutes=int(settings["grace_period"]))


BLOCKING = {"Present": "ALREADY_MARKED", "Late": "ALREADY_MARKED",
            "Absent": "MARKED_ABSENT", "Excused": "MARKED_EXCUSED"}


def check_student(cursor, registration_number, now):
    """Why this student cannot be marked now, as (status, student_id, name)."""
    settings = get_settings(cursor)
    cursor.execute(
        """SELECT s.id, s.name FROM students s
           JOIN course_enrollments e ON e.student_id = s.id
           WHERE s.registration_number = %s AND e.course_id = %s""",
        (registration_number, course_id(cursor, settings)),
    )
    student = cursor.fetchone()
    if not student:
        return "NOT_ENROLLED", None, None
    cursor.execute(
        "SELECT status FROM attendance WHERE student_id = %s AND attendance_date = %s AND course_id = %s",
        (student[0], now.date(), course_id(cursor, settings)),
    )
    record = cursor.fetchone()
    if record:
        return BLOCKING.get(record[0], "ALREADY_MARKED"), *student
    if not day_info(cursor, settings, now.date())[0]:
        return "NO_CLASS_TODAY", *student
    return None, *student


def precheck(registration_number):
    with database() as cursor:
        status, _, name = check_student(cursor, registration_number, datetime.now())
    return status, name


def mark_present(registration_number):
    """Save an arrival from the camera, as Present or Late."""
    now = datetime.now()
    try:
        with database() as cursor:
            status, student_id, name = check_student(cursor, registration_number, now)
            if status:
                return status, name
            settings = get_settings(cursor)
            arrival = arrival_status(settings, now)
            cursor.execute(
                """INSERT INTO attendance (student_id, course_id, attendance_date, attendance_time, status, source)
                   VALUES (%s, %s, %s, %s, %s, 'Face')""",
                (student_id, course_id(cursor, settings), now.date(), now.time().replace(microsecond=0), arrival),
            )
    except mysql.connector.IntegrityError:
        return "ALREADY_MARKED", name
    return ("MARKED_LATE" if arrival == "Late" else "ATTENDANCE_MARKED"), name


def set_status(student_id, day, status):
    """A teacher's correction. An empty status removes the record. Returns a message."""
    now = datetime.now()
    if day > now.date():
        raise ValueError("Attendance cannot be recorded for a future date.")
    if status and status not in config.STATUSES:
        raise ValueError("Choose Present, Late, Absent or Excused.")
    with database() as cursor:
        cursor.execute("SELECT name FROM students WHERE id = %s", (student_id,))
        student = cursor.fetchone()
        if not student:
            raise ValueError("Student not found.")
        course = course_id(cursor, get_settings(cursor))
        if not status:
            cursor.execute("DELETE FROM attendance WHERE student_id = %s AND attendance_date = %s AND course_id = %s",
                           (student_id, day, course))
            return f"Record removed for {student[0]} on {day}."
        cursor.execute(
            """INSERT INTO attendance (student_id, course_id, attendance_date, attendance_time, status, source)
               VALUES (%s, %s, %s, %s, %s, 'Manual') AS new
               ON DUPLICATE KEY UPDATE status = new.status, source = 'Manual'""",
            (student_id, course, day, now.time().replace(microsecond=0), status),
        )
    return f"{student[0]} marked {status.lower()} on {day}."


def missing_students(cursor, day, now=None):
    """(rows, reason). rows is empty and reason explains why when absence cannot be decided yet."""
    now = now or datetime.now()
    settings = get_settings(cursor)
    if day > now.date():
        return [], "This date is in the future."
    is_class, description = day_info(cursor, settings, day)
    if not is_class:
        return [], f"No class on this date ({description})."
    closes = lecture_closes(settings, day)
    if now < closes:
        return [], f"The lecture and grace period end at {closes:%H:%M}."
    cursor.execute(
        """SELECT s.id, s.name, s.registration_number
           FROM course_enrollments e JOIN students s ON s.id = e.student_id
           WHERE e.course_id = %s
             AND (s.registered_on IS NULL OR s.registered_on <= %s)
             AND NOT EXISTS (SELECT 1 FROM attendance a
                             WHERE a.student_id = s.id AND a.attendance_date = %s AND a.course_id = e.course_id)
           ORDER BY s.name""",
        (course_id(cursor, settings), day, day),
    )
    return cursor.fetchall(), None


def mark_absentees(day):
    """Save Absent rows. Returns (number_saved, reason_if_not_allowed)."""
    now = datetime.now()
    with database() as cursor:
        rows, reason = missing_students(cursor, day, now)
        course = course_id(cursor, get_settings(cursor))
        for student_id, _, _ in rows:
            cursor.execute(
                """INSERT IGNORE INTO attendance (student_id, course_id, attendance_date, attendance_time, status, source)
                   VALUES (%s, %s, %s, %s, 'Absent', 'Manual')""",
                (student_id, course, day, now.time().replace(microsecond=0)),
            )
    return len(rows), reason


def records(cursor, start=None, end=None):
    query = """SELECT s.id, s.name, s.registration_number,
                      a.attendance_date, a.attendance_time, a.status, a.source
               FROM attendance a JOIN students s ON s.id = a.student_id"""
    where, args = ["a.course_id = %s"], [course_id(cursor, get_settings(cursor))]
    if start:
        where.append("a.attendance_date >= %s")
        args.append(start)
    if end:
        where.append("a.attendance_date <= %s")
        args.append(end)
    query += " WHERE " + " AND ".join(where)
    cursor.execute(query + " ORDER BY a.attendance_date DESC, a.attendance_time", args)
    return cursor.fetchall()


def _safe_cell(value):
    """Stop spreadsheet programs from running a name as a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def _csv(header, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_safe_cell(value) for value in row])
    return "\ufeff" + output.getvalue()


def to_csv(rows):
    return _csv(["Student Name", "Registration Number", "Date", "Time", "Status", "Recorded By"],
                [row[1:] for row in rows])


def summary_csv(summaries):
    return _csv(["Student Name", "Registration Number", "Classes", "Present", "Late",
                 "Absent", "Excused", "Attendance %"],
                [[s["name"], s["registration_number"], s["classes"], s["Present"], s["Late"],
                  s["Absent"], s["Excused"], s["percent"]] for s in summaries])


# ---- summaries ---------------------------------------------------------------
def advice(attended, classes, minimum):
    """What the student needs to do about the minimum attendance, in one sentence."""
    if not classes or not minimum:
        return None
    if attended * 100 >= minimum * classes:
        spare = attended * 100 // minimum - classes
        if not spare:
            return f"Cannot miss the next class without going below {minimum}%."
        return f"Can miss {spare} more class{'es' if spare > 1 else ''} and stay at {minimum}% or higher."
    if minimum >= 100:
        return "Cannot get back to 100% attendance."
    needed = -((attended * 100 - minimum * classes) // (100 - minimum))
    return f"Attend the next {needed} class{'es' if needed > 1 else ''} to get back to {minimum}%."

def overview(cursor, start=None, end=None, now=None):
    """Per-student totals and per-class totals for the current course.

    A class is any date on which someone has a record. A student without a record
    on a class day counts as absent, except today while the lecture is still open.
    """
    now = now or datetime.now()
    settings = get_settings(cursor)
    cursor.execute(
        """SELECT s.id, s.name, s.registration_number, s.registered_on
           FROM course_enrollments e JOIN students s ON s.id = e.student_id
           WHERE e.course_id = %s ORDER BY s.name""",
        (course_id(cursor, settings),),
    )
    students = cursor.fetchall()
    enrolled = {row[0] for row in students}
    found = {}
    for student_id, _, _, day, _, status, _ in records(cursor, start, end):
        if student_id in enrolled:
            found.setdefault(day, {})[student_id] = status

    today_open = now < lecture_closes(settings, now.date())
    days = {day: {"date": day, "attended": 0, "total": 0} for day in sorted(found)}
    summaries = []
    for student_id, name, number, registered in students:
        counts = dict.fromkeys(config.STATUSES, 0)
        timeline = []
        for day in days:
            status = found[day].get(student_id)
            if status is None:
                if registered and day < registered or day == now.date() and today_open:
                    continue
                status = "Absent"
            timeline.append((day, status))
            counts[status] = counts.get(status, 0) + 1
            if status != "Excused":
                days[day]["total"] += 1
                days[day]["attended"] += status in config.ATTENDED
        attended = counts["Present"] + counts["Late"]
        classes = attended + counts["Absent"]
        # Rounded down, so a student shown at the minimum really has reached it.
        percent = attended * 100 // classes if classes else None
        minimum = int(settings["min_attendance"])
        summaries.append({
            "id": student_id, "name": name, "registration_number": number,
            "registered_on": registered, "classes": classes, "percent": percent, **counts,
            "at_risk": percent is not None and percent < minimum,
            "advice": advice(attended, classes, minimum), "timeline": timeline,
        })
    for day in days.values():
        day["percent"] = round(day["attended"] * 100 / day["total"]) if day["total"] else 0
    return summaries, list(days.values())


def dashboard(cursor):
    settings = get_settings(cursor)
    today = date.today()
    summaries, days = overview(cursor)
    is_class, description = day_info(cursor, settings, today)
    todays = {row[0]: row for row in records(cursor, today, today)}
    roster = []
    for student in summaries:
        record = todays.get(student["id"])
        roster.append({**student, "status": record[5] if record else None,
                       "time": record[4] if record else None})
    total = len(roster)
    attended = sum(r["status"] in config.ATTENDED for r in roster)
    return {
        "course": settings["course_name"], "today": today, "day_status": description,
        "is_class": is_class, "total_students": total, "present": attended,
        "late": sum(r["status"] == "Late" for r in roster),
        "waiting": sum(r["status"] is None for r in roster) if is_class else 0,
        "percent": round(attended * 100 / total) if is_class and total else None,
        "roster": roster, "trend": days[-12:], "minimum": int(settings["min_attendance"]),
        "at_risk": sorted((s for s in summaries if s["at_risk"]), key=lambda s: s["percent"])[:6],
    }


def insights(cursor):
    """Patterns over the whole course: weekdays, absence runs and attendance streaks."""
    summaries, days = overview(cursor)
    weekdays = []
    for index, name in enumerate(config.WEEKDAYS):
        chosen = [d for d in days if d["date"].weekday() == index]
        total = sum(d["total"] for d in chosen)
        if total:
            attended = sum(d["attended"] for d in chosen)
            weekdays.append({"name": name, "classes": len(chosen), "percent": attended * 100 // total})
    missing, streaks = [], []
    for student in summaries:
        best = run = absent = 0
        for _, status in student["timeline"]:
            if status in config.ATTENDED:
                run, absent = run + 1, 0
            elif status == "Absent":
                run, absent = 0, absent + 1
            best = max(best, run)          # an excused class neither breaks nor extends a run
        if absent >= 2:
            missing.append({**student, "run": absent})
        if best:
            streaks.append({**student, "run": best, "current": run})
    totals = {status: sum(s[status] for s in summaries) for status in config.STATUSES}
    return {
        "weekdays": weekdays, "classes": len(days), "totals": totals,
        "missing": sorted(missing, key=lambda s: -s["run"]),
        "streaks": sorted(streaks, key=lambda s: (-s["run"], s["name"]))[:5],
        "average": sum(d["percent"] for d in days) // len(days) if days else None,
    }


# ---- courses -----------------------------------------------------------------
def courses(cursor):
    cursor.execute("""SELECT c.course_id, c.course_name, COUNT(e.student_id)
                      FROM courses c LEFT JOIN course_enrollments e ON e.course_id = c.course_id
                      GROUP BY c.course_id, c.course_name ORDER BY c.course_name""")
    return [{"id": i, "name": n, "students": count} for i, n, count in cursor.fetchall()]


def add_course(name):
    """Create a course with the timetable of the open one, and open it."""
    name = " ".join(name.split())
    if not name or len(name) > 100:
        raise ValueError("Enter a course name of up to 100 characters.")
    with database() as cursor:
        settings = get_settings(cursor)
        cursor.execute("SELECT 1 FROM courses WHERE course_name = %s", (name,))
        if cursor.fetchone():
            raise ValueError("A course with that name already exists.")
        cursor.execute(
            f"INSERT INTO courses (course_name, {', '.join(config.COURSE_FIELDS)}) VALUES (%s{', %s' * len(config.COURSE_FIELDS)})",
            [name, *(settings[field] for field in config.COURSE_FIELDS)])
        _open(cursor, name)
    return f"{name} is now open. Set its timetable in Settings and add its students."


def _open(cursor, name):
    cursor.execute("REPLACE INTO system_settings VALUES ('course_name', %s)", (name,))


def switch_course(number):
    with database() as cursor:
        cursor.execute("SELECT course_name FROM courses WHERE course_id = %s", (number,))
        row = cursor.fetchone()
        if not row:
            raise ValueError("That course does not exist.")
        _open(cursor, row[0])
    return f"Now showing {row[0]}."


def delete_course(number):
    with database() as cursor:
        if number == course_id(cursor, get_settings(cursor)):
            raise ValueError("Open another course before deleting this one.")
        cursor.execute("SELECT 1 FROM courses WHERE course_id = %s", (number,))
        if not cursor.fetchone():          # 0 would match the holidays kept for every course
            raise ValueError("That course does not exist.")
        for table in ("attendance", "course_enrollments", "school_days", "courses"):
            cursor.execute(f"DELETE FROM {table} WHERE course_id = %s", (number,))
    return "Course and its attendance records deleted. Students were kept."


def enrolment(cursor, number):
    """Every student, with whether they belong to this course."""
    cursor.execute("""SELECT s.id, s.name, s.registration_number, e.student_id IS NOT NULL
                      FROM students s LEFT JOIN course_enrollments e
                        ON e.student_id = s.id AND e.course_id = %s ORDER BY s.name""", (number,))
    return cursor.fetchall()


def set_enrolment(number, student_ids):
    """Attendance already recorded is kept when a student is taken off a course."""
    with database() as cursor:
        cursor.execute("SELECT 1 FROM courses WHERE course_id = %s", (number,))
        if not cursor.fetchone():
            raise ValueError("That course does not exist.")
        cursor.execute("DELETE FROM course_enrollments WHERE course_id = %s", (number,))
        for student in set(student_ids):
            cursor.execute("INSERT INTO course_enrollments SELECT id, %s FROM students WHERE id = %s",
                           (number, student))
    return "Course list saved."
