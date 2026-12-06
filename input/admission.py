from dataclasses import dataclass
import sqlite3
from typing import Callable

from input.receipts import EventReceipt, read_event_receipt, save_event_receipt
from input.sequence import KeyEvent, append_event, find_event
from join.records import batch_held_by_pending_join
from runs.lifecycle import read_run
from runs.storage import BusinessError, require_text


@dataclass(frozen=True)
class AdmissionResult:
    run_id: str
    receipts: tuple[EventReceipt, ...]


def _parse_event(raw: object) -> tuple[str, str, str | None]:
    if not isinstance(raw, dict):
        raise BusinessError('invalid_request', 'each event must be an object')
    kind = raw.get('kind')
    if kind == 'key' and raw.keys() == {'event_id', 'kind', 'key'}:
        return require_text(raw['event_id'], 'event_id'), kind, require_text(raw['key'], 'key')
    if kind == 'end' and raw.keys() == {'event_id', 'kind'}:
        return require_text(raw['event_id'], 'event_id'), kind, None
    raise BusinessError('invalid_request', 'expected a key event or a segment end')


def submit_events(connection: sqlite3.Connection, run_id: str, events: object,
                  settle: Callable[[KeyEvent], EventReceipt]) -> AdmissionResult:
    run = read_run(connection, run_id)
    if not isinstance(events, list):
        raise BusinessError('invalid_request', 'events must be an array')

    # Validate every event shape first so malformed batches keep their 400
    # even when a join hold is active.
    for raw in events:
        _parse_event(raw)

    # While a cross-station join is unresolved for this round, a batch that
    # introduces any new event is held wholesale (HTTP 202); pure same-number
    # replays fall through and keep returning their first receipts.
    batch_held_by_pending_join(connection, run_id, events)

    receipts = []
    for raw in events:
        event_id, kind, key = _parse_event(raw)
        previous = find_event(connection, run_id, event_id)
        if previous is not None:
            if (previous.kind, previous.key) != (kind, key):
                raise BusinessError('event_conflict', 'event_id already names a different event', 409)
            receipts.append(read_event_receipt(connection, run_id, event_id))
            continue

        run.require_open()
        event = append_event(connection, run_id, event_id, kind, key)
        receipt = settle(event)
        save_event_receipt(connection, run_id, receipt)
        receipts.append(receipt)
    return AdmissionResult(run_id, tuple(receipts))
