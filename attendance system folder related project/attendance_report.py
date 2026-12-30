"""Write every attendance record to attendance_report.csv."""
import config
import attendance_service
from database.db_connection import database

if __name__ == "__main__":
    with database() as cursor:
        rows = attendance_service.records(cursor)
    target = config.ROOT / "attendance_report.csv"
    target.write_text(attendance_service.to_csv(rows), encoding="utf-8", newline="")
    print(f"{len(rows)} records written to {target.name}")
