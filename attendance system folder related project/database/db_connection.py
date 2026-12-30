from contextlib import contextmanager

import mysql.connector

import config


def connect_database():
    """Open a new connection. Raises mysql.connector.Error if MySQL is unreachable."""
    return mysql.connector.connect(**config.database_settings(), connection_timeout=5)


@contextmanager
def database():
    """Yield a cursor; commit on success, roll back on any error, always close."""
    connection = connect_database()
    cursor = connection.cursor(buffered=True)
    try:
        yield cursor
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()
