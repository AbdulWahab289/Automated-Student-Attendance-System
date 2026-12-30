"""Every path, threshold and environment setting in one place."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _path(name, default):
    return Path(os.getenv(name) or default)


DATASET_DIR = _path("DATASET_DIR", ROOT / "dataset_sface")
MODEL_PATH = _path("MODEL_PATH", ROOT / "trained_model" / "face_model.npz")
DETECTOR_MODEL = str(ROOT / "models" / "face_detection_yunet_2023mar.onnx")
RECOGNIZER_MODEL = str(ROOT / "models" / "face_recognition_sface_2021dec.onnx")
SCHEMA_PATH = ROOT / "database" / "schema.sql"

# Recognition (Euclidean distance between L2-normalised SFace features)
NEIGHBOURS = 3
MATCH_THRESHOLD = 1.05        # a face further than this from everyone is unknown
LOOSE_THRESHOLD = 1.128       # OpenCV's recommended SFace limit, used while the head is turned
MIN_FACE_WIDTH = 60

# Live attendance
STABLE_SAMPLES = 5
SAMPLE_GAP = 0.3
FRONTAL_YAW = 0.20            # |yaw| below this counts as looking at the camera
TURN_DELTA = 0.18             # yaw change that proves the head really turned
MIN_TURNED_YAW = 0.12         # and the head must end up clearly to that side
RESULT_HOLD_SECONDS = 4       # how long "Attendance marked" stays on screen
CHALLENGE_SECONDS = 15
LIVENESS_CHECK = os.getenv("LIVENESS_CHECK", "1") != "0"

# Registration
IMAGES_NEEDED = 30
MIN_REGISTER_WIDTH = 80
REGISTER_TURN = 0.12          # each side must be turned at least this far from the middle
MAX_SPREAD = 1.0              # all 30 photos must be this close to their average

DEFAULT_SETTINGS = {
    "lecture_days": "Tuesday,Friday",
    "lecture_end_time": "09:15",
    "grace_period": "5",
    "course_name": "Machine Learning",
    "lecture_start_time": "",   # empty switches "Late" off
    "late_after": "10",         # minutes after the start
    "min_attendance": "75",     # percent; below this a student is flagged
}
# Each course keeps its own copy of these; "course_name" says which course is open.
COURSE_FIELDS = ("lecture_days", "lecture_start_time", "late_after",
                 "lecture_end_time", "grace_period", "min_attendance")
BACKUP_DIR = _path("BACKUP_DIR", ROOT)     # where the safety copy made before a restore goes
STATUSES = ["Present", "Late", "Absent", "Excused"]
ATTENDED = ("Present", "Late")
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def database_settings():
    return {
        "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
        "port": int(os.getenv("MYSQL_PORT", "3306")),
        "user": os.getenv("MYSQL_USER", "root"),
        "password": os.getenv("MYSQL_PASSWORD", ""),
        "database": os.getenv("MYSQL_DATABASE", "attendance_system"),
    }
