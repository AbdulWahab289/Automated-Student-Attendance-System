"""Save everything (students, records, settings, face photos) to one zip, and put it back."""
import io
import json
import re
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import config
from database.db_connection import database
from face_engine import get_engine

VERSION = 1
# Order matters: students and courses must exist before the rows that point to them.
TABLES = {
    "students": ("id", "name", "registration_number", "registered_on"),
    "courses": ("course_id", "course_name", *config.COURSE_FIELDS),
    "course_enrollments": ("student_id", "course_id"),
    "attendance": ("attendance_id", "student_id", "course_id", "attendance_date",
                   "attendance_time", "status", "source"),
    "school_days": ("school_date", "day_status", "course_id"),
    "system_settings": ("setting_name", "setting_value"),
}
PHOTO = re.compile(r"photos/([A-Z0-9_-]{1,30})/(face_[0-9]{1,4}\.jpg)")
MAX_PHOTO = 200_000            # a 112 x 112 jpg is a few kilobytes
MAX_DATA = 50_000_000


class BackupError(Exception):
    pass


def create():
    """The backup as bytes."""
    with database() as cursor:
        data = {}
        for table, columns in TABLES.items():
            cursor.execute(f"SELECT {', '.join(columns)} FROM {table}")
            data[table] = [[None if v is None else v if isinstance(v, int) else str(v) for v in row]
                           for row in cursor.fetchall()]
    output = io.BytesIO()
    numbers = {row[2] for row in data["students"]}
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps({"version": VERSION, "tables": data}))
        for number in sorted(numbers):
            for photo in sorted((config.DATASET_DIR / number).glob("face_*.jpg")):
                archive.write(photo, f"photos/{number}/{photo.name}")
    return output.getvalue()


def _read(file):
    """Check the whole file before anything is changed."""
    try:
        archive = zipfile.ZipFile(file)
        if archive.getinfo("data.json").file_size > MAX_DATA:
            raise BackupError("That backup is too large.")
        content = json.loads(archive.read("data.json"))
        if content["version"] != VERSION:
            raise BackupError("That backup was made by a different version of the app.")
        tables = content["tables"]
        # Backups made while the app stored email addresses still load, without them.
        tables["students"] = [row[:4] if isinstance(row, list) and len(row) == 5 else row for row in tables["students"]]
        for table, columns in TABLES.items():
            if any(not isinstance(row, list) or len(row) != len(columns)
                   or any(not isinstance(v, (str, int, type(None))) for v in row)
                   for row in tables[table]):
                raise BackupError("That backup is damaged.")
        if not tables["courses"]:
            raise BackupError("That backup is damaged.")
        photos = []
        for info in archive.infolist():
            if info.filename == "data.json":
                continue
            match = PHOTO.fullmatch(info.filename)
            if not match or info.file_size > MAX_PHOTO:
                raise BackupError("That backup contains a file it should not.")
            photos.append((match[1], match[2], archive.read(info)))
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError):
        raise BackupError("That file is not an AttendEase backup.") from None
    return tables, photos


def restore(file):
    """Replace all data with the backup. The current data is saved to a file first."""
    tables, photos = _read(file)
    safety = Path(config.BACKUP_DIR) / f"backup_before_restore_{datetime.now():%Y%m%d_%H%M%S}.zip"
    safety.write_bytes(create())

    with tempfile.TemporaryDirectory() as staging:
        for number, name, content in photos:
            folder = Path(staging) / number
            folder.mkdir(exist_ok=True)
            (folder / name).write_bytes(content)
        try:
            with database() as cursor:
                for table in reversed(TABLES):
                    cursor.execute(f"DELETE FROM {table}")
                for table, columns in TABLES.items():
                    if tables[table]:
                        cursor.executemany(
                            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                            [tuple(row) for row in tables[table]])
        except Exception as error:     # the transaction is rolled back, nothing has changed
            raise BackupError("The backup could not be loaded. Nothing was changed.") from error
        shutil.rmtree(config.DATASET_DIR, ignore_errors=True)
        shutil.copytree(staging, config.DATASET_DIR, dirs_exist_ok=True)
    get_engine().train()
    return (f"Restored {len(tables['students'])} students and {len(tables['attendance'])} records. "
            f"The data from before is saved in {safety.name}.")
