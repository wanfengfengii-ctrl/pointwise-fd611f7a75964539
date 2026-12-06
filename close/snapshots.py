from dataclasses import dataclass
import json
import sqlite3

from close.entries import BookEntry, entry_as_dict


@dataclass(frozen=True)
class RunBook:
    book_id: int
    run_id: str
    request_id: str
    entries: tuple[BookEntry, ...]


def initialize_books(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS run_books (
            book_id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL UNIQUE REFERENCES runs,
            request_id TEXT NOT NULL,
            entries TEXT NOT NULL
        )
    ''')


def _decode_book(row: sqlite3.Row) -> RunBook:
    entries = tuple(
        BookEntry(entry['call_no'], entry['prompt'], entry['edition_id'],
                  tuple(entry['event_ids']),
                  tuple(entry.get('origins') or ()))
        for entry in json.loads(row['entries']))
    return RunBook(row['book_id'], row['run_id'], row['request_id'], entries)


def save_book(connection: sqlite3.Connection, run_id: str, request_id: str,
              entries: tuple[BookEntry, ...]) -> RunBook:
    cursor = connection.execute('''
        INSERT INTO run_books (run_id, request_id, entries) VALUES (?, ?, ?)
    ''', (run_id, request_id,
          json.dumps([entry_as_dict(entry) for entry in entries], ensure_ascii=False)))
    return RunBook(cursor.lastrowid, run_id, request_id, entries)


def find_book(connection: sqlite3.Connection, book_id: int) -> RunBook | None:
    row = connection.execute('SELECT * FROM run_books WHERE book_id = ?', (book_id,)).fetchone()
    return _decode_book(row) if row is not None else None


def find_sealed_request(connection: sqlite3.Connection, run_id: str, request_id: str) -> RunBook | None:
    row = connection.execute(
        'SELECT * FROM run_books WHERE run_id = ? AND request_id = ?', (run_id, request_id)
    ).fetchone()
    return _decode_book(row) if row is not None else None
