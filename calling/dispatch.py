from dataclasses import dataclass
import sqlite3

from calling.consumption import commit_key_span, commit_segment_end, read_consumption
from calling.matcher import match_next
from calling.receipts import append_call, append_unrecognized
from input.retrieval import events_after
from input.segments import window_to_segment_end
from input.sequence import latest_position
from runs.cutover import apply_pending_change
from runs.lifecycle import read_run
from tables.editions import get_edition


@dataclass(frozen=True)
class DispatchResult:
    call_numbers: tuple[int, ...]
    unrecognized_ids: tuple[str, ...]


def has_waiting_prefix(connection: sqlite3.Connection, run_id: str) -> bool:
    # Admission drains all actionable input before committing each write.
    return latest_position(connection, run_id) > read_consumption(connection, run_id).position


def advance_calls(connection: sqlite3.Connection, run_id: str) -> DispatchResult:
    calls = []
    unknown = []
    position = read_consumption(connection, run_id).position
    while True:
        window = window_to_segment_end(events_after(connection, run_id, position))
        if not window.keys:
            if window.segment_end is None:
                break
            position = commit_segment_end(connection, run_id, window.segment_end).position
            continue

        edition_id = read_run(connection, run_id).current_edition_id
        edition = get_edition(connection, edition_id)
        if edition is None:
            raise RuntimeError('rehearsal refers to a missing frozen edition')
        decision = match_next(edition.definitions, tuple(key.key for key in window.keys),
                              ended=window.segment_end is not None)
        if decision.kind == 'waiting':
            break

        consumed = window.keys[:decision.length]
        if decision.kind == 'matched':
            call = append_call(connection, run_id, edition_id, decision.prompt,
                               tuple(key.event_id for key in consumed))
            calls.append(call.call_no)
        else:
            rejected = append_unrecognized(connection, run_id, edition_id, consumed[0])
            unknown.append(rejected.event_id)

        cursor = commit_key_span(connection, run_id, consumed)
        apply_pending_change(connection, run_id, edition_id, consumed[-1].event_id)
        # Reread after the consumed span so that any lookahead remains eligible.
        position = cursor.position
    return DispatchResult(tuple(calls), tuple(unknown))
