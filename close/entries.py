from dataclasses import dataclass
import sqlite3

from calling.receipts import read_calls


@dataclass(frozen=True)
class BookEntry:
    call_no: int
    prompt: str
    edition_id: int
    event_ids: tuple[str, ...]


def build_entries(connection: sqlite3.Connection, run_id: str) -> tuple[BookEntry, ...]:
    return tuple(BookEntry(call.call_no, call.prompt, call.edition_id, call.event_ids)
                 for call in read_calls(connection, run_id))
