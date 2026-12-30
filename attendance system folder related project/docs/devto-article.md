---
title: Face recognition attendance with YuNet, SFace, KNN and Flask
published: false
tags: python, machinelearning, opencv, flask
---

<!-- DRAFT. Check every section, add your own experience, then set published: true. -->

This walkthrough covers the parts of my attendance system that matter most.

## Stack

Flask, OpenCV (`FaceDetectorYN`, `FaceRecognizerSF`), scikit-learn, MySQL.

## Features from a frame

```python
detector.setInputSize((frame.shape[1], frame.shape[0]))
_, faces = detector.detect(frame)
aligned = recognizer.alignCrop(frame, faces[0])
feature = recognizer.feature(aligned).flatten()
feature /= np.linalg.norm(feature)
```

## KNN that can say "unknown"

```python
distances, indexes = model.kneighbors([feature])
names = {labels[i] for i in indexes[0]}
match = names.pop() if len(names) == 1 and distances[0][0] <= 1.05 else None
```

With unit vectors, Euclidean distance and cosine similarity carry the same information. OpenCV suggests 1.128 as the SFace limit; I use a slightly stricter 1.05.

## Head-turn liveness check

YuNet gives the eyes and nose. Project the nose onto the line between the eyes:

```python
points = face[4:14].reshape(5, 2)
eyes = points[1] - points[0]
nose = points[2] - (points[0] + points[1]) / 2
yaw = np.dot(nose, eyes) / np.dot(eyes, eyes)
```

This ratio stays almost the same when a flat picture is rotated or tilted, and changes when a head turns. The app picks left or right at random and waits for the change. It does not defeat a replayed video.

## Reload the model without restarting

Save the features to an `.npz` file, and reload when the file's modification time changes. `np.load(..., allow_pickle=False)` also avoids loading executable pickle data.

## Testing

The camera logic takes the time as an argument and the face engine can be replaced, so tests run the whole head-turn flow with no camera and no face photos.

## Evaluate honestly

`evaluate_model.py` does a 3-fold test for enrolled people and leave-one-person-out for strangers. My dataset is 3 people, so the perfect score there says very little. Report the sample size next to any number.

Code: https://github.com/AbdulWahab289/Automated-Student-Attendance-System
