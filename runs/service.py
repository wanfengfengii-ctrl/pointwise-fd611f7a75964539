from dataclasses import asdict
from pathlib import Path
import os

from calling.consumption import (initialize_consumption, read_consumption,
                                 commit_key_span)
from calling.dispatch import advance_calls, has_waiting_prefix
from calling.receipts import (append_call as append_join_call,
                              initialize_call_records, read_call,
                              read_unrecognized)
from close.entries import entry_as_dict
from close.retrieval import book as retrieve_book
from close.sealing import seal as seal_run
from close.snapshots import initialize_books
from input.admission import submit_events
from input.receipts import EventReceipt, initialize_event_receipts
from input.sequence import KeyEvent, initialize_events
from join.peer import PeerUnreachable, post_handoff
from join.records import (error_envelope, find_active_join, find_join,
                          initialize_join_records, insert_join,
                          list_source_exports, raise_stored_error,
                          require_pilot_open_run, require_unique_pending_key,
                          resolve_target_join_call, update_join_state)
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
        initialize_join_records(connection)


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
    def __init__(self, path: str | Path, peer_url: str | None = None):
        self.path = path
        self.peer_url = peer_url if peer_url is not None else os.environ.get('CUE_PEER_URL')

    def preview(self, definitions, events) -> dict:
        return asdict(preview_draft(_draft(definitions), _preview_events(events)))

    def freeze(self, definitions) -> dict:
        draft = _draft(definitions)
        with open_store(self.path) as connection, write_transaction(connection):
            edition = freeze_draft(connection, draft)
            return {'edition_id': edition.edition_id}

    def open(self, run_id, edition_id, join_enabled=False) -> dict:
        run_id = require_text(run_id, 'run_id')
        edition_id = _positive_id(edition_id, 'edition_id')
        if join_enabled is None:
            join_enabled = False
        if not isinstance(join_enabled, bool):
            raise BusinessError('invalid_request', 'join_enabled must be a JSON boolean')
        with open_store(self.path) as connection, write_transaction(connection):
            return asdict(open_run(connection, run_id, edition_id, join_enabled))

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
            snapshot = retrieve_book(connection, book_id)
            entries = [entry_as_dict(entry) for entry in snapshot.entries]
            exports = list_source_exports(connection, snapshot.run_id)
        response = {
            'book_id': snapshot.book_id,
            'run_id': snapshot.run_id,
            'request_id': snapshot.request_id,
            'entries': entries,
        }
        if exports:
            response['exports'] = [dict(export) for export in exports]
        return response

    # ------------------------------------------------------------------ join

    def join(self, request_id, source_run_id, source_event_id,
             target_run_id, target_event_id) -> dict:
        request_id = require_text(request_id, 'request_id')
        source_run_id = require_text(source_run_id, 'source_run_id')
        source_event_id = require_text(source_event_id, 'source_event_id')
        target_run_id = require_text(target_run_id, 'target_run_id')
        target_event_id = require_text(target_event_id, 'target_event_id')
        params = {
            'request_id': request_id,
            'source_run_id': source_run_id,
            'source_event_id': source_event_id,
            'target_run_id': target_run_id,
            'target_event_id': target_event_id,
        }
        return self._join_on_source(params)

    def join_query(self, source_run_id, target_run_id, request_id) -> dict:
        source_run_id = require_text(source_run_id, 'source_run_id')
        target_run_id = require_text(target_run_id, 'target_run_id')
        request_id = require_text(request_id, 'request_id')
        with open_store(self.path) as connection:
            record = find_join(connection, source_run_id, request_id)
            if record is None:
                raise BusinessError('unknown_join',
                                    'no join request with that request_id in this source round', 404)
            if record.params.get('target_run_id') != target_run_id:
                raise BusinessError('join_conflict',
                                    'the query target_run_id does not match the recorded request', 409)
            if record.state == 'succeeded':
                return record.response
            if record.state == 'rejected':
                raise_stored_error(record)
            raise BusinessError('join_pending',
                                'the join was accepted and its result is still being verified', 202)

    def join_handoff(self, request_id, source_run_id, source_event_id, source_key,
                      target_run_id, target_event_id) -> dict:
        request_id = require_text(request_id, 'request_id')
        source_run_id = require_text(source_run_id, 'source_run_id')
        source_event_id = require_text(source_event_id, 'source_event_id')
        source_key = require_text(source_key, 'source_key')
        target_run_id = require_text(target_run_id, 'target_run_id')
        target_event_id = require_text(target_event_id, 'target_event_id')
        params = {
            'request_id': request_id,
            'source_run_id': source_run_id,
            'source_event_id': source_event_id,
            'target_run_id': target_run_id,
            'target_event_id': target_event_id,
        }
        with open_store(self.path) as connection, write_transaction(connection):
            require_pilot_open_run(connection, target_run_id)
            existing = find_join(connection, target_run_id, request_id)
            if existing is not None and existing.params != params:
                raise BusinessError('join_conflict',
                                   'request_id already names different join parameters', 409)
            if existing is not None and existing.state == 'succeeded':
                # Lost-answer / reopen replay: return the same call.
                return existing.response
            if existing is not None and existing.state == 'rejected':
                raise_stored_error(existing)
            if existing is None and find_active_join(connection, target_run_id) is not None:
                raise BusinessError('join_conflict',
                                    'this target round already has an in-progress or completed join',
                                    409)

            target_event = require_unique_pending_key(
                connection, target_run_id, target_event_id)
            edition, decision = resolve_target_join_call(
                connection, target_run_id, target_event, source_key)
            origins = (
                {'run_id': target_run_id, 'event_id': target_event_id},
                {'run_id': source_run_id, 'event_id': source_event_id},
            )
            call = append_join_call(connection, target_run_id, edition.edition_id,
                                    decision.prompt, (target_event.event_id,), origins)
            # The receiving station formally consumes its own named key;
            # the source key is consumed on the source station instead.
            commit_key_span(connection, target_run_id, (target_event,))
            call_payload = {
                'call_no': call.call_no,
                'prompt': call.prompt,
                'edition_id': call.edition_id,
                'event_ids': list(call.event_ids),
                'origins': [dict(origin) for origin in origins],
            }
            envelope = {'request_id': request_id, 'call': call_payload}
            if existing is None:
                insert_join(connection, scope_run_id=target_run_id, role='target',
                            params=params, state='succeeded', response=envelope)
            else:
                update_join_state(connection, existing, 'succeeded', envelope)
            return envelope

    # ----------------------------------------------------- source-side saga

    def _begin_source_join(self, params: dict):
        """Durable first phase.

        Returns ``('replay', response)`` for a terminal success,
        ``('refuse', error)`` for a terminal/deterministic refusal, or
        ``('attempt', source_key)`` when the handoff should be attempted.
        """
        scope = params['source_run_id']
        with open_store(self.path) as connection, write_transaction(connection):
            require_pilot_open_run(connection, scope)
            record = find_join(connection, scope, params['request_id'])
            if record is not None and record.params != params:
                raise BusinessError('join_conflict',
                                    'request_id already names different join parameters', 409)
            if record is not None and record.state == 'succeeded':
                return 'replay', record.response
            if record is not None and record.state == 'rejected':
                return 'refuse', self._stored_business_error(record.response)

            if record is None:
                if find_active_join(connection, scope) is not None:
                    raise BusinessError(
                        'join_conflict',
                        'this source round already has an in-progress or completed join', 409)
                try:
                    source_event = require_unique_pending_key(
                        connection, scope, params['source_event_id'])
                except BusinessError as error:
                    envelope = error_envelope(error.code, str(error), error.status)
                    insert_join(connection, scope_run_id=scope, role='source',
                                params=params, state='rejected', response=envelope)
                    return 'refuse', error
                insert_join(connection, scope_run_id=scope, role='source',
                            params=params, state='pending')
            else:
                try:
                    source_event = require_unique_pending_key(
                        connection, scope, params['source_event_id'])
                except BusinessError as error:
                    envelope = error_envelope(error.code, str(error), error.status)
                    update_join_state(connection, record, 'rejected', envelope)
                    return 'refuse', error
            return 'attempt', source_event.key

    def _join_on_source(self, params: dict) -> dict:
        outcome = self._begin_source_join(params)
        if outcome[0] == 'replay':
            return outcome[1]
        if outcome[0] == 'refuse':
            raise outcome[1]
        source_key = outcome[1]

        try:
            reply = post_handoff(self.peer_url, {**params, 'source_key': source_key})
        except PeerUnreachable as error:
            # The request is durably accepted as pending; the caller may retry
            # with the same number and parameters to continue the saga.
            raise BusinessError('join_pending',
                                f'the join is accepted but the peer result is unverifiable: {error}',
                                202) from error

        if reply.status == 200 and isinstance(reply.body, dict) and 'call' in reply.body:
            envelope = {'request_id': params['request_id'], 'call': reply.body['call']}
            return self._commit_source_success(params, envelope)

        if 400 <= reply.status < 500:
            body = reply.body if isinstance(reply.body, dict) else {}
            code = body.get('error', 'join_conflict')
            message = body.get('message', 'the peer station refused the join')
            envelope = error_envelope(code, message, reply.status)
            self._store_source_refusal(params, envelope)
            raise BusinessError(code, message, reply.status)

        # 5xx, relay failures with an HTTP answer, or a malformed answer leave
        # the result unknown: report 202 and keep the pending record.
        raise BusinessError('join_pending',
                            'the join is accepted but the peer result is not yet verifiable', 202)

    def _commit_source_success(self, params: dict, envelope: dict) -> dict:
        scope = params['source_run_id']
        with open_store(self.path) as connection, write_transaction(connection):
            record = find_join(connection, scope, params['request_id'])
            if record is not None and record.state == 'succeeded':
                return record.response
            if record is not None and record.state == 'rejected':
                raise_stored_error(record)
            # The source key permanently leaves this round's local matching.
            source_event = require_unique_pending_key(
                connection, scope, params['source_event_id'])
            commit_key_span(connection, scope, (source_event,))
            if record is None:
                insert_join(connection, scope_run_id=scope, role='source',
                            params=params, state='succeeded', response=envelope)
            else:
                update_join_state(connection, record, 'succeeded', envelope)
        return envelope

    def _store_source_refusal(self, params: dict, envelope: dict) -> None:
        scope = params['source_run_id']
        with open_store(self.path) as connection, write_transaction(connection):
            record = find_join(connection, scope, params['request_id'])
            if record is not None and record.state == 'pending':
                update_join_state(connection, record, 'rejected', envelope)

    @staticmethod
    def _stored_business_error(response: dict | None) -> BusinessError:
        response = response or error_envelope(
            'join_conflict', 'the join request was definitively refused')
        return BusinessError(response.get('error', 'join_conflict'),
                             response.get('message', 'the join request was refused'),
                             response.get('status', 409))
