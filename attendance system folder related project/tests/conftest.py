"""Tests use their own database (attendance_test) and temporary folders.

They need a running MySQL server and MYSQL_PASSWORD. No face photos are needed.
"""
import os
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest

workspace = Path(tempfile.mkdtemp(prefix="attendance-tests-"))
os.environ.update(
    MYSQL_DATABASE="attendance_test",
    DATASET_DIR=str(workspace / "dataset"),
    MODEL_PATH=str(workspace / "model" / "face_model.npz"),
    ADMIN_PASSWORD="test-password",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config                              # noqa: E402
from database.db_connection import database  # noqa: E402
from setup_database import setup_database  # noqa: E402

TABLES = ("attendance", "course_enrollments", "students", "courses", "school_days", "system_settings")


@pytest.fixture(autouse=True)
def clean_database():
    assert config.database_settings()["database"] == "attendance_test"
    shutil.rmtree(config.DATASET_DIR, ignore_errors=True)
    config.MODEL_PATH.unlink(missing_ok=True)
    setup_database()
    with database() as cursor:
        for table in TABLES:
            cursor.execute(f"DELETE FROM {table}")
    setup_database()


@pytest.fixture
def working_today():
    with database() as cursor:
        cursor.execute("INSERT INTO school_days (school_date, day_status) VALUES (%s, 'Working')", (date.today(),))


@pytest.fixture
def add_student():
    def add(name="Test Student", registration_number="T1", registered_on=None):
        with database() as cursor:
            cursor.execute("INSERT INTO students (name, registration_number, registered_on) VALUES (%s, %s, %s)",
                           (name, registration_number, registered_on))
            student = cursor.lastrowid
            cursor.execute("INSERT INTO course_enrollments SELECT %s, course_id FROM courses LIMIT 1", (student,))
        return student
    return add


@pytest.fixture
def client():
    from app import app
    app.config.update(TESTING=True, ADMIN_PASSWORD="test-password")
    with app.test_client() as test_client:
        yield test_client


@pytest.fixture
def admin(client):
    """A signed-in client plus its CSRF token."""
    client.get("/login")
    with client.session_transaction() as session:
        token = session["csrf"]
    client.post("/login", data={"password": "test-password", "csrf_token": token})
    client.get("/")
    with client.session_transaction() as session:
        client.csrf = session["csrf"]
    return client


def rows(query, args=()):
    with database() as cursor:
        cursor.execute(query, args)
        return cursor.fetchall()
