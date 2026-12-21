"""SQLite storage for validated, timestamped records."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.models import TABLES, Record

SCHEMA = Path(__file__).with_name("schema.sql")
APPLICATION_ID = int.from_bytes(b"RCHK", "big")
SCHEMA_VERSION = 1
_JSON_FIELDS = {
    "recommendations": ("figures", "assumptions"),
    "events": ("payload",),
    "audit_log": ("details",),
}


class LedgerError(ValueError):
    """The requested replay would be incomplete or inconsistent."""


def timestamp(value: datetime) -> str:
    if value.utcoffset() is None:
        raise LedgerError("Include a timezone, e.g. 2026-12-04T07:30:00Z.")
    # Stored clocks tick in whole seconds. Floor the requested instant.
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def open_ledger(path: Path) -> Iterator[sqlite3.Connection]:
    """Never create a missing file or mutate the source during replay."""
    if not path.is_file():
        raise LedgerError(f"No database at {path}. Run 'make seed' first.")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if (
            db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
        ):
            raise LedgerError(f"Expected a Recheck v{SCHEMA_VERSION} database at {path}.")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only = ON")
        yield db
    finally:
        db.close()


def insert(db: sqlite3.Connection, table: str, values: dict[str, Any]) -> Record:
    # Identifiers only come from our model registry. All user data is bound.
    row = TABLES[table].model_validate(values)
    fields = row.model_dump(mode="json")
    for key in _JSON_FIELDS.get(table, ()):
        fields[key] = json.dumps(fields[key], sort_keys=True, separators=(",", ":"))
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(fields.values()))
    return row


def decode(table: str, row: sqlite3.Row) -> dict[str, Any]:
    fields = dict(row)
    for key in _JSON_FIELDS.get(table, ()):
        fields[key] = json.loads(fields[key])
    return TABLES[table].model_validate(fields).model_dump(mode="json")
