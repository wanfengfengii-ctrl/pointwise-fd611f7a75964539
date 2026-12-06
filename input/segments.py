from dataclasses import dataclass

from input.sequence import KeyEvent


@dataclass(frozen=True)
class InputWindow:
    keys: tuple[KeyEvent, ...]
    segment_end: KeyEvent | None


def window_to_segment_end(events: tuple[KeyEvent, ...]) -> InputWindow:
    for index, event in enumerate(events):
        if event.kind == 'end':
            return InputWindow(events[:index], event)
    return InputWindow(events, None)
