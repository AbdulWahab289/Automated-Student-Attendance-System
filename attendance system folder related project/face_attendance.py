"""Turns camera frames into attendance, one small state machine per browser."""
import random
import threading
import time
from statistics import median

import attendance_service
import config
from face_engine import decode_image, get_engine

MESSAGES = {
    "NO_FACE": "No face detected",
    "MULTIPLE_FACES": "One person at a time",
    "TOO_FAR": "Move closer to the camera",
    "UNKNOWN": "Unknown person",
    "LOOK_STRAIGHT": "Look straight at the camera",
    "VERIFYING": "Verifying, hold still",
    "TURN_LEFT": "Slowly turn your head to YOUR LEFT",
    "TURN_RIGHT": "Slowly turn your head to YOUR RIGHT",
    "ATTENDANCE_MARKED": "Attendance marked",
    "MARKED_LATE": "Marked as late",
    "MARKED_EXCUSED": "Recorded as excused today",
    "ALREADY_MARKED": "Already marked today",
    "MARKED_ABSENT": "Already recorded as absent today",
    "NOT_ENROLLED": "Not enrolled in this course",
    "NO_CLASS_TODAY": "No class today, attendance is closed",
    "INVALID_FRAME": "Camera frame could not be read",
}
MISSES_ALLOWED = 6
SAVED = ("ATTENDANCE_MARKED", "MARKED_LATE")
RECOGNISED = 0.75  # progress once the face is known and only the head turn is left


class CameraSession:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_frame = 0.0
        self.last_seen = time.time()
        self.done = None          # who was last marked here; always rechecked in the database
        self.hold = None          # (registration_number, name, until)
        self.reset()

    def reset(self):
        self.candidate = None
        self.name = None
        self.yaws = []
        self.last_sample = 0.0
        self.challenge = None     # (direction, sign, baseline_yaw, deadline)
        self.misses = 0


def reply(status, registration_number=None, name=None, progress=None):
    return {"status": status, "message": MESSAGES[status], "registration_number": registration_number,
            "name": name, "progress": progress, "box": None}


def process_frame(frame_data, state, now=None):
    now = time.time() if now is None else now
    frame = decode_image(frame_data)
    if frame is None:
        return reply("INVALID_FRAME")

    engine = get_engine()
    faces = engine.faces(frame)
    result = _decide(engine, frame, faces, state, now)
    if len(faces) == 1:
        height, width = frame.shape[:2]
        x, y, w, h = (float(value) for value in faces[0][:4])
        result["box"] = [x / width, y / height, w / width, h / height]
    return result


def _decide(engine, frame, faces, state, now):
    if len(faces) != 1:
        state.reset()
        state.hold = None
        return reply("MULTIPLE_FACES" if faces else "NO_FACE")
    if faces[0][2] < config.MIN_FACE_WIDTH:
        state.reset()
        return reply("TOO_FAR")

    face, _ = engine.describe(frame, faces[0])
    match = engine.classify(face.feature)

    if state.hold:
        status, number, name, until = state.hold
        still_them = match.label == number or (
            match.label is None and match.nearest == number and match.distance <= config.LOOSE_THRESHOLD)
        if now < until and still_them:
            return reply(status, number, name, 1)
        state.hold = None

    if state.challenge:
        result = _answer_challenge(state, face, match, now)
        if result:
            if result["status"] in SAVED:
                state.hold = (result["status"], result["registration_number"], result["name"],
                              now + config.RESULT_HOLD_SECONDS)
            return result

    if match.label is None:
        state.reset()
        return reply("UNKNOWN")

    registration_number = match.label
    if state.done == registration_number:
        status, name = attendance_service.precheck(registration_number)
        if status == "ALREADY_MARKED":
            state.reset()
            return reply(status, registration_number, name)
        state.done = None

    if state.candidate != registration_number:
        state.reset()
        state.candidate = registration_number

    if config.LIVENESS_CHECK and abs(face.yaw) >= config.FRONTAL_YAW:
        return reply("LOOK_STRAIGHT")

    if now - state.last_sample >= config.SAMPLE_GAP:
        state.yaws.append(face.yaw)
        state.last_sample = now
    if len(state.yaws) < config.STABLE_SAMPLES:
        return reply("VERIFYING", progress=RECOGNISED * len(state.yaws) / config.STABLE_SAMPLES)

    status, name = attendance_service.precheck(registration_number)
    if status:
        return _finish(state, registration_number, status, name)
    if not config.LIVENESS_CHECK:
        result = _finish(state, registration_number, *attendance_service.mark_present(registration_number))
        if result["status"] in SAVED:
            state.hold = (result["status"], registration_number, result["name"], now + config.RESULT_HOLD_SECONDS)
        return result

    direction, sign = random.choice([("TURN_LEFT", 1), ("TURN_RIGHT", -1)])
    state.challenge = (direction, sign, median(state.yaws), now + config.CHALLENGE_SECONDS)
    state.misses = 0
    state.name = name
    return reply(direction, registration_number, name, RECOGNISED)


def _answer_challenge(state, face, match, now):
    """None means: give up on this challenge and treat the frame as new."""
    direction, sign, baseline, deadline = state.challenge
    candidate = state.candidate
    if now > deadline or (match.label and match.label != candidate):
        state.reset()
        return None

    same_person = match.label == candidate or (
        match.nearest == candidate and match.distance <= config.LOOSE_THRESHOLD)
    if not same_person:
        state.misses += 1
        if state.misses > MISSES_ALLOWED:
            state.reset()
            return None
    elif ((face.yaw - baseline) * sign >= config.TURN_DELTA
          and face.yaw * sign >= config.MIN_TURNED_YAW):
        return _finish(state, candidate, *attendance_service.mark_present(candidate))
    return reply(direction, candidate, state.name, RECOGNISED)


def _finish(state, registration_number, status, name):
    if status in (*SAVED, "ALREADY_MARKED"):
        state.done = registration_number
    state.reset()
    done = status in (*SAVED, "ALREADY_MARKED")
    return reply(status, registration_number, name, 1 if done else None)
