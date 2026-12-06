from dataclasses import dataclass
import sqlite3

from runs.storage import BusinessError


@dataclass(frozen=True)
class RunState:
    run_id: str
    initial_edition_id: int
    current_edition_id: int
    sealed: bool

    def require_open(self) -> None:
        if self.sealed:
            raise BusinessError('run_sealed', 'the rehearsal is already sealed', 409)


def initialize_runs(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY NOT NULL,
            initial_edition_id INTEGER NOT NULL REFERENCES editions,
            current_edition_id INTEGER NOT NULL REFERENCES editions,
            sealed INTEGER NOT NULL DEFAULT 0 CHECK (sealed IN (0, 1))
        )
    ''')


def create_run(connection: sqlite3.Connection, run_id: str, edition_id: int) -> RunState:
    cursor = connection.execute('''
        INSERT INTO runs (run_id, initial_edition_id, current_edition_id)
        VALUES (?, ?, ?) ON CONFLICT (run_id) DO NOTHING
    ''', (run_id, edition_id, edition_id))
    if cursor.rowcount != 1:
        raise BusinessError('run_exists', 'that rehearsal is already open or sealed', 409)
    return RunState(run_id, edition_id, edition_id, False)


def read_run(connection: sqlite3.Connection, run_id: str) -> RunState:
    row = connection.execute('SELECT * FROM runs WHERE run_id = ?', (run_id,)).fetchone()
    if row is None:
        raise BusinessError('unknown_run', 'no rehearsal with that run_id', 404)
    return RunState(run_id, row['initial_edition_id'], row['current_edition_id'], bool(row['sealed']))


def set_current_edition(connection: sqlite3.Connection, run_id: str, edition_id: int) -> None:
    connection.execute(
        'UPDATE runs SET current_edition_id = ? WHERE run_id = ?', (edition_id, run_id)
    )


def mark_sealed(connection: sqlite3.Connection, run_id: str) -> None:
    connection.execute('UPDATE runs SET sealed = 1 WHERE run_id = ?', (run_id,))
