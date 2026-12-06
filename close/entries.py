from dataclasses import dataclass

from calling.receipts import read_call_origins, read_calls


@dataclass(frozen=True)
class BookEntry:
    call_no: int
    prompt: str
    edition_id: int
    event_ids: tuple[str, ...]
    origins: tuple[dict[str, str], ...] = ()


def entry_as_dict(entry: BookEntry) -> dict:
    """Serialize one book entry.

    Ordinary calls keep the original four-field shape; cross-station join
    calls additionally carry the ordered dual-round ``origins``.
    """
    data = {
        'call_no': entry.call_no,
        'prompt': entry.prompt,
        'edition_id': entry.edition_id,
        'event_ids': list(entry.event_ids),
    }
    if entry.origins:
        data['origins'] = [dict(origin) for origin in entry.origins]
    return data


def build_entries(connection, run_id: str) -> tuple[BookEntry, ...]:
    entries = []
    for call in read_calls(connection, run_id):
        origins = read_call_origins(connection, run_id, call.call_no)
        entries.append(BookEntry(call.call_no, call.prompt, call.edition_id,
                                 call.event_ids, origins))
    return tuple(entries)
