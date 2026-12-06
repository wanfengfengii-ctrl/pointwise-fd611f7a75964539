from dataclasses import dataclass


@dataclass(frozen=True)
class CueDefinition:
    keys: tuple[str, ...]
    prompt: str


@dataclass(frozen=True)
class CueDraft:
    definitions: tuple[CueDefinition, ...]


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f'{label} must be a nonempty string')
    value.encode('utf-8')
    return value


def build_draft(raw_definitions: object) -> CueDraft:
    if not isinstance(raw_definitions, list):
        raise ValueError('definitions must be an array')
    definitions = []
    for index, raw in enumerate(raw_definitions):
        if not isinstance(raw, dict) or raw.keys() != {'keys', 'prompt'}:
            raise ValueError(f'definition {index} must contain keys and prompt')
        if not isinstance(raw['keys'], list):
            raise ValueError(f'definition {index} keys must be an array')
        keys = tuple(_text(key, 'key') for key in raw['keys'])
        definitions.append(CueDefinition(keys, _text(raw['prompt'], 'prompt')))
    return CueDraft(tuple(definitions))
