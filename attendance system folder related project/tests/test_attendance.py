from datetime import date, datetime, timedelta

import numpy as np
import pytest

import attendance_service as service
import face_attendance
import web_student_registration as registration
from conftest import rows
from database.db_connection import database
from face_engine import Face, Match


def vector(index):
    v = np.zeros(128, np.float32)
    v[index] = 1
    return v


def holiday():
    with database() as cursor:
        cursor.execute("REPLACE INTO school_days (school_date, day_status) VALUES (%s, 'Holiday')", (date.today(),))


# ---- attendance rules ------------------------------------------------------
def test_marks_once_per_day(working_today, add_student):
    add_student()
    assert service.mark_present("T1") == ("ATTENDANCE_MARKED", "Test Student")
    assert service.mark_present("T1") == ("ALREADY_MARKED", "Test Student")
    assert len(rows("SELECT * FROM attendance")) == 1


def test_holiday_refuses_attendance(add_student):
    add_student()
    holiday()
    assert service.mark_present("T1")[0] == "NO_CLASS_TODAY"
    assert rows("SELECT * FROM attendance") == []


def test_unknown_registration_number_is_not_enrolled(working_today):
    assert service.mark_present("NOBODY")[0] == "NOT_ENROLLED"


def test_weekly_schedule_and_override(add_student):
    with database() as cursor:
        settings = service.get_settings(cursor)
        assert service.day_info(cursor, settings, date(2026, 12, 29))[0]      # Tuesday
        assert not service.day_info(cursor, settings, date(2026, 12, 28))[0]  # Monday
        cursor.execute("INSERT INTO school_days (school_date, day_status) VALUES ('2026-12-28', 'Working')")
        assert service.day_info(cursor, settings, date(2026, 12, 28))[0]


def test_absentees_saved_only_after_grace_period(working_today, add_student):
    add_student()
    today = date.today()
    with database() as cursor:
        _, reason = service.missing_students(cursor, today, datetime.combine(today, datetime.min.time()))
        assert "grace" in reason
        late = datetime.combine(today, datetime.max.time())
        assert len(service.missing_students(cursor, today, late)[0]) == 1
        assert service.missing_students(cursor, today + timedelta(days=1))[1]


def test_past_date_ignores_students_registered_later(add_student):
    add_student(registered_on=date.today())
    with database() as cursor:
        cursor.execute("INSERT INTO school_days (school_date, day_status) VALUES ('2020-01-07', 'Working')")
    assert service.mark_absentees(date(2020, 1, 7)) == (0, None)


def test_mark_absentees(add_student):
    add_student()
    with database() as cursor:
        cursor.execute("INSERT INTO school_days (school_date, day_status) VALUES ('2020-01-07', 'Working')")
    assert service.mark_absentees(date(2020, 1, 7)) == (1, None)
    assert rows("SELECT status FROM attendance") == [("Absent",)]
    assert service.mark_absentees(date(2020, 1, 7)) == (0, None)


def test_csv_blocks_spreadsheet_formulas():
    text = service.to_csv([(1, "=HYPERLINK(1)", "T1", date.today(), "09:00", "Present")])
    assert "'=HYPERLINK(1)" in text


# ---- live attendance with a scripted camera --------------------------------
class FakeEngine:
    """Each 'frame' is set directly by the test."""
    def __init__(self):
        self.count, self.width, self.yaw, self.label = 1, 200, 0.0, "T1"

    def faces(self, frame):
        return [np.array([0, 0, self.width, self.width])] * self.count

    def describe(self, frame, detection):
        return Face(self.width, self.yaw, vector(0)), None

    def classify(self, feature):
        return Match(self.label, self.label, 0.5 if self.label else 1.4)


@pytest.fixture
def camera(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(face_attendance, "get_engine", lambda: engine)
    monkeypatch.setattr(face_attendance, "decode_image", lambda data: np.zeros((1, 1, 3)))
    state, clock = face_attendance.CameraSession(), [1000.0]

    def send():
        clock[0] += 0.4
        return face_attendance.process_frame(b"x", state, now=clock[0])["status"]

    engine.send, engine.clock = send, clock
    return engine


def verify(camera):
    statuses = [camera.send() for _ in range(5)]
    assert statuses[:4] == ["VERIFYING"] * 4
    return statuses[4]


def turn(camera, status):
    camera.yaw = 0.3 if status == "TURN_LEFT" else -0.3


def test_still_photo_is_never_marked(working_today, add_student, camera):
    add_student()
    assert verify(camera).startswith("TURN_")
    seen = {camera.send() for _ in range(80)}       # longer than the challenge time
    assert "ATTENDANCE_MARKED" not in seen
    assert rows("SELECT * FROM attendance") == []


def test_wrong_direction_is_not_enough(working_today, add_student, camera):
    add_student()
    status = verify(camera)
    camera.yaw = -0.3 if status == "TURN_LEFT" else 0.3
    assert camera.send() == status


def test_turning_the_head_marks_attendance(working_today, add_student, camera):
    add_student()
    turn(camera, verify(camera))
    assert camera.send() == "ATTENDANCE_MARKED"
    camera.yaw = 0.0
    assert camera.send() == "ATTENDANCE_MARKED"      # stays readable for a few seconds
    for _ in range(12):
        last = camera.send()
    assert last == "ALREADY_MARKED"


def test_removed_row_is_not_reported_as_marked(working_today, add_student, camera):
    add_student()
    turn(camera, verify(camera))
    assert camera.send() == "ATTENDANCE_MARKED"
    with database() as cursor:
        cursor.execute("DELETE FROM attendance")
    camera.yaw = 0.0
    seen = [camera.send() for _ in range(20)]
    assert "ALREADY_MARKED" not in seen
    assert any(status.startswith("TURN_") for status in seen)


def test_looking_straight_after_a_slight_offset_is_not_a_turn(working_today, add_student, camera):
    add_student()
    camera.yaw = -0.19
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(face_attendance.random, "choice", lambda options: options[0])   # turn left
        assert verify(camera) == "TURN_LEFT"
    camera.yaw = 0.0
    assert camera.send() == "TURN_LEFT"
    assert rows("SELECT * FROM attendance") == []


def test_another_persons_turn_does_not_count(working_today, add_student, camera):
    add_student()
    status = verify(camera)
    turn(camera, status)
    camera.label = "T2"
    assert camera.send() != "ATTENDANCE_MARKED"
    assert rows("SELECT * FROM attendance") == []


@pytest.mark.parametrize("change, expected", [
    ({"count": 0}, "NO_FACE"), ({"count": 2}, "MULTIPLE_FACES"),
    ({"width": 40}, "TOO_FAR"), ({"label": None}, "UNKNOWN")])
def test_bad_frames(camera, change, expected):
    camera.__dict__.update(change)
    assert camera.send() == expected


def test_holiday_shown_at_the_camera(add_student, camera):
    add_student()
    holiday()
    assert verify(camera) == "NO_CLASS_TODAY"


# ---- registration ----------------------------------------------------------
@pytest.fixture
def fake_photos(monkeypatch):
    def use(person=0, turned=True):
        yaws = ([0.0] * 10 + [0.3] * 10 + [-0.3] * 10) if turned else [0.0] * 30
        faces = [Face(200, yaw, vector(person)) for yaw in yaws]
        crops = [np.full((112, 112, 3), 40 * (person + 1), np.uint8)] * 30
        monkeypatch.setattr(registration, "_read_faces", lambda images: (faces, crops))
    return use


def enrolled(monkeypatch, *people):
    engine = registration.get_engine()
    known = (np.array([vector(p) for p, _ in people]).reshape(-1, 128), np.array([n for _, n in people]))
    monkeypatch.setattr(engine, "known", lambda: known)


def test_first_student_can_register(monkeypatch, fake_photos):
    enrolled(monkeypatch)
    fake_photos()
    assert registration.register_new_student("A", "t1", [])["success"]
    assert rows("SELECT registration_number FROM students") == [("T1",)]


def test_same_face_cannot_register_twice(monkeypatch, fake_photos):
    enrolled(monkeypatch, (0, "T1"))
    fake_photos(person=0)
    result = registration.register_new_student("B", "T2", [])
    assert result == {"success": False, "message": "This face is already registered as T1."}


def test_photos_without_head_turns_are_refused(monkeypatch, fake_photos):
    enrolled(monkeypatch)
    fake_photos(turned=False)
    assert "Head turns" in registration.register_new_student("A", "T1", [])["message"]


@pytest.mark.parametrize("name, number", [
    (None, "T1"), ("", "T1"), ("A" * 101, "T1"), ("A", "../x"), ("A", "T" * 31), ("A", 5)])
def test_bad_details_are_refused(name, number):
    assert registration.register_new_student(name, number, [])["success"] is False
    assert rows("SELECT * FROM students") == []


def test_wrong_photo_count():
    assert "30 photos" in registration.register_new_student("A", "T1", ["x"])["message"]


def test_leftover_folder_does_not_block_registration(monkeypatch, fake_photos):
    folder = registration.config.DATASET_DIR / "T1"
    folder.mkdir(parents=True)
    (folder / "face_1.jpg").write_bytes(b"old")
    enrolled(monkeypatch)
    fake_photos()
    assert registration.register_new_student("A", "T1", [])["success"]
    assert len(list(folder.glob("*.jpg"))) == 30


def test_model_ignores_folders_without_a_student(add_student):
    for name in ("T1", "ORPHAN"):
        (registration.config.DATASET_DIR / name).mkdir(parents=True)
        image = np.full((112, 112, 3), 90, np.uint8)
        registration.cv2.imwrite(str(registration.config.DATASET_DIR / name / "face_1.jpg"), image)
    add_student()
    assert registration.get_engine().train() == ["T1"]


def test_delete_student(working_today, add_student):
    student = add_student()
    service.mark_present("T1")
    assert registration.delete_student(student) == "Student removed."
    assert rows("SELECT * FROM students") == rows("SELECT * FROM attendance") == []


# ---- late, corrections and summaries ----------------------------------------
def setting(**values):
    with database() as cursor:
        for key, value in values.items():
            cursor.execute(f"UPDATE courses SET {key} = %s", (value,))


@pytest.mark.parametrize("start, minute, expected", [
    ("", 30, "Present"), ("09:00", 10, "Present"), ("09:00", 11, "Late")])
def test_arrival_status(start, minute, expected):
    settings = {"lecture_start_time": start, "late_after": "10"}
    assert service.arrival_status(settings, datetime(2026, 12, 29, 9, minute)) == expected


def test_late_arrival_from_the_camera(working_today, add_student, monkeypatch):
    add_student()
    monkeypatch.setattr(service, "arrival_status", lambda settings, now: "Late")
    assert service.mark_present("T1")[0] == "MARKED_LATE"
    assert service.mark_present("T1")[0] == "ALREADY_MARKED"
    assert rows("SELECT status, source FROM attendance") == [("Late", "Face")]


def test_teacher_correction_and_clear(add_student):
    student = add_student()
    today = date.today()
    service.set_status(student, today, "Excused")
    assert rows("SELECT status, source FROM attendance") == [("Excused", "Manual")]
    assert service.precheck("T1")[0] == "MARKED_EXCUSED"
    service.set_status(student, today, "Present")
    assert rows("SELECT status FROM attendance") == [("Present",)]
    service.set_status(student, today, "")
    assert rows("SELECT * FROM attendance") == []


@pytest.mark.parametrize("offset, status", [(1, "Present"), (0, "Sleeping")])
def test_bad_correction_is_refused(add_student, offset, status):
    student = add_student()
    with pytest.raises(ValueError):
        service.set_status(student, date.today() + timedelta(days=offset), status)


def test_percentages(add_student):
    first, second = add_student("A", "T1"), add_student("B", "T2")
    for day, status in ((date(2026, 1, 6), "Present"), (date(2026, 1, 9), "Late"), (date(2026, 1, 13), "Excused")):
        service.set_status(first, day, status)
    with database() as cursor:
        summaries, days = service.overview(cursor)
    a, b = summaries
    assert (a["percent"], a["classes"], a["Excused"], a["at_risk"]) == (100, 2, 1, False)
    assert (b["percent"], b["Absent"], b["at_risk"]) == (0, 3, True)
    assert [d["percent"] for d in days] == [50, 50, 0]
    assert second


def test_open_lecture_does_not_count_against_anyone(add_student):
    first, _ = add_student("A", "T1"), add_student("B", "T2")
    service.set_status(first, date.today(), "Present")
    setting(lecture_end_time="23:59", grace_period="0")
    with database() as cursor:
        summaries, _ = service.overview(cursor, now=datetime.combine(date.today(), datetime.min.time()))
    assert [s["percent"] for s in summaries] == [100, None]
