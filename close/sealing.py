from dataclasses import dataclass
import sqlite3

from close.entries import build_entries
from close.readiness import check_readiness
from close.snapshots import find_sealed_request, save_book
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
    run.require_open()

    readiness = check_readiness(connection, run_id)
    if not readiness.ready:
        raise BusinessError('not_ready', 'input or a change request is still unresolved', 409)

    snapshot = save_book(connection, run_id, request_id, build_entries(connection, run_id))
    mark_sealed(connection, run_id)
    return SealResult(run_id, request_id, snapshot.book_id)
