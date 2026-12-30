"""List students with no attendance today. Add --apply to record them as absent."""
import argparse
from datetime import date

import attendance_service
from database.db_connection import database

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="save the Absent records")
    arguments = parser.parse_args()

    with database() as cursor:
        students, reason = attendance_service.missing_students(cursor, date.today())
    if reason:
        print(reason)
    else:
        for _, name, registration_number in students:
            print(f"{name} - {registration_number}")
        print(f"Students without attendance: {len(students)}")
        if arguments.apply:
            saved, _ = attendance_service.mark_absentees(date.today())
            print(f"Recorded as absent: {saved}")
        else:
            print("Nothing was saved. Run again with --apply to record them.")
