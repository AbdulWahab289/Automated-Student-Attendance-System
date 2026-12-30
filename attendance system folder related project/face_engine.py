"""Face detection (YuNet), features (SFace) and classification (KNN)."""
import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np
from sklearn.neighbors import KNeighborsClassifier

import config
from database.db_connection import database


def registered_students():
    with database() as cursor:
        cursor.execute("SELECT registration_number FROM students")
        return {row[0] for row in cursor.fetchall()}


@dataclass
class Face:
    width: int
    yaw: float            # positive when the person turns to their own left
    feature: np.ndarray


@dataclass
class Match:
    label: str | None     # set only when the match is close enough and unanimous
    nearest: str | None
    distance: float


class FaceEngine:
    def __init__(self):
        self._lock = threading.RLock()   # OpenCV models are not thread safe
        self._detector = cv2.FaceDetectorYN.create(config.DETECTOR_MODEL, "", (320, 320), 0.9, 0.3, 5000)
        self._recognizer = cv2.FaceRecognizerSF.create(config.RECOGNIZER_MODEL, "")
        self._model = None
        self._labels = np.array([])
        self._embeddings = np.empty((0, 128), np.float32)
        self._loaded_at = None

    # ---- single images -------------------------------------------------
    def feature(self, aligned):
        with self._lock:
            vector = self._recognizer.feature(aligned).flatten()
        return vector / (np.linalg.norm(vector) or 1.0)

    def faces(self, frame):
        """Return the raw detections in a frame (possibly empty)."""
        with self._lock:
            self._detector.setInputSize((frame.shape[1], frame.shape[0]))
            _, found = self._detector.detect(frame)
        return [] if found is None else list(found)

    def describe(self, frame, detection):
        with self._lock:
            aligned = self._recognizer.alignCrop(frame, detection)
        points = detection[4:14].reshape(5, 2)
        eyes = points[1] - points[0]
        nose = points[2] - (points[0] + points[1]) / 2
        yaw = float(np.dot(nose, eyes) / (np.dot(eyes, eyes) or 1.0))
        return Face(int(detection[2]), yaw, self.feature(aligned)), aligned

    # ---- model ---------------------------------------------------------
    def train(self, registered=None):
        """Rebuild the model from the photos of students who are in the database.

        A folder left behind without a database row is ignored.
        """
        if registered is None:
            registered = registered_students()
        registered = {number.upper() for number in registered}
        embeddings, labels = [], []
        if config.DATASET_DIR.is_dir():
            for folder in sorted(config.DATASET_DIR.iterdir()):
                if not folder.is_dir() or folder.name.upper() not in registered:
                    continue
                for photo in sorted(folder.glob("*.jpg")):
                    image = cv2.imread(str(photo))
                    if image is None or image.shape[:2] != (112, 112):
                        continue
                    embeddings.append(self.feature(image))
                    labels.append(folder.name)

        config.MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = config.MODEL_PATH.with_name("face_model.new.npz")
        np.savez(temporary,
                 embeddings=np.array(embeddings, np.float32).reshape(-1, 128),
                 labels=np.array(labels, dtype=str))
        with self._lock:
            os.replace(temporary, config.MODEL_PATH)
            self._loaded_at = None
        return labels

    def _refresh(self):
        """Load the model again whenever the file changes, so no restart is needed."""
        if not config.MODEL_PATH.exists():
            self.train()
        stamp = config.MODEL_PATH.stat().st_mtime_ns
        if stamp == self._loaded_at:
            return
        with np.load(config.MODEL_PATH, allow_pickle=False) as data:
            self._embeddings, self._labels = data["embeddings"], data["labels"]
        self._model = None
        if len(self._labels):
            self._model = KNeighborsClassifier(
                n_neighbors=min(config.NEIGHBOURS, len(self._labels)), metric="euclidean"
            ).fit(self._embeddings, self._labels)
        self._loaded_at = stamp

    def known(self):
        with self._lock:
            self._refresh()
            return self._embeddings, self._labels

    def classify(self, feature):
        with self._lock:
            self._refresh()
            if self._model is None:
                return Match(None, None, float("inf"))
            distances, indexes = self._model.kneighbors([feature])
            names = [str(label) for label in self._labels[indexes[0]]]
        distance = float(distances[0][0])
        unanimous = len(set(names)) == 1
        label = names[0] if unanimous and distance <= config.MATCH_THRESHOLD else None
        return Match(label, names[0], distance)


_engine = None
_engine_lock = threading.Lock()


def get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = FaceEngine()
    return _engine


def decode_image(data):
    """bytes -> BGR image, or None if it is not a picture."""
    if not data:
        return None
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
