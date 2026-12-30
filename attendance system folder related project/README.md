# Automated Student Attendance System Using Face Recognition

A web application that recognises registered students through a webcam and records their attendance in MySQL.

![Dashboard](docs/screenshots/dashboard.png)

## Problem statement

Marking attendance by hand takes class time, produces mistakes and allows proxy attendance, where one student answers for another.

## Solution

The teacher registers each student once with 30 webcam photos. During class the camera finds a face (YuNet), turns it into 128 numbers (SFace) and compares them with the registered students using K-Nearest Neighbors (KNN). Before saving attendance, the app asks the person to turn their head in a random direction, so a printed photo or a still picture on a phone is not enough.

## Features

* Student registration with face capture, consent tick box and removal
* One face can be registered only once
* Live attendance with head-turn check, a box around the face, direction arrows and an optional sound
* One record per student per day
* Weekly lecture days, holidays and extra classes
* Absentee list and "record as absent" after the lecture and grace period
* Present, Late, Absent and Excused statuses
* The teacher can correct any day by hand, and each record shows whether the camera or the teacher made it
* Dashboard with today's class, an attendance chart and students below the minimum attendance
* A page for each student with a month calendar, history and rename
* Reports for any date range, per record or per student, with CSV export
* Dark and light theme, usable on a phone-sized screen
* A 3D classroom on the dashboard and sign-in page, photographs on every page, and each student's photo beside their name
* Administrator sign-in
* New students are recognised immediately, without restarting
* Several courses, each with its own timetable, students and records
* "Attend the next 4 classes to get back to 75%" on each student's page
* PDF class sheet and one-page student report
* Import a class list from CSV, then capture each face
* Backup to one file, and restore from it
* Spoken greeting when a student is marked
* Kiosk mode for a laptop at the door, which needs the password to leave
* Full-screen classroom view where seats light up as students are marked
* Insights: weekdays, missed classes in a row and attendance streaks

## Technologies

Python 3.12+, Flask, OpenCV (YuNet and SFace), scikit-learn (KNN), NumPy, MySQL 8, HTML, CSS and JavaScript.

## How it works

1. **Detect.** YuNet returns the face box and five landmarks (eyes, nose, mouth corners).
2. **Align and describe.** SFace rotates and crops the face to 112 x 112 and produces a 128-number feature, normalised to length 1.
3. **Classify.** KNN takes the 3 nearest stored features. A student is accepted only if all 3 belong to them and the nearest is within a distance of 1.05. Otherwise the face is "unknown".
4. **Stabilise.** The same student must be seen in 5 samples.
5. **Liveness.** The nose position relative to the eyes must shift in the requested direction. Turning a flat photo does not shift it enough.
6. **Record.** The attendance row is saved once per day.

## Project structure

```text
app.py                      Web pages, sign-in and requests
config.py                   Paths, thresholds and environment settings
face_engine.py              YuNet, SFace and KNN
face_attendance.py          Camera frames to attendance, including the head-turn check
web_student_registration.py Register, import and remove students
backup.py                   Backup and restore
pdf_reports.py              PDF reports
attendance_service.py       Attendance rules, reports and CSV
setup_database.py           Creates the database and tables
train_sface.py              Rebuild the model from the photos
evaluate_model.py           Measure recognition and write docs/model-evaluation.md
mark_absent.py              Absentees from the command line
attendance_report.py        CSV from the command line
database/                   Connection and schema.sql
templates/, static/         Web interface
models/                     YuNet and SFace ONNX files
tests/                      Automated tests
docs/                       Evaluation, screenshots, articles
```

## Installation

You need Python 3.12 or newer, MySQL 8.0.19 or newer (MariaDB and XAMPP are not supported) and a webcam.

```powershell
git clone https://github.com/AbdulWahab289/Automated-Student-Attendance-System.git
cd Automated-Student-Attendance-System
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

MySQL can be a normal installation or a Docker container:

```powershell
docker run -d --name attendance-mysql -p 127.0.0.1:3306:3306 -e MYSQL_ROOT_PASSWORD=choose-a-password mysql:8.4
```

The first start of the container can take a few minutes.

## Run

```powershell
$env:MYSQL_PASSWORD = "your MySQL password"
$env:ADMIN_PASSWORD = "password you will type on the sign-in page"
python setup_database.py
python app.py
```

Open http://127.0.0.1:5000 and sign in.

Optional variables: `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_DATABASE`, `PORT`, `SECRET_KEY`, and `LIVENESS_CHECK=0` to switch off the head-turn check (not recommended).

## Usage

1. **Settings:** choose lecture days, ending time, grace period and minimum attendance. Set a start time to have later arrivals marked "Late". To hold a class on another day, save that date as "Working day".
2. **Students, Register student:** enter the details, tick consent, look straight, then turn left and right while the 30 photos are taken.
3. **Live Attendance:** start the camera, look straight, then turn your head when asked.
4. **Reports, Absentees:** after the lecture, record the missing students.
5. **Corrections:** if the camera missed someone, set the status on the dashboard or on the student's page.
6. **Reports:** choose a date range and export CSV.

7. **More courses:** add them under Settings, Courses and tick who attends each. The sidebar chooses the open course, which is the one the camera marks.
8. **Back up** regularly from Settings, Import and backup. The file holds face photos, so keep it private.

Late counts as attended. Excused classes are left out of the percentage.

## Dataset

The dataset is collected by the app itself: 30 aligned 112 x 112 face images per student in `dataset_sface/<registration number>/`. Face images are personal data. They are excluded from Git and must be collected with consent. Removing a student deletes their photos.

The YuNet and SFace models come from the [OpenCV Zoo](https://github.com/opencv/opencv_zoo), where each model lists its own licence.

## Model evaluation

On 90 photos of 3 people, at the threshold the app uses, all 90 photos of enrolled people were recognised in a 3-fold test and none of 90 stranger trials was accepted. The sample is very small and each person's photos were taken in one sitting, so this is **not** a general accuracy figure. Full table and limits: [docs/model-evaluation.md](docs/model-evaluation.md).

## Tests

The tests need a running MySQL server. They use a separate database, `attendance_test`, and no face photos.

```powershell
pip install -r requirements-dev.txt
$env:MYSQL_PASSWORD = "your MySQL password"
python -m pytest
```

## Screenshots

| | |
|---|---|
| ![Register](docs/screenshots/register.png) | ![Absent students](docs/screenshots/absent-students.png) |
| ![Reports](docs/screenshots/reports.png) | ![Settings](docs/screenshots/settings.png) |
| ![Students](docs/screenshots/students.png) | ![Student page](docs/screenshots/student.png) |
| ![Live attendance](docs/screenshots/live-attendance.png) | ![Light theme](docs/screenshots/light-dashboard.png) |
| ![3D classroom](docs/screenshots/classroom.png) | ![Insights](docs/screenshots/insights.png) |
| ![Kiosk mode](docs/screenshots/kiosk.png) | ![Courses](docs/screenshots/courses.png) |
| ![Import and backup](docs/screenshots/data.png) | ![Sign in](docs/screenshots/login.png) |

The names in the screenshots are made up. The classroom is built in code with [three.js](https://threejs.org) (MIT licence, in `static/vendor/`). The photographs are from Unsplash, listed in `static/img/photos/CREDITS.md`. The fonts are Geist and Instrument Serif (SIL Open Font Licence, in `static/fonts/`).

## Limitations

* A video of the student turning their head could pass the liveness check. It stops still photos, not a determined attacker.
* Lighting, camera quality and look-alikes affect recognition and have not been measured.
* Designed for one teacher on one laptop. It listens only on `127.0.0.1` and uses the Flask development server. Do not expose it to a network as it is.
* The camera marks the course that is open; it does not switch by timetable.
* One teacher password for all courses.

## Changes from the proposal

The interface is built with Flask instead of Streamlit, and Pandas was not needed. KNN, OpenCV, MySQL and CSV reports are as proposed. SFace and YuNet were added for features and detection, and a head-turn check was added against proxy attendance.

## Future improvements

Larger and more varied evaluation, stronger anti-spoofing, several teachers, and a production server with HTTPS.

## Links

* Medium article: to be added
* DEV.to article: to be added
* YouTube demonstration: to be added
