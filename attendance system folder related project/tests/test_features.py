"""Courses, calculator, import, PDF, backup, kiosk, insights."""
import io
import json
import zipfile
from datetime import date, timedelta

import pytest

import attendance_service as service
import backup
import config
import web_student_registration as registration
from conftest import rows
from database.db_connection import database
from setup_database import setup_database


def post(admin, path, follow=True, **data):
    return admin.post(path, data={**data, "csrf_token": admin.csrf}, follow_redirects=follow,
                      content_type="multipart/form-data")


def text(response):
    return response.get_data(as_text=True)


def absences(student, count):
    for n in range(count):
        service.set_status(student, date(2026, 1, 1) + timedelta(days=n), "Absent")


def current_course():
    with database() as cursor:
        return service.course_id(cursor, service.get_settings(cursor))


# ---- calculator -------------------------------------------------------------
@pytest.mark.parametrize("attended, classes, minimum, words", [
    (6, 10, 75, "next 6 classes"), (2, 3, 75, "next 1 class "), (10, 10, 75, "Can miss 3 more classes"),
    (3, 4, 75, "Cannot miss"), (9, 10, 100, "Cannot get back"), (8, 8, 100, "Cannot miss")])
def test_advice(attended, classes, minimum, words):
    advice = service.advice(attended, classes, minimum)
    assert words in advice
    if advice.startswith("Attend"):          # the number really is the smallest that works
        need = int(advice.split("next ")[1].split()[0])
        assert (attended + need) * 100 >= minimum * (classes + need)
        assert (attended + need - 1) * 100 < minimum * (classes + need - 1)


def test_no_advice_without_classes_or_minimum():
    assert service.advice(0, 0, 75) is None and service.advice(1, 2, 0) is None


# ---- several courses ---------------------------------------------------------
def test_courses_are_separate(admin, add_student, working_today):
    student = add_student()
    first = current_course()
    service.mark_present("T1")
    assert "is now open" in text(post(admin, "/courses/add", name="Physics"))
    second = current_course()
    assert second != first
    assert service.mark_present("T1")[0] == "NOT_ENROLLED"
    post(admin, f"/courses/{second}/students", student=str(student))
    assert service.mark_present("T1")[0] == "ATTENDANCE_MARKED"
    assert rows("SELECT COUNT(*) FROM attendance")[0][0] == 2
    with database() as cursor:
        assert len(service.records(cursor)) == 1
    post(admin, "/courses/switch", course=str(first))
    post(admin, f"/courses/{second}/delete")
    assert rows("SELECT course_id FROM attendance") == [(first,)]
    assert len(rows("SELECT * FROM students")) == 1


def test_course_rules(admin):
    assert "already exists" in text(post(admin, "/courses/add", name="Machine Learning"))
    assert "up to 100" in text(post(admin, "/courses/add", name=" "))
    assert "Open another course" in text(post(admin, f"/courses/{current_course()}/delete"))


def test_deleting_a_course_that_is_not_there_keeps_holidays(admin):
    with database() as cursor:
        cursor.execute("INSERT INTO school_days (school_date, day_status) VALUES ('2026-01-07', 'Holiday')")
    assert "does not exist" in text(post(admin, "/courses/0/delete"))
    assert len(rows("SELECT * FROM school_days")) == 1


def test_each_course_keeps_its_timetable(admin):
    post(admin, "/courses/add", name="Physics")
    post(admin, "/settings", lecture_days=["Monday"], lecture_end_time="11:00", grace_period="0",
         course_name="Physics")
    with database() as cursor:
        assert service.get_settings(cursor)["lecture_days"] == "Monday"
        service_first = rows("SELECT course_id FROM courses WHERE course_name = 'Machine Learning'")[0][0]
    post(admin, "/courses/switch", course=str(service_first))
    with database() as cursor:
        assert service.get_settings(cursor)["lecture_days"] == "Tuesday,Friday"


def test_holiday_for_one_course(admin):
    first = current_course()
    post(admin, "/courses/add", name="Physics")
    post(admin, "/settings", lecture_days=["Tuesday"], lecture_end_time="11:00", grace_period="0",
         course_name="Physics", school_date="2026-12-29", day_status="Holiday", this_course_only="on")
    day = date(2026, 12, 29)
    with database() as cursor:
        assert not service.day_info(cursor, service.get_settings(cursor), day)[0]
    post(admin, "/courses/switch", course=str(first))
    with database() as cursor:
        assert service.day_info(cursor, service.get_settings(cursor), day)[0]


def test_database_from_the_old_version_is_upgraded(add_student):
    student = add_student()
    with database() as cursor:
        cursor.execute("ALTER TABLE attendance ADD UNIQUE KEY one_per_day (student_id, attendance_date),"
                       " DROP INDEX one_per_course_day, DROP COLUMN course_id")
        cursor.execute("ALTER TABLE school_days DROP PRIMARY KEY, DROP COLUMN course_id, ADD PRIMARY KEY (school_date)")
        cursor.execute("INSERT INTO attendance (student_id, attendance_date, attendance_time, status)"
                       " VALUES (%s, '2026-01-06', '09:00', 'Present')", (student,))
        cursor.execute("INSERT INTO school_days VALUES ('2026-01-07', 'Holiday')")
    setup_database()
    setup_database()
    assert rows("SELECT course_id FROM attendance") == [(current_course(),)]
    assert rows("SELECT course_id FROM school_days") == [(0,)]
    with database() as cursor:
        assert len(service.records(cursor)) == 1


# ---- import and capture later -----------------------------------------------
def upload(admin, content, name="class.csv"):
    return text(post(admin, "/data/import", file=(io.BytesIO(content), name)))


def test_import_a_class_list(admin):
    page = upload(admin, "name,registration_number\nAda,a1\nBob,A2\n"
                         "Bad,../x\n\n".encode())
    assert "2 student(s) added" in page and "Row 3" in page
    assert rows("SELECT registration_number FROM students ORDER BY 1") == [("A1",), ("A2",)]
    assert "no face yet" in page
    assert "0 student(s) added" in upload(admin, b"Ada,A1,\n")


def test_import_reads_excel_encoding(admin):
    assert "1 student(s) added" in upload(admin, "Jos\u00e9,J1\n".encode("cp1252"))


@pytest.mark.parametrize("content", [b"", b"x" * 1_000_001])
def test_import_refuses_bad_files(admin, content):
    assert "smaller than 1 MB" in upload(admin, content)


def test_face_can_be_captured_for_an_imported_student(monkeypatch, admin):
    import numpy as np
    from face_engine import Face
    upload(admin, b"Ada,A1\n")
    faces = [Face(200, yaw, np.eye(128, dtype=np.float32)[0]) for yaw in [0.0] * 10 + [0.3] * 10 + [-0.3] * 10]
    crops = [np.full((112, 112, 3), 90, np.uint8)] * 30
    monkeypatch.setattr(registration, "_read_faces", lambda images: (faces, crops))
    monkeypatch.setattr(registration.get_engine(), "known", lambda: (np.empty((0, 128)), np.array([])))
    assert registration.register_new_student("Ada", "A1", [])["success"]
    assert len(rows("SELECT * FROM students")) == 1 and registration.has_face("A1")
    assert "already registered" in registration.register_new_student("Ada", "A1", [])["message"]


# ---- PDF --------------------------------------------------------------------
def pdf_text(response):
    from pypdf import PdfReader
    assert response.status_code == 200 and response.mimetype == "application/pdf"
    return " ".join(page.extract_text() for page in PdfReader(io.BytesIO(response.data)).pages)


def test_pdf_reports(admin, add_student):
    student = add_student(name="Ada Lovelace")
    service.set_status(student, date.today(), "Present")
    sheet = pdf_text(admin.get("/attendance-reports/pdf"))
    assert "Ada Lovelace" in sheet and "100%" in sheet and "Machine Learning" in sheet
    single = pdf_text(admin.get(f"/students/{student}/pdf"))
    assert "Ada Lovelace" in single and "Teacher" in single


def test_pdf_with_nothing_and_with_many(admin, add_student):
    assert admin.get("/attendance-reports/pdf").status_code == 200
    for n in range(80):
        add_student(name=f"Student {n} " + "x" * 60, registration_number=f"N{n}")
    assert "Student 79" in pdf_text(admin.get("/attendance-reports/pdf"))


# ---- backup and restore -------------------------------------------------------
@pytest.fixture
def filled(add_student, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path)
    student = add_student(registration_number="B1")
    service.set_status(student, date.today(), "Late")
    folder = config.DATASET_DIR / "B1"
    folder.mkdir(parents=True)
    (folder / "face_1.jpg").write_bytes(b"photo")
    return tmp_path


def test_backup_and_restore(admin, filled):
    saved = post(admin, "/data/backup", follow=False).data
    with database() as cursor:
        cursor.execute("DELETE FROM attendance")
        cursor.execute("UPDATE students SET name = 'Changed'")
    (config.DATASET_DIR / "B1" / "face_1.jpg").unlink()
    page = text(post(admin, "/data/restore", file=(io.BytesIO(saved), "b.zip")))
    assert "Restored 1 students and 1 records" in page
    assert rows("SELECT name FROM students") == [("Test Student",)]
    assert rows("SELECT status FROM attendance") == [("Late",)]
    assert (config.DATASET_DIR / "B1" / "face_1.jpg").read_bytes() == b"photo"
    assert len(list(filled.glob("backup_before_restore_*.zip"))) == 1


def tampered(change):
    original = zipfile.ZipFile(io.BytesIO(backup.create()))
    data = json.loads(original.read("data.json"))
    changed = change(data)
    extra = changed if isinstance(changed, dict) and "version" not in changed else {}
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("data.json", json.dumps(data))
        for name, content in extra.items():
            archive.writestr(name, content)
    output.seek(0)
    return output


@pytest.mark.parametrize("change", [
    lambda d: {"../evil.txt": "x"},
    lambda d: {"photos/../../face_1.jpg": "x"},
    lambda d: {"photos/B1/script.py": "x"},
    lambda d: d.update(version=99),
    lambda d: d["tables"].pop("students") and None,
    lambda d: d["tables"]["students"].append([1]),
    lambda d: d["tables"]["attendance"].append([99, 12345, 1, "2026-01-01", "9:00:00", "Present", "Face"]),
])
def test_a_bad_backup_changes_nothing(filled, change):
    with pytest.raises(backup.BackupError):
        backup.restore(tampered(change))
    assert rows("SELECT name FROM students") == [("Test Student",)]
    assert (config.DATASET_DIR / "B1" / "face_1.jpg").exists()


def test_restore_of_something_else(admin):
    assert "not an AttendEase backup" in text(post(admin, "/data/restore", file=(io.BytesIO(b"hello"), "x.zip")))


# ---- kiosk --------------------------------------------------------------------
def test_kiosk_locks_the_rest_of_the_app(admin):
    assert "Leave kiosk mode" in text(post(admin, "/kiosk"))
    for path in ("/", "/students", "/data", "/settings", "/classroom", "/attendance-reports/export"):
        assert admin.get(path).headers["Location"].endswith("/kiosk"), path
    assert post(admin, "/data/backup", follow=False).headers["Location"].endswith("/kiosk")
    assert admin.get("/live-status").status_code == 200
    assert "Wrong password" in text(post(admin, "/kiosk/exit", password="guess"))
    assert admin.get("/").status_code == 302
    post(admin, "/kiosk/exit", password="test-password")
    assert admin.get("/").status_code == 200


def test_kiosk_page_needs_to_be_switched_on(admin, client):
    assert admin.get("/kiosk").headers["Location"].endswith("/live-attendance")


def test_live_status(admin, add_student, working_today):
    add_student()
    service.mark_present("T1")
    data = admin.get("/live-status").get_json()
    assert (data["present"], data["total"], data["students"][0]["status"]) == (1, 1, "Present")


def test_live_status_needs_sign_in(client):
    assert client.get("/live-status").status_code == 302


# ---- insights -------------------------------------------------------------------
def test_insights(add_student):
    keen, away = add_student("Keen", "K1"), add_student("Away", "A1")
    days = [date(2026, 1, 6), date(2026, 1, 9), date(2026, 1, 13)]      # Tue, Fri, Tue
    for day, status in zip(days, ("Present", "Excused", "Late")):
        service.set_status(keen, day, status)
    service.set_status(away, days[0], "Present")
    with database() as cursor:
        data = service.insights(cursor)
    assert [(w["name"], w["percent"]) for w in data["weekdays"]] == [("Tuesday", 75), ("Friday", 0)]
    assert [(s["name"], s["run"]) for s in data["missing"]] == [("Away", 2)]
    assert [(s["name"], s["run"]) for s in data["streaks"]] == [("Keen", 2), ("Away", 1)]


# ---- pages ----------------------------------------------------------------------
def test_new_pages_empty_and_filled(admin, add_student):
    paths = ["/courses", "/insights", "/classroom", "/absent-students", "/data", "/data/sample.csv"]
    for path in paths:
        assert admin.get(path).status_code == 200, path
    absences(add_student(), 3)
    for path in paths:
        assert admin.get(path).status_code == 200, path


def test_register_page_is_filled_in_for_an_imported_student(admin, add_student):
    student = add_student(name="Waiting One", registration_number="W1")
    page = text(admin.get(f"/register-student?student={student}"))
    assert 'value="Waiting One"' in page and 'value="W1"' in page

def test_a_backup_that_still_has_email_addresses_loads(filled):
    old = tampered(lambda d: (d["tables"]["students"][0].append("old@example.com"),
                              d["tables"].update(email_log=[[1, 1, "2026-01-01"]])) and None)
    backup.restore(old)
    assert rows("SELECT name FROM students") == [("Test Student",)]


def test_the_removed_email_pages_are_gone(admin):
    assert admin.get("/warnings").status_code == 404
    assert "Warnings" not in text(admin.get("/"))
