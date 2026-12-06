from dataclasses import dataclass

from calling.matcher import match_next
from tables.drafts import CueDraft
from tables.validation import validate_draft


@dataclass(frozen=True)
class PreviewCall:
    kind: str
    prompt: str
    event_ids: tuple[str, ...]


@dataclass(frozen=True)
class PreviewUnrecognized:
    kind: str
    event_id: str
    key: str


@dataclass(frozen=True)
class PreviewResult:
    entries: tuple[PreviewCall | PreviewUnrecognized, ...]


def preview(draft: CueDraft, events: tuple[tuple[str, str], ...]) -> PreviewResult:
    validate_draft(draft)
    keys = tuple(key for _, key in events)
    entries = []
    start = 0
    while start < len(keys):
        decision = match_next(draft.definitions, keys[start:], ended=True)
        stop = start + decision.length
        if decision.kind == 'matched':
            ids = tuple(event_id for event_id, _ in events[start:stop])
            entries.append(PreviewCall('call', decision.prompt, ids))
        else:
            event_id, key = events[start]
            entries.append(PreviewUnrecognized('unrecognized', event_id, key))
        start = stop
    return PreviewResult(tuple(entries))
