"""Create the database, tables, default course and settings. Safe to run again."""
import mysql.connector

import config


def _has_column(cursor, table, column):
    cursor.execute(f"SHOW COLUMNS FROM {table} LIKE %s", (column,))
    return bool(cursor.fetchall())


def setup_database():
    settings = config.database_settings()
    name = settings.pop("database")
    if not name.replace("_", "").isalnum():
        raise SystemExit("MYSQL_DATABASE may only contain letters, numbers and underscores.")

    connection = mysql.connector.connect(**settings)
    cursor = connection.cursor(buffered=True)
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{name}`")
    cursor.execute(f"USE `{name}`")

    for statement in config.SCHEMA_PATH.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            cursor.execute(statement)

    # Columns added since the first version
    for table, column, definition in (
            ("students", "registered_on", "DATE NULL"),
            ("attendance", "source", "VARCHAR(10) NOT NULL DEFAULT 'Face'"),
            *(("courses", field, "VARCHAR(200) NULL") for field in config.COURSE_FIELDS)):
        if not _has_column(cursor, table, column):
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    for key, value in config.DEFAULT_SETTINGS.items():
        cursor.execute(
            "INSERT IGNORE INTO system_settings (setting_name, setting_value) VALUES (%s, %s)",
            (key, value),
        )
    cursor.execute("SELECT setting_name, setting_value FROM system_settings")
    settings = dict(cursor.fetchall())
    cursor.execute("INSERT IGNORE INTO courses (course_name) VALUES (%s)", (settings["course_name"],))
    # A course without its own timetable takes the one that was saved for the whole app.
    cursor.execute(
        "UPDATE courses SET " + ", ".join(f"{field} = %s" for field in config.COURSE_FIELDS)
        + " WHERE lecture_days IS NULL", [settings[field] for field in config.COURSE_FIELDS])

    # Databases from before several courses: every record belongs to the current course.
    if not _has_column(cursor, "attendance", "course_id"):
        cursor.execute("ALTER TABLE attendance ADD COLUMN course_id INT NULL AFTER student_id")
    cursor.execute("SHOW INDEX FROM attendance WHERE Key_name = 'one_per_day'")
    if cursor.fetchall():
        cursor.execute("UPDATE attendance SET course_id = (SELECT course_id FROM courses WHERE course_name = %s)"
                       " WHERE course_id IS NULL", (settings["course_name"],))
        cursor.execute("ALTER TABLE attendance MODIFY course_id INT NOT NULL,"
                       " ADD UNIQUE KEY one_per_course_day (student_id, course_id, attendance_date),"
                       " DROP INDEX one_per_day")
    if not _has_column(cursor, "school_days", "course_id"):
        cursor.execute("ALTER TABLE school_days ADD COLUMN course_id INT NOT NULL DEFAULT 0,"
                       " DROP PRIMARY KEY, ADD PRIMARY KEY (school_date, course_id)")

    connection.commit()
    cursor.close()
    connection.close()


if __name__ == "__main__":
    setup_database()
    print("Database is ready.")
