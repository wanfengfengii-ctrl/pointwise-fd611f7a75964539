import sqlite3

from input.sequence import KeyEvent, event_from_row


def events_after(connection: sqlite3.Connection, run_id: str, position: int) -> tuple[KeyEvent, ...]:
    rows = connection.execute('''
        SELECT event_id, position, kind, key FROM key_events
        WHERE run_id = ? AND position > ? ORDER BY position
    ''', (run_id, position))
    return tuple(event_from_row(row) for row in rows)
