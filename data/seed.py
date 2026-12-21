"""Assemble a disposable, immutable demo database from synthetic fixtures."""

import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.replay import replay
from core.store import APPLICATION_ID, SCHEMA, SCHEMA_VERSION, LedgerError, insert
from data.scenarios import SCENARIOS, SEED, generate


def build(seed: int = SEED) -> bytes:
    """Validate every delivery and its dependencies before publishing anything."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        with db:
            for table, fields in generate(seed):
                row = insert(db, table, fields)
                if table in ("events", "recommendations"):
                    insert(
                        db,
                        "audit_log",
                        {
                            "scenario_id": row.scenario_id,
                            "id": f"{table}/{row.id}",
                            "available_at": row.available_at,
                            "kind": "event" if table == "events" else "recommendation",
                            "record_id": row.id,
                            "details": row.model_dump(mode="json"),
                        },
                    )
        for scenario in SCENARIOS:
            list(replay(db, scenario))
        return db.serialize()


def seed_database(path: Path, seed: int = SEED) -> bool:
    """Return True on creation, False for an identical seed. Never replace user data."""
    image = build(seed)
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(image)
        temp.flush()
        try:
            # Atomic, create-only publication, even if another process seeded first.
            path.hardlink_to(temp.name)
        except FileExistsError:
            if path.is_file() and path.stat().st_size == len(image) and path.read_bytes() == image:
                return False
            raise LedgerError(
                f"{path} already exists with different contents. Choose a new --db path."
            ) from None
    return True
