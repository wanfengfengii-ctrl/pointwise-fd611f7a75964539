from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True)
class KeyEvent:
    event_id: str
    position: int
    kind: str
    key: str | None


def initialize_events(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS key_events (
            run_id TEXT NOT NULL REFERENCES runs,
            position INTEGER NOT NULL CHECK (position > 0),
            event_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            key TEXT,
            PRIMARY KEY (run_id, position),
            UNIQUE (run_id, event_id),
            CHECK ((kind = 'key' AND key IS NOT NULL) OR (kind = 'end' AND key IS NULL))
        )
    ''')


def event_from_row(row: sqlite3.Row) -> KeyEvent:
    return KeyEvent(row['event_id'], row['position'], row['kind'], row['key'])


def latest_position(connection: sqlite3.Connection, run_id: str) -> int:
    row = connection.execute(
        'SELECT COALESCE(MAX(position), 0) AS position FROM key_events WHERE run_id = ?', (run_id,)
    ).fetchone()
    return row['position']


def append_event(connection: sqlite3.Connection, run_id: str, event_id: str,
                 kind: str, key: str | None) -> KeyEvent:
    position = latest_position(connection, run_id) + 1
    connection.execute('''
        INSERT INTO key_events (run_id, position, event_id, kind, key) VALUES (?, ?, ?, ?, ?)
    ''', (run_id, position, event_id, kind, key))
    return KeyEvent(event_id, position, kind, key)


def find_event(connection: sqlite3.Connection, run_id: str, event_id: str) -> KeyEvent | None:
    row = connection.execute(
        'SELECT * FROM key_events WHERE run_id = ? AND event_id = ?', (run_id, event_id)
    ).fetchone()
    return event_from_row(row) if row is not None else None
