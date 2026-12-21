"""Keep the verified seed immutable. Store reviews and feedback in its local working copy."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from core.store import APPLICATION_ID, SCHEMA_VERSION, LedgerError, insert, open_ledger, timestamp


@contextmanager
def activity(path: Path):
    target = path.with_suffix(".activity.sqlite3")
    if not target.exists():
        # Publish atomically and never use SQLite backup on an existing user file.
        with open_ledger(path) as source, NamedTemporaryFile(dir=target.parent) as tmp:
            tmp.write(source.serialize())
            tmp.flush()
            try:
                target.hardlink_to(tmp.name)
            except FileExistsError:
                pass
    if target.is_symlink() or target.samefile(path):
        raise LedgerError("The activity file must be separate from the source ledger.")
    db = sqlite3.connect(target, timeout=10)
    try:
        if (
            db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
        ):
            raise LedgerError(f"Unrecognized activity file at {target}. Select a new --db path.")
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        with db:
            yield db
    finally:
        db.close()


def remember(path: Path, case: str, result: dict) -> tuple[str | None, bool | None]:
    """Stable replay ID prevents repeated screen views from creating new alerts."""
    if result["decision"] == "ORIGINAL" and result["mode"] == "offline":
        return None, None
    token = str(uuid5(NAMESPACE_URL, json.dumps([case, result], sort_keys=True)))
    with activity(path) as db:
        db.execute("BEGIN IMMEDIATE")
        base = {"scenario_id": case, "available_at": result["at"]}
        decision = result["decision"]
        show = decision in ("NOTIFY_NOW", "NEXT_DIGEST")
        if not db.execute(
            "SELECT 1 FROM audit_log WHERE scenario_id=? AND id=?", (case, token)
        ).fetchone():

            def log(key, kind, fields):
                insert(
                    db,
                    "audit_log",
                    dict(base, id=key, kind=kind, record_id=result["event_id"], details=fields),
                )

            if result["match"] in ("exact", "uncertain"):
                log(
                    "review/" + token,
                    "recheck",
                    {
                        k: result[k]
                        for k in ("before", "after", "detail", "source_id", "match", "tools")
                    },
                )
            log(token, "recommendation" if decision == "ORIGINAL" else "decision", result)
            if decision in ("LOG_ONLY", "NOTIFY_NOW", "NEXT_DIGEST"):
                insert(
                    db,
                    "notifications",
                    dict(
                        base,
                        id=token,
                        recommendation_id=result["recommendation_id"],
                        event_id=result["event_id"],
                        decision=decision,
                        reason=result["reason"],
                        message=result["message"],
                        sent_at=result["at"] if decision == "NOTIFY_NOW" else None,
                        needs_confirmation=result["needs_confirmation"],
                    ),
                )
        if not show:
            return None, None
        row = db.execute(
            "SELECT useful FROM feedback WHERE scenario_id=? AND id=?", (case, token)
        ).fetchone()
        return token, bool(row[0]) if row else None


def feedback(path: Path, token: str, useful: bool):
    with activity(path) as db:
        target = db.execute(
            "SELECT scenario_id FROM notifications WHERE id=? AND decision!='LOG_ONLY'", (token,)
        ).fetchone()
        if not target or type(useful) is not bool:
            raise LedgerError("Select a visible notification and a yes or no rating.")
        now = timestamp(datetime.now(UTC))
        db.execute(
            """INSERT INTO feedback (scenario_id,id,available_at,notification_id,useful) VALUES (?,?,?,?,?)
            ON CONFLICT(scenario_id,id) DO UPDATE SET available_at=excluded.available_at,useful=excluded.useful""",
            (target[0], token, now, token, useful),
        )
        insert(
            db,
            "audit_log",
            dict(
                scenario_id=target[0],
                id=str(uuid4()),
                available_at=now,
                kind="feedback",
                record_id=token,
                details={"useful": useful},
            ),
        )


def labels(path: Path):
    with activity(path) as db:
        return [
            {
                "scenario": row["scenario_id"],
                "useful": bool(row["useful"]),
                "at": row["available_at"],
                "notification": row["notification_id"],
            }
            for row in db.execute("SELECT * FROM feedback ORDER BY scenario_id, id")
        ]
