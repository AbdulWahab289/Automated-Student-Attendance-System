import pytest

from conftest import rows

PAGES = ["/", "/students", "/register-student", "/live-attendance", "/attendance-reports",
         "/absent-students", "/settings", "/attendance-reports/export"]
SETTINGS = {"lecture_days": ["Monday"], "lecture_end_time": "09:15", "grace_period": "5",
            "course_name": "Machine Learning", "school_date": "", "day_status": "Working"}


def save(admin, **changes):
    return admin.post("/settings", data={**SETTINGS, **changes, "csrf_token": admin.csrf},
                      follow_redirects=True).get_data(as_text=True)


@pytest.mark.parametrize("path", PAGES)
def test_pages_need_sign_in(client, path):
    assert client.get(path).headers["Location"].endswith("/login")


@pytest.mark.parametrize("path", PAGES)
def test_pages_work_with_an_empty_database(admin, path):
    assert admin.get(path).status_code == 200


def test_wrong_password(client):
    client.get("/login")
    with client.session_transaction() as session:
        token = session["csrf"]
    page = client.post("/login", data={"password": "nope", "csrf_token": token}).get_data(as_text=True)
    assert "Wrong password" in page


@pytest.mark.parametrize("path", ["/settings", "/login", "/process-frame", "/register-student",
                                  "/students/1/delete", "/absent-students", "/logout"])
def test_post_without_token_is_refused(admin, path):
    assert admin.post(path, data={}).status_code == 400


@pytest.mark.parametrize("path", ["/attendance-reports?from=abc", "/absent-students?date=2026-13-40"])
def test_bad_date_is_explained(admin, path):
    assert "not valid" in admin.get(path).get_data(as_text=True)


@pytest.mark.parametrize("body", [{}, {"image": 5}, {"image": "abc"}, {"image": "x,@@"}, []])
def test_bad_camera_frame(admin, body):
    assert admin.post("/process-frame", json=body, headers={"X-CSRF-Token": admin.csrf}).status_code == 400


def test_register_with_null_name(admin):
    response = admin.post("/register-student", json={"name": None}, headers={"X-CSRF-Token": admin.csrf})
    assert response.status_code == 422


@pytest.mark.parametrize("changes, message", [
    ({"lecture_days": []}, "at least one"), ({"lecture_end_time": "25:99"}, "HH:MM"),
    ({"grace_period": "-1"}, "0 to 180"), ({"grace_period": "²"}, "0 to 180"),
    ({"course_name": "x" * 300}, "at most 100"), ({"school_date": "nope"}, "not valid")])
def test_bad_settings(admin, changes, message):
    assert message in save(admin, **changes)


def test_renaming_the_course_keeps_students(admin, add_student, working_today):
    import attendance_service as service
    add_student()
    assert "Settings saved" in save(admin, course_name="ML Section V3")
    assert service.mark_present("T1")[0] == "ATTENDANCE_MARKED"
    assert rows("SELECT course_name FROM courses") == [("ML Section V3",)]


def test_names_are_escaped(admin, add_student):
    add_student(name="<script>alert(1)</script>")
    assert "<script>alert" not in admin.get("/students").get_data(as_text=True)


def test_database_down_shows_a_message(admin, monkeypatch):
    monkeypatch.setenv("MYSQL_PORT", "1")
    response = admin.get("/")
    assert response.status_code == 503
    assert "database is not available" in response.get_data(as_text=True)


def test_new_pages_with_data(admin, add_student):
    import attendance_service as service
    from datetime import date
    student = add_student(name="Ada Lovelace")
    service.set_status(student, date.today(), "Present")
    for path in ("/", f"/students/{student}", f"/students/{student}?month=2026-01", f"/students/{student}?month=junk",
                 "/attendance-reports?view=summary", "/attendance-reports/export?view=summary"):
        response = admin.get(path)
        assert response.status_code == 200, path
        assert "Ada Lovelace" in response.get_data(as_text=True), path


@pytest.mark.parametrize("month", ["0001-01", "9999-12"])
def test_extreme_months_do_not_crash(admin, add_student, month):
    assert admin.get(f"/students/{add_student()}?month={month}").status_code == 200


def test_unknown_student_page(admin):
    assert admin.get("/students/999").status_code == 404


def test_correct_and_rename_from_the_pages(admin, add_student):
    from datetime import date
    student = add_student()
    post = lambda path, **data: admin.post(path, data={**data, "csrf_token": admin.csrf}, follow_redirects=True).get_data(as_text=True)
    assert "marked late" in post(f"/students/{student}/status", date=date.today().isoformat(), status="Late")
    assert "future date" in post(f"/students/{student}/status", date="2099-01-01", status="Late")
    assert "Name saved" in post(f"/students/{student}/name", name="New Name")
    assert rows("SELECT name FROM students") == [("New Name",)]
    assert "up to 100" in post(f"/students/{student}/name", name=" ")


@pytest.mark.parametrize("changes, message", [
    ({"lecture_start_time": "9am"}, "start time"), ({"late_after": "500"}, "Late after"),
    ({"min_attendance": "101"}, "Minimum attendance")])
def test_bad_new_settings(admin, changes, message):
    assert message in save(admin, **changes)


def test_student_photo(admin, client, add_student, tmp_path):
    from pathlib import Path
    import config
    student = add_student(registration_number="PHOTO-1")
    fallback = admin.get(f"/students/{student}/photo")
    assert fallback.status_code == 200 and fallback.mimetype == "image/webp"
    folder = Path(config.DATASET_DIR) / "PHOTO-1"
    folder.mkdir(parents=True)
    (folder / "1.jpg").write_bytes(b"jpeg-bytes")
    assert admin.get(f"/students/{student}/photo").data == b"jpeg-bytes"


def test_student_photo_needs_sign_in(client, add_student):
    assert client.get(f"/students/{add_student()}/photo").status_code == 302
