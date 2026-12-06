from dataclasses import dataclass
import sqlite3

from runs.lifecycle import create_run
from runs.storage import BusinessError
from tables.editions import get_edition


@dataclass(frozen=True)
class OpenResult:
    run_id: str
    current_edition_id: int


def open_run(connection: sqlite3.Connection, run_id: str, edition_id: int,
             join_enabled: bool = False) -> OpenResult:
    if get_edition(connection, edition_id) is None:
        raise BusinessError('unknown_edition', 'no frozen edition with that edition_id', 404)
    run = create_run(connection, run_id, edition_id, join_enabled)
    return OpenResult(run.run_id, run.current_edition_id)
