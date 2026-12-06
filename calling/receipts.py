from dataclasses import dataclass
import json
import sqlite3

from input.sequence import KeyEvent
from runs.lifecycle import ensure_column


@dataclass(frozen=True)
class ActualCall:
    call_no: int
    prompt: str
    edition_id: int
    event_ids: tuple[str, ...]


@dataclass(frozen=True)
class UnrecognizedKey:
    event_id: str
    key: str
    edition_id: int


def initialize_call_records(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS actual_calls (
            run_id TEXT NOT NULL REFERENCES runs,
            call_no INTEGER NOT NULL CHECK (call_no > 0),
            prompt TEXT NOT NULL,
            edition_id INTEGER NOT NULL REFERENCES editions,
            event_ids TEXT NOT NULL,
            origins TEXT,
            PRIMARY KEY (run_id, call_no)
        )
    ''')
    ensure_column(connection, 'actual_calls', 'origins', 'TEXT')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS unrecognized_keys (
            run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            edition_id INTEGER NOT NULL REFERENCES editions,
            PRIMARY KEY (run_id, event_id),
            FOREIGN KEY (run_id, event_id) REFERENCES key_events (run_id, event_id)
        )
    ''')


def _decode_call(row: sqlite3.Row) -> ActualCall:
    return ActualCall(row['call_no'], row['prompt'], row['edition_id'],
                      tuple(json.loads(row['event_ids'])))


def append_call(connection: sqlite3.Connection, run_id: str, edition_id: int,
                prompt: str, event_ids: tuple[str, ...],
                origins: tuple[dict, ...] | None = None) -> ActualCall:
    row = connection.execute('''
        SELECT COALESCE(MAX(call_no), 0) + 1 AS next_number FROM actual_calls WHERE run_id = ?
    ''', (run_id,)).fetchone()
    number = row['next_number']
    connection.execute('''
        INSERT INTO actual_calls (run_id, call_no, prompt, edition_id, event_ids, origins)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (run_id, number, prompt, edition_id, json.dumps(event_ids),
          json.dumps(origins, ensure_ascii=False) if origins is not None else None))
    return ActualCall(number, prompt, edition_id, event_ids)


def read_call_origins(connection: sqlite3.Connection, run_id: str,
                      call_no: int) -> tuple[dict, ...]:
    row = connection.execute(
        'SELECT origins FROM actual_calls WHERE run_id = ? AND call_no = ?',
        (run_id, call_no)).fetchone()
    if row is None or not row['origins']:
        return ()
    return tuple(json.loads(row['origins']))


def append_unrecognized(connection: sqlite3.Connection, run_id: str, edition_id: int,
                        event: KeyEvent) -> UnrecognizedKey:
    connection.execute('''
        INSERT INTO unrecognized_keys (run_id, event_id, edition_id) VALUES (?, ?, ?)
    ''', (run_id, event.event_id, edition_id))
    return UnrecognizedKey(event.event_id, event.key, edition_id)


def read_call(connection: sqlite3.Connection, run_id: str, call_no: int) -> ActualCall:
    row = connection.execute(
        'SELECT * FROM actual_calls WHERE run_id = ? AND call_no = ?', (run_id, call_no)
    ).fetchone()
    if row is None:
        raise RuntimeError('receipt refers to a missing call')
    return _decode_call(row)


def read_calls(connection: sqlite3.Connection, run_id: str) -> tuple[ActualCall, ...]:
    rows = connection.execute(
        'SELECT * FROM actual_calls WHERE run_id = ? ORDER BY call_no', (run_id,)
    )
    return tuple(_decode_call(row) for row in rows)


def read_unrecognized(connection: sqlite3.Connection, run_id: str, event_id: str) -> UnrecognizedKey:
    row = connection.execute('''
        SELECT events.key, marks.edition_id
        FROM unrecognized_keys AS marks JOIN key_events AS events USING (run_id, event_id)
        WHERE marks.run_id = ? AND marks.event_id = ?
    ''', (run_id, event_id)).fetchone()
    if row is None:
        raise RuntimeError('receipt refers to a missing unrecognized key')
    return UnrecognizedKey(event_id, row['key'], row['edition_id'])
