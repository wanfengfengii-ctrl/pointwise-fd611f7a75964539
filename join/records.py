"""Persistent cross-station join requests and their local eligibility rules.

Each station keeps its own SQLite database.  A join row is scoped to the run
that lives on this station: on the source station the scope is the source run
(role ``source``), on the receiving/target station the scope is the target run
(role ``target``).  The two stations only exchange the handoff over HTTP.
"""
from dataclasses import dataclass
import json
import sqlite3

from calling.matcher import match_next
from calling.consumption import read_consumption
from input.sequence import find_event
from runs.lifecycle import read_run
from runs.storage import BusinessError
from tables.editions import get_edition


JOIN_FIELDS = ('request_id', 'source_run_id', 'source_event_id',
               'target_run_id', 'target_event_id')
HANDOFF_FIELDS = JOIN_FIELDS + ('source_key',)


@dataclass(frozen=True)
class JoinRecord:
    scope_run_id: str
    request_id: str
    role: str
    other_run_id: str
    source_run_id: str
    target_run_id: str
    source_event_id: str
    target_event_id: str
    state: str  # 'pending' | 'succeeded' | 'rejected'
    params: dict
    response: dict | None


def initialize_join_records(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS join_requests (
            scope_run_id TEXT NOT NULL REFERENCES runs,
            request_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('source', 'target')),
            other_run_id TEXT NOT NULL,
            source_run_id TEXT NOT NULL,
            target_run_id TEXT NOT NULL,
            source_event_id TEXT NOT NULL,
            target_event_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'succeeded', 'rejected')),
            params_json TEXT NOT NULL,
            response_json TEXT,
            PRIMARY KEY (scope_run_id, request_id)
        )
    ''')
    # A pilot round has at most one in-flight join and at most one success.
    connection.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_join
        ON join_requests (scope_run_id) WHERE state = 'pending'
    ''')
    connection.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_succeeded_join
        ON join_requests (scope_run_id) WHERE state = 'succeeded'
    ''')


def _row_to_record(row: sqlite3.Row) -> JoinRecord:
    return JoinRecord(
        row['scope_run_id'], row['request_id'], row['role'], row['other_run_id'],
        row['source_run_id'], row['target_run_id'], row['source_event_id'],
        row['target_event_id'], row['state'], json.loads(row['params_json']),
        json.loads(row['response_json']) if row['response_json'] else None)


def find_join(connection: sqlite3.Connection, scope_run_id: str,
              request_id: str) -> JoinRecord | None:
    row = connection.execute(
        'SELECT * FROM join_requests WHERE scope_run_id = ? AND request_id = ?',
        (scope_run_id, request_id)).fetchone()
    return _row_to_record(row) if row is not None else None


def find_active_join(connection: sqlite3.Connection, scope_run_id: str) -> JoinRecord | None:
    """Return the round's unresolved or already successful join, if any."""
    row = connection.execute('''
        SELECT * FROM join_requests
        WHERE scope_run_id = ? AND state IN ('pending', 'succeeded')
        ORDER BY rowid LIMIT 1
    ''', (scope_run_id,)).fetchone()
    return _row_to_record(row) if row is not None else None


def pending_join_for_run(connection: sqlite3.Connection,
                         run_id: str) -> JoinRecord | None:
    row = connection.execute('''
        SELECT * FROM join_requests
        WHERE scope_run_id = ? AND state = 'pending'
        ORDER BY rowid LIMIT 1
    ''', (run_id,)).fetchone()
    return _row_to_record(row) if row is not None else None


def insert_join(connection: sqlite3.Connection, *, scope_run_id: str, role: str,
                params: dict, state: str = 'pending',
                response: dict | None = None) -> JoinRecord:
    other_run_id = params['target_run_id'] if role == 'source' else params['source_run_id']
    connection.execute('''
        INSERT INTO join_requests (
            scope_run_id, request_id, role, other_run_id,
            source_run_id, target_run_id, source_event_id, target_event_id,
            state, params_json, response_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (scope_run_id, params['request_id'], role, other_run_id,
          params['source_run_id'], params['target_run_id'],
          params['source_event_id'], params['target_event_id'], state,
          json.dumps(params, ensure_ascii=False),
          json.dumps(response, ensure_ascii=False) if response is not None else None))
    record = find_join(connection, scope_run_id, params['request_id'])
    if record is None:  # pragma: no cover - the insert just succeeded
        raise RuntimeError('join record insert did not persist')
    return record


def update_join_state(connection: sqlite3.Connection, record: JoinRecord,
                      state: str, response: dict | None) -> None:
    connection.execute('''
        UPDATE join_requests SET state = ?, response_json = ?
        WHERE scope_run_id = ? AND request_id = ?
    ''', (state,
          json.dumps(response, ensure_ascii=False) if response is not None else None,
          record.scope_run_id, record.request_id))


def error_envelope(error: str, message: str, status: int = 409) -> dict:
    return {'error': error, 'message': message, 'status': status}


def raise_stored_error(record: JoinRecord) -> None:
    response = record.response or error_envelope(
        'join_conflict', 'the join request was definitively refused')
    raise BusinessError(response.get('error', 'join_conflict'),
                        response.get('message', 'the join request was refused'),
                        response.get('status', 409))


def require_pilot_open_run(connection: sqlite3.Connection, run_id: str) -> object:
    run = read_run(connection, run_id)
    if not run.join_enabled:
        raise BusinessError('join_disabled',
                            'that round was not opened with join_enabled: true', 409)
    run.require_open()
    return run


def require_unique_pending_key(connection: sqlite3.Connection, run_id: str,
                               event_id: str):
    """The named original key must be the round's one key still awaiting续键.

    It has to be a key event at the consumption frontier, not yet formally
    consumed, and the only unconsumed key event in the round.
    """
    event = find_event(connection, run_id, event_id)
    if event is None or event.kind != 'key' or not event.key:
        raise BusinessError('join_not_eligible',
                            'the named original key is not a key event of that round', 409)
    consumed_position = read_consumption(connection, run_id).position
    if event.position <= consumed_position:
        raise BusinessError('join_not_eligible',
                            'the named key was already formally consumed on this station', 409)
    if event.position != consumed_position + 1:
        raise BusinessError('join_not_eligible',
                            'the named key is not at the pending frontier of that round', 409)
    count = connection.execute(
        "SELECT COUNT(*) AS n FROM key_events WHERE run_id = ? AND kind = 'key' "
        'AND position > ?', (run_id, consumed_position)).fetchone()['n']
    if count != 1:
        raise BusinessError('join_not_eligible',
                            'the named key must be the unique key still awaiting continuation',
                            409)
    return event


def resolve_target_join_call(connection: sqlite3.Connection, target_run_id: str,
                             target_event, source_key: str):
    """Settle the ordered (target key, source key) pair on the target table.

    The pair is treated as a finite sequence (no segment end or third key can
    arrive), reusing the project's longest-match rule via ``ended=True``.
    """
    run = read_run(connection, target_run_id)
    edition = get_edition(connection, run.current_edition_id)
    if edition is None:
        raise RuntimeError('rehearsal refers to a missing frozen edition')
    decision = match_next(edition.definitions,
                          (target_event.key, source_key), ended=True)
    if decision.kind != 'matched' or decision.length < 1:
        raise BusinessError(
            'join_not_eligible',
            'the ordered target-then-source keys do not settle as one call on the '
            'target fixed table without a segment end or another key', 409)
    return edition, decision


def batch_held_by_pending_join(connection: sqlite3.Connection, run_id: str,
                               events: object) -> None:
    """Hold a /keys batch while this round has an unresolved join.

    A batch whose every event id is an already accepted event is a same-
    parameter replay and keeps its original receipt.  Any batch containing a
    new event is rejected with 202 before a single event is admitted.
    """
    if pending_join_for_run(connection, run_id) is None:
        return
    if not isinstance(events, list):
        return  # admission reports the shape error
    for raw in events:
        if not isinstance(raw, dict):
            return  # admission reports the shape error
        event_id = raw.get('event_id')
        if not isinstance(event_id, str) or not event_id:
            return  # admission reports the request error
        if find_event(connection, run_id, event_id) is None:
            raise BusinessError(
                'join_pending',
                'a cross-station join for this round is unresolved; the new key batch '
                'is held and no event in the batch is accepted', 202)


def list_source_exports(connection: sqlite3.Connection, run_id: str) -> tuple[dict, ...]:
    rows = connection.execute('''
        SELECT * FROM join_requests
        WHERE scope_run_id = ? AND role = 'source' AND state = 'succeeded'
        ORDER BY rowid
    ''', (run_id,)).fetchall()
    exports = []
    for row in rows:
        record = _row_to_record(row)
        call = (record.response or {}).get('call') or {}
        exports.append({
            'request_id': record.request_id,
            'source': {'run_id': record.source_run_id, 'event_id': record.source_event_id},
            'target': {'run_id': record.target_run_id, 'event_id': record.target_event_id},
            'call_no': call.get('call_no'),
        })
    return tuple(exports)
