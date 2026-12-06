from dataclasses import dataclass
import sqlite3

from runs.cutover import read_change
from runs.lifecycle import read_run
from runs.storage import BusinessError


@dataclass(frozen=True)
class ChangeStatus:
    run_id: str
    request_id: str
    source_edition_id: int
    target_edition_id: int
    state: str
    boundary_event_id: str | None


def status(connection: sqlite3.Connection, run_id: str, request_id: str) -> ChangeStatus:
    read_run(connection, run_id)
    change = read_change(connection, run_id, request_id)
    if change is None:
        raise BusinessError('unknown_change', 'no change with that request_id in this rehearsal', 404)
    return ChangeStatus(change.run_id, change.request_id, change.source_edition_id,
                        change.target_edition_id, change.state, change.boundary_event_id)
