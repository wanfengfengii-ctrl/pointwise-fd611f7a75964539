from dataclasses import dataclass
import json
import sqlite3


@dataclass(frozen=True)
class EventReceipt:
    event_id: str
    position: int
    call_numbers: tuple[int, ...]
    unrecognized_ids: tuple[str, ...]


def initialize_event_receipts(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS event_receipts (
            run_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            call_numbers TEXT NOT NULL,
            unrecognized_ids TEXT NOT NULL,
            PRIMARY KEY (run_id, event_id),
            FOREIGN KEY (run_id, event_id) REFERENCES key_events (run_id, event_id)
        )
    ''')


def save_event_receipt(connection: sqlite3.Connection, run_id: str, receipt: EventReceipt) -> None:
    connection.execute('''
        INSERT INTO event_receipts (run_id, event_id, call_numbers, unrecognized_ids)
        VALUES (?, ?, ?, ?)
    ''', (run_id, receipt.event_id, json.dumps(receipt.call_numbers),
          json.dumps(receipt.unrecognized_ids)))


def read_event_receipt(connection: sqlite3.Connection, run_id: str, event_id: str) -> EventReceipt:
    row = connection.execute('''
        SELECT events.position, receipts.call_numbers, receipts.unrecognized_ids
        FROM event_receipts AS receipts JOIN key_events AS events USING (run_id, event_id)
        WHERE receipts.run_id = ? AND receipts.event_id = ?
    ''', (run_id, event_id)).fetchone()
    if row is None:
        raise RuntimeError('accepted event is missing its receipt')
    return EventReceipt(event_id, row['position'], tuple(json.loads(row['call_numbers'])),
                        tuple(json.loads(row['unrecognized_ids'])))
