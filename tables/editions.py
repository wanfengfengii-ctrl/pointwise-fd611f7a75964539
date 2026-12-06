from dataclasses import asdict, dataclass
import json
import sqlite3

from tables.drafts import CueDefinition, CueDraft, build_draft
from tables.validation import validate_draft


@dataclass(frozen=True)
class FrozenEdition:
    edition_id: int
    definitions: tuple[CueDefinition, ...]


def initialize_editions(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            edition_id INTEGER PRIMARY KEY,
            definitions TEXT NOT NULL
        )
    ''')


def freeze(connection: sqlite3.Connection, draft: CueDraft) -> FrozenEdition:
    validate_draft(draft)
    definitions = json.dumps([asdict(definition) for definition in draft.definitions])
    cursor = connection.execute('INSERT INTO editions (definitions) VALUES (?)', (definitions,))
    return FrozenEdition(cursor.lastrowid, draft.definitions)


def get_edition(connection: sqlite3.Connection, edition_id: int) -> FrozenEdition | None:
    row = connection.execute(
        'SELECT definitions FROM editions WHERE edition_id = ?', (edition_id,)
    ).fetchone()
    if row is None:
        return None
    draft = build_draft(json.loads(row['definitions']))
    return FrozenEdition(edition_id, draft.definitions)
