from dataclasses import asdict
from pathlib import Path

from calling.consumption import initialize_consumption, read_consumption
from calling.dispatch import advance_calls, has_waiting_prefix
from calling.receipts import initialize_call_records, read_call, read_unrecognized
from close.retrieval import book as retrieve_book
from close.sealing import seal as seal_run
from close.snapshots import initialize_books
from input.admission import submit_events
from input.receipts import EventReceipt, initialize_event_receipts
from input.sequence import KeyEvent, initialize_events
from runs.cutover import initialize_changes, request_change
from runs.lifecycle import initialize_runs
from runs.opening import open_run
from runs.status import status as change_status
from runs.storage import BusinessError, open_store, require_text, write_transaction
from tables.drafts import build_draft
from tables.editions import freeze as freeze_draft, initialize_editions
from tables.preview import preview as preview_draft
from tables.validation import InvalidKeyTable


def initialize_store(path: str | Path) -> None:
    with open_store(path) as connection, write_transaction(connection):
        initialize_editions(connection)
        initialize_runs(connection)
        initialize_events(connection)
        initialize_changes(connection)
        initialize_consumption(connection)
        initialize_call_records(connection)
        initialize_event_receipts(connection)
        initialize_books(connection)


def _draft(definitions):
    try:
        return build_draft(definitions)
    except ValueError as error:
        raise InvalidKeyTable(str(error)) from error


def _positive_id(value: object, label: str) -> int:
    if type(value) is not int or not 0 < value <= (1 << 63) - 1:
        raise BusinessError('invalid_request', f'{label} must be a positive SQLite integer')
    return value


def _preview_events(events: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(events, list):
        raise BusinessError('invalid_request', 'events must be an array')
    parsed = []
    event_ids = set()
    for event in events:
        if not isinstance(event, dict) or event.keys() != {'event_id', 'key'}:
            raise BusinessError('invalid_request', 'each preview event must contain event_id and key')
        event_id = require_text(event['event_id'], 'event_id')
        if event_id in event_ids:
            raise BusinessError('invalid_request', 'duplicate preview event_id')
        event_ids.add(event_id)
        parsed.append((event_id, require_text(event['key'], 'key')))
    return tuple(parsed)


def _event_response(connection, run_id: str, receipt: EventReceipt) -> dict:
    return {
        'event_id': receipt.event_id,
        'position': receipt.position,
        'calls': [asdict(read_call(connection, run_id, number)) for number in receipt.call_numbers],
        'unrecognized': [asdict(read_unrecognized(connection, run_id, event_id))
                         for event_id in receipt.unrecognized_ids],
    }


class CueService:
    def __init__(self, path: str | Path):
        self.path = path

    def preview(self, definitions, events) -> dict:
        return asdict(preview_draft(_draft(definitions), _preview_events(events)))

    def freeze(self, definitions) -> dict:
        draft = _draft(definitions)
        with open_store(self.path) as connection, write_transaction(connection):
            edition = freeze_draft(connection, draft)
            return {'edition_id': edition.edition_id}

    def open(self, run_id, edition_id) -> dict:
        run_id = require_text(run_id, 'run_id')
        edition_id = _positive_id(edition_id, 'edition_id')
        with open_store(self.path) as connection, write_transaction(connection):
            return asdict(open_run(connection, run_id, edition_id))

    def keys(self, run_id, events) -> dict:
        run_id = require_text(run_id, 'run_id')
        with open_store(self.path) as connection, write_transaction(connection):
            def settle(event: KeyEvent) -> EventReceipt:
                result = advance_calls(connection, run_id)
                return EventReceipt(event.event_id, event.position, result.call_numbers,
                                    result.unrecognized_ids)

            result = submit_events(connection, run_id, events, settle)
            return {
                'run_id': result.run_id,
                'receipts': [_event_response(connection, run_id, receipt) for receipt in result.receipts],
            }

    def change(self, run_id, request_id, target_edition_id) -> dict:
        run_id = require_text(run_id, 'run_id')
        request_id = require_text(request_id, 'request_id')
        target = _positive_id(target_edition_id, 'target_edition_id')
        with open_store(self.path) as connection, write_transaction(connection):
            request = request_change(
                connection, run_id, request_id, target,
                waiting=has_waiting_prefix(connection, run_id),
                last_key_id=read_consumption(connection, run_id).last_key_id,
            )
            return asdict(request)

    def status(self, run_id, request_id) -> dict:
        run_id = require_text(run_id, 'run_id')
        request_id = require_text(request_id, 'request_id')
        with open_store(self.path) as connection:
            return asdict(change_status(connection, run_id, request_id))

    def seal(self, run_id, request_id) -> dict:
        run_id = require_text(run_id, 'run_id')
        request_id = require_text(request_id, 'request_id')
        with open_store(self.path) as connection, write_transaction(connection):
            return asdict(seal_run(connection, run_id, request_id))

    def book(self, book_id) -> dict:
        book_id = _positive_id(book_id, 'book_id')
        with open_store(self.path) as connection:
            return asdict(retrieve_book(connection, book_id))
