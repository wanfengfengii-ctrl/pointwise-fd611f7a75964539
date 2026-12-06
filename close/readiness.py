from dataclasses import dataclass
import sqlite3

from calling.consumption import read_consumption
from input.sequence import latest_position
from runs.cutover import read_pending_change


@dataclass(frozen=True)
class SealReadiness:
    received_position: int
    processed_position: int
    pending_request_id: str | None

    @property
    def ready(self) -> bool:
        return (self.received_position == self.processed_position
                and self.pending_request_id is None)


def check_readiness(connection: sqlite3.Connection, run_id: str) -> SealReadiness:
    received = latest_position(connection, run_id)
    processed = read_consumption(connection, run_id).position
    pending = read_pending_change(connection, run_id)
    return SealReadiness(received, processed, pending.request_id if pending is not None else None)
