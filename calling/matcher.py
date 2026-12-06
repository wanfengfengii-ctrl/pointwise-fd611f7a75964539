from dataclasses import dataclass

from tables.drafts import CueDefinition


@dataclass(frozen=True)
class MatchDecision:
    kind: str
    length: int = 0
    prompt: str | None = None


def match_next(definitions: tuple[CueDefinition, ...], keys: tuple[str, ...], *,
               ended: bool = False) -> MatchDecision:
    if not keys:
        return MatchDecision('idle')
    best = None
    for definition in definitions:
        pattern = definition.keys
        length = len(pattern)
        if length > len(keys):
            if not ended and pattern[:len(keys)] == keys:
                return MatchDecision('waiting')
        elif keys[:length] == pattern and (best is None or length > len(best.keys)):
            best = definition
    if best is None:
        return MatchDecision('unrecognized', 1)
    return MatchDecision('matched', len(best.keys), best.prompt)
