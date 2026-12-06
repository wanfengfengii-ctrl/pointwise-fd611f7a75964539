from dataclasses import dataclass
import sqlite3

from runs.lifecycle import read_run, set_current_edition
from runs.storage import BusinessError
from tables.editions import get_edition


@dataclass(frozen=True)
class ChangeRequest:
    run_id: str
    request_id: str
    source_edition_id: int
    target_edition_id: int
    state: str
    boundary_event_id: str | None


def initialize_changes(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS changes (
            run_id TEXT NOT NULL REFERENCES runs,
            request_id TEXT NOT NULL,
            source_edition_id INTEGER NOT NULL REFERENCES editions,
            target_edition_id INTEGER NOT NULL REFERENCES editions,
            state TEXT NOT NULL CHECK (state IN ('pending', 'applied')),
            boundary_event_id TEXT,
            PRIMARY KEY (run_id, request_id),
            FOREIGN KEY (run_id, boundary_event_id) REFERENCES key_events (run_id, event_id),
            CHECK (state <> 'pending' OR boundary_event_id IS NULL)
        )
    ''')
    connection.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_change
        ON changes (run_id) WHERE state = 'pending'
    ''')


def read_change(connection: sqlite3.Connection, run_id: str, request_id: str) -> ChangeRequest | None:
    row = connection.execute(
        'SELECT * FROM changes WHERE run_id = ? AND request_id = ?', (run_id, request_id)
    ).fetchone()
    return ChangeRequest(**dict(row)) if row is not None else None


def read_pending_change(connection: sqlite3.Connection, run_id: str) -> ChangeRequest | None:
    row = connection.execute(
        "SELECT * FROM changes WHERE run_id = ? AND state = 'pending'", (run_id,)
    ).fetchone()
    return ChangeRequest(**dict(row)) if row is not None else None


def request_change(connection: sqlite3.Connection, run_id: str, request_id: str,
                   target_edition_id: int, *, waiting: bool,
                   last_key_id: str | None) -> ChangeRequest:
    run = read_run(connection, run_id)
    if run.join_enabled:
        raise BusinessError('change_conflict',
                            'pilot join rounds keep their frozen key table; /change is disabled', 409)
    previous = read_change(connection, run_id, request_id)
    if previous is not None:
        if target_edition_id != previous.target_edition_id:
            raise BusinessError('change_conflict', 'request_id already names another target', 409)
        return previous

    run.require_open()
    if get_edition(connection, target_edition_id) is None:
        raise BusinessError('unknown_edition', 'no frozen edition with that target_edition_id', 404)
    if read_pending_change(connection, run_id) is not None:
        raise BusinessError('change_pending', 'another change is awaiting a key boundary', 409)

    state = 'pending' if waiting else 'applied'
    boundary = None if waiting else last_key_id
    connection.execute('''
        INSERT INTO changes (run_id, request_id, source_edition_id, target_edition_id,
                             state, boundary_event_id)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (run_id, request_id, run.current_edition_id, target_edition_id, state, boundary))
    if state == 'applied':
        set_current_edition(connection, run_id, target_edition_id)
    return ChangeRequest(run_id, request_id, run.current_edition_id, target_edition_id, state, boundary)


def apply_pending_change(connection: sqlite3.Connection, run_id: str,
                         source_edition_id: int, consumed_key_id: str) -> None:
    pending = read_pending_change(connection, run_id)
    if pending is None:
        return
    if pending.source_edition_id != source_edition_id or not consumed_key_id:
        raise RuntimeError('pending change must settle on a consumed key of its source edition')
    connection.execute('''
        UPDATE changes SET state = 'applied', boundary_event_id = ?
        WHERE run_id = ? AND request_id = ? AND state = 'pending'
    ''', (consumed_key_id, run_id, pending.request_id))
    set_current_edition(connection, run_id, pending.target_edition_id)
