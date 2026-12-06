import sqlite3

from close.snapshots import RunBook, find_book
from runs.storage import BusinessError


def book(connection: sqlite3.Connection, book_id: int) -> RunBook:
    snapshot = find_book(connection, book_id)
    if snapshot is None:
        raise BusinessError('unknown_book', 'no sealed book with that book_id', 404)
    return snapshot
