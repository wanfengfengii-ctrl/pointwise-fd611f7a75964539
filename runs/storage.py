from contextlib import contextmanager
import sqlite3


class BusinessError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def require_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise BusinessError('invalid_request', f'{label} must be a nonempty string')
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise BusinessError('invalid_request', f'{label} must be valid Unicode') from error
    return value


@contextmanager
def open_store(path):
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection
    finally:
        connection.close()


@contextmanager
def write_transaction(connection: sqlite3.Connection):
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
