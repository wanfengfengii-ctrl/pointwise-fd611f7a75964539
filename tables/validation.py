from tables.drafts import CueDraft


class InvalidKeyTable(ValueError):
    pass


def validate_draft(draft: CueDraft) -> None:
    positions = {}
    for index, definition in enumerate(draft.definitions, start=1):
        if not definition.keys:
            raise InvalidKeyTable(f'definition {index} has an empty key sequence')
        previous = positions.get(definition.keys)
        if previous is not None:
            raise InvalidKeyTable(f'definitions {previous} and {index} use the same key sequence')
        positions[definition.keys] = index
