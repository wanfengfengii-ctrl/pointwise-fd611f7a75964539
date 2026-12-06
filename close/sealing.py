from dataclasses import dataclass
import sqlite3

from close.entries import build_entries
from close.readiness import check_readiness
from close.snapshots import find_sealed_request, save_book
from join.records import pending_join_for_run
from runs.lifecycle import mark_sealed, read_run
from runs.storage import BusinessError


@dataclass(frozen=True)
class SealResult:
    run_id: str
    request_id: str
    book_id: int


def seal(connection: sqlite3.Connection, run_id: str, request_id: str) -> SealResult:
    run = read_run(connection, run_id)
    original = find_sealed_request(connection, run_id, request_id)
    if original is not None:
        return SealResult(run_id, request_id, original.book_id)
    if pending_join_for_run(connection, run_id) is not None:
        # The first seal attempt while a contested join is unresolved is held;
        # no formal book is created.  Same-request replay after sealing still
        # reaches the original book above.
        raise BusinessError('join_pending',
                            'a cross-station join for this round is unresolved; sealing is held',
                            202)
    run.require_open()

    readiness = check_readiness(connection, run_id)
    if not readiness.ready:
        raise BusinessError('not_ready', 'input or a change request is still unresolved', 409)

    snapshot = save_book(connection, run_id, request_id, build_entries(connection, run_id))
    mark_sealed(connection, run_id)
    return SealResult(run_id, request_id, snapshot.book_id)
