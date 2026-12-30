<!-- DRAFT. Read it, put it in your own words, add your own experience, then publish. -->

# I built an attendance system that knows a photo is not a person

Calling the roll takes class time, and a friend can always answer "present" for someone who is not there. For my Machine Learning project I built a system that marks attendance from a webcam.

## The idea

Register every student's face once. In class, look at the camera and the attendance is saved.

## How a face becomes a name

A small model called YuNet finds the face and five points on it. A second model, SFace, turns the face into 128 numbers. Two photos of the same person give numbers that are close together. K-Nearest Neighbors then asks which registered faces are nearest.

The important part is being able to say "I do not know". KNN always returns the closest match, even for a stranger. So a name is accepted only when the three nearest photos all belong to the same student and the closest one is within a distance limit.

## The problem I did not see at first

Testing showed that a still photo of a student was marked present. The whole point was to stop proxy attendance, so this mattered.

The fix uses the five points. When a real head turns, the nose moves relative to the eyes. When a flat photo is turned, it barely does. The app now asks for a turn to a random side. In my data a real turn changed the value by 0.2 or more, while tilting a photo changed it by 0.06 at most. A recorded video could still pass, and I list that as a limitation.

## Other things testing taught me

* The same person could register twice under two numbers. Registration now compares the new face with everyone already stored.
* A new student was not recognised until the program restarted, because the model was loaded only once.
* Changing the course name in Settings stopped attendance, because the name was also written in the code.
* Attendance was accepted on holidays.

## Results

With 3 people and 90 photos, all enrolled photos were recognised and no stranger trial was accepted. That is far too small to call it accurate, and the next step is to test with more people and on different days.

## Lessons

The model was the easy part. Most of the work was in deciding what happens when something is not as expected: no face, two faces, a stranger, a photo, a holiday.

Code: https://github.com/AbdulWahab289/Automated-Student-Attendance-System
