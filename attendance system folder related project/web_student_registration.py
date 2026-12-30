"""Register and remove students, including their face photos."""
import base64
import binascii
import csv
import io
import re
import shutil
import threading
from collections import Counter
from datetime import date

import cv2
import numpy as np

import attendance_service
import config
from database.db_connection import database
from face_engine import decode_image, get_engine

_lock = threading.Lock()


class RegistrationError(Exception):
    pass


def _clean(name, registration_number):
    if not isinstance(name, str) or not isinstance(registration_number, str):
        raise RegistrationError("Name and registration number are required.")
    name, registration_number = " ".join(name.split()), registration_number.strip().upper()
    if not name or not registration_number:
        raise RegistrationError("Name and registration number are required.")
    if len(name) > 100:
        raise RegistrationError("Name can be at most 100 characters.")
    if not re.fullmatch(r"[A-Z0-9_-]{1,30}", registration_number):
        raise RegistrationError("Registration number: up to 30 letters, numbers, - or _ only.")
    return name, registration_number


def _read_faces(images):
    """Validate the 30 photos and return aligned crops with their measurements."""
    if not isinstance(images, list) or len(images) != config.IMAGES_NEEDED:
        raise RegistrationError(f"Exactly {config.IMAGES_NEEDED} photos are required.")
    engine = get_engine()
    faces, crops = [], []
    for number, item in enumerate(images, start=1):
        try:
            data = base64.b64decode(item.split(",", 1)[1], validate=True)
        except (AttributeError, IndexError, binascii.Error, ValueError):
            raise RegistrationError(f"Photo {number}: invalid image data.") from None
        frame = decode_image(data)
        if frame is None:
            raise RegistrationError(f"Photo {number}: could not be read.")
        found = engine.faces(frame)
        if len(found) != 1:
            raise RegistrationError(f"Photo {number}: exactly one clear face is needed.")
        if found[0][2] < config.MIN_REGISTER_WIDTH:
            raise RegistrationError(f"Photo {number}: please move closer to the camera.")
        face, aligned = engine.describe(frame, found[0])
        faces.append(face)
        crops.append(aligned)
    return faces, crops


def _check_quality(faces):
    features = np.array([face.feature for face in faces])
    centre = features.mean(axis=0)
    centre /= np.linalg.norm(centre) or 1.0
    if np.linalg.norm(features - centre, axis=1).max() > config.MAX_SPREAD:
        raise RegistrationError("The photos do not all look like the same person. Capture again.")

    yaws = np.array([face.yaw for face in faces])
    middle = np.median(yaws)
    if yaws.max() - middle < config.REGISTER_TURN or middle - yaws.min() < config.REGISTER_TURN:
        raise RegistrationError(
            "Head turns were not detected. Capture again and turn your head left and right.")


def _check_not_enrolled(faces):
    embeddings, labels = get_engine().known()
    if not len(labels):
        return
    matches = Counter()
    for face in faces:
        distances = np.linalg.norm(embeddings - face.feature, axis=1)
        nearest = int(distances.argmin())
        if distances[nearest] <= config.MATCH_THRESHOLD:
            matches[str(labels[nearest])] += 1
    if sum(matches.values()) >= len(faces) * 0.3:
        owner = matches.most_common(1)[0][0]
        raise RegistrationError(f"This face is already registered as {owner}.")


def has_face(registration_number):
    folder = config.DATASET_DIR / registration_number
    return folder.is_dir() and any(folder.glob("*.jpg"))


def import_students(text):
    """Add a class list (name, registration number) to the open course.

    Faces are captured afterwards. Returns (added, joined, problems).
    """
    rows = list(csv.reader(io.StringIO(text)))
    if rows and rows[0] and "name" in rows[0][0].lower():
        rows = rows[1:]
    if len(rows) > 500:
        raise RegistrationError("A file can hold at most 500 students.")
    added, joined, problems = 0, 0, []
    with _lock, database() as cursor:
        course = attendance_service.course_id(cursor, attendance_service.get_settings(cursor))
        for line, row in enumerate(rows, start=1):
            cells = [cell.strip() for cell in row] + ["", ""]
            if not any(cells):
                continue
            try:
                name, number = _clean(cells[0], cells[1])
            except (RegistrationError, ValueError) as error:
                problems.append(f"Row {line}: {error}")
                continue
            cursor.execute("SELECT id FROM students WHERE registration_number = %s", (number,))
            found = cursor.fetchone()
            if found:
                student = found[0]
            else:
                cursor.execute("INSERT INTO students (name, registration_number, registered_on) VALUES (%s, %s, %s)",
                               (name, number, date.today()))
                student = cursor.lastrowid
                added += 1
            cursor.execute("INSERT IGNORE INTO course_enrollments VALUES (%s, %s)", (student, course))
            joined += bool(found) and cursor.rowcount
    return added, joined, problems


def register_new_student(name, registration_number, images):
    try:
        name, registration_number = _clean(name, registration_number)
        with _lock:
            folder = config.DATASET_DIR / registration_number
            with database() as cursor:
                cursor.execute("SELECT id FROM students WHERE registration_number = %s",
                               (registration_number,))
                existing = cursor.fetchone()     # imported from a list, face still needed
                if existing and has_face(registration_number):
                    raise RegistrationError("This student is already registered.")
                course = attendance_service.course_id(cursor, attendance_service.get_settings(cursor))
                if course is None:
                    raise RegistrationError("The course in Settings does not exist.")

            faces, crops = _read_faces(images)
            _check_quality(faces)
            _check_not_enrolled(faces)
            _save(name, registration_number, course, folder, crops, existing and existing[0])
    except RegistrationError as error:
        return {"success": False, "message": str(error)}
    except OSError:
        return {"success": False, "message": "The face photos could not be saved. Close any program using them and try again."}
    return {"success": True, "message": f"{name} is registered and can mark attendance now."}


def _save(name, registration_number, course, folder, crops, student=None):
    # No registered face owns this number, so photos found here are leftovers.
    if folder.exists():
        shutil.rmtree(folder)
    try:
        folder.mkdir(parents=True)
        for number, crop in enumerate(crops, start=1):
            if not cv2.imwrite(str(folder / f"face_{number}.jpg"), crop):
                raise OSError("A face photo could not be saved.")
        with database() as cursor:
            if not student:
                cursor.execute(
                    "INSERT INTO students (name, registration_number, registered_on) VALUES (%s, %s, %s)",
                    (name, registration_number, date.today()))
                student = cursor.lastrowid
            cursor.execute("INSERT IGNORE INTO course_enrollments (student_id, course_id) VALUES (%s, %s)",
                           (student, course))
            get_engine().train(_numbers(cursor))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        get_engine().train()
        raise


def _numbers(cursor):
    cursor.execute("SELECT registration_number FROM students")
    return {row[0] for row in cursor.fetchall()}


def delete_student(student_id):
    """Remove the student, their attendance and their face photos.

    Returns the message to show.
    """
    with _lock:
        with database() as cursor:
            cursor.execute("SELECT registration_number FROM students WHERE id = %s", (student_id,))
            row = cursor.fetchone()
            if not row:
                return "Student not found."
            for table, column in (("attendance", "student_id"), ("course_enrollments", "student_id"),
                                  ("students", "id")):
                cursor.execute(f"DELETE FROM {table} WHERE {column} = %s", (student_id,))
        get_engine().train()
        if re.fullmatch(r"[A-Za-z0-9_-]+", row[0]):
            folder = config.DATASET_DIR / row[0]
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():
                return f"Student removed, but some photos could not be deleted. Delete this folder yourself: {folder}"
    return "Student removed."
