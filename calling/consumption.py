from dataclasses import dataclass
import sqlite3

from input.sequence import KeyEvent


@dataclass(frozen=True)
class ConsumptionState:
    position: int
    last_key_id: str | None


def initialize_consumption(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS consumption (
            run_id TEXT PRIMARY KEY NOT NULL REFERENCES runs,
            position INTEGER NOT NULL,
            last_key_id TEXT,
            FOREIGN KEY (run_id, position) REFERENCES key_events (run_id, position),
            FOREIGN KEY (run_id, last_key_id) REFERENCES key_events (run_id, event_id)
        )
    ''')


def read_consumption(connection: sqlite3.Connection, run_id: str) -> ConsumptionState:
    row = connection.execute(
        'SELECT position, last_key_id FROM consumption WHERE run_id = ?', (run_id,)
    ).fetchone()
    return ConsumptionState(**dict(row)) if row is not None else ConsumptionState(0, None)


def _advance(connection: sqlite3.Connection, run_id: str, state: ConsumptionState) -> None:
    connection.execute('''
        INSERT INTO consumption (run_id, position, last_key_id) VALUES (?, ?, ?)
        ON CONFLICT (run_id) DO UPDATE SET position = excluded.position,
                                           last_key_id = excluded.last_key_id
    ''', (run_id, state.position, state.last_key_id))


def commit_key_span(connection: sqlite3.Connection, run_id: str,
                    keys: tuple[KeyEvent, ...]) -> ConsumptionState:
    current = read_consumption(connection, run_id)
    if not keys or any(key.kind != 'key' or key.position != position
                       for position, key in enumerate(keys, start=current.position + 1)):
        raise RuntimeError('key consumption must be a nonempty span starting at the next event')
    state = ConsumptionState(keys[-1].position, keys[-1].event_id)
    _advance(connection, run_id, state)
    return state


def commit_segment_end(connection: sqlite3.Connection, run_id: str,
                       event: KeyEvent) -> ConsumptionState:
    current = read_consumption(connection, run_id)
    if event.kind != 'end' or event.position != current.position + 1:
        raise RuntimeError('a segment can only end after all its keys are consumed')
    state = ConsumptionState(event.position, current.last_key_id)
    _advance(connection, run_id, state)
    return state
