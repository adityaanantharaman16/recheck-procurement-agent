"""Persistence and replay checks that deliberately break the source data."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from core.replay import replay
from core.store import LedgerError, decode, open_ledger
from data.seed import build, seed_database


@pytest.fixture
def ledger():
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(build())
        db.row_factory = sqlite3.Row
        yield db


def test_seed_never_overwrites_unrelated_files(tmp_path):
    path = tmp_path / "other.sqlite3"
    path.write_bytes(b"unrelated data")
    with pytest.raises(LedgerError, match="different contents"):
        seed_database(path)
    assert path.read_bytes() == b"unrelated data"


def test_replay_opens_read_only_and_does_not_create_missing_files(tmp_path):
    path = tmp_path / "space #1?" / "demo.sqlite3"
    with pytest.raises(LedgerError, match="make seed"), open_ledger(path):
        pytest.fail("Missing database should fail")
    assert not path.exists()
    assert seed_database(path)
    assert not seed_database(path)
    with open_ledger(path) as db:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM events")
        assert list(replay(db, "S1")) == list(replay(db, "S1"))


def test_event_and_original_advice_audit_is_exact(ledger):
    assert ledger.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not ledger.execute("PRAGMA foreign_key_check").fetchall()
    for table, kind in (("events", "event"), ("recommendations", "recommendation")):
        rows = ledger.execute(f"SELECT * FROM {table}")
        source = {(r["scenario_id"], r["id"], r["available_at"]): decode(table, r) for r in rows}
        rows = ledger.execute("SELECT * FROM audit_log WHERE kind = ?", (kind,))
        audit = {
            (r["scenario_id"], r["record_id"], r["available_at"]): json.loads(r["details"])
            for r in rows
        }
        assert source == audit
    assert ledger.execute("SELECT count(*) FROM audit_log").fetchone()[0] == 81
    assert ledger.execute("SELECT count(*) FROM notifications").fetchone()[0] == 0


@pytest.mark.parametrize("ids", [[], ["INV-1042-1"] * 2, ["INV-1042-2"]])
def test_delivery_cannot_hide_repeat_or_substitute_lines(ledger, ids):
    ledger.execute(
        """UPDATE events SET payload = json_set(payload, '$.line_ids', json(?))
           WHERE scenario_id = 'S1' AND kind = 'invoice'""",
        (json.dumps(ids),),
    )
    with pytest.raises(LedgerError, match="Event lines"):
        list(replay(ledger, "S1"))


def test_advice_cannot_draw_on_later_documents_even_in_a_full_replay(ledger):
    ledger.execute(
        """UPDATE evidence_links SET doc_type = 'credit_memo', document_id = 'CM-0311',
            line_id = 'CM-0311-1' WHERE scenario_id = 'S1' AND doc_type = 'invoice'"""
    )
    with pytest.raises(LedgerError, match="Missing credit_memos"):
        list(replay(ledger, "S1"))
    assert len(list(replay(ledger, "S2"))) == 6


def test_future_link_never_appears_in_an_earlier_decision(ledger):
    ledger.execute(
        """INSERT INTO evidence_links VALUES
           ('S1', 'LATE', '2026-12-04T07:30:00Z', 'REC-001', 'credit_memo',
           'CM-0311', 'CM-0311-1', 'adjustment')"""
    )
    events = list(replay(ledger, "S1"))
    assert "CM-0311" not in json.dumps(events[:-1])
    assert "CM-0311" in json.dumps(events[-1])


def test_before_first_event_and_subsecond_cutoff(ledger):
    assert not list(replay(ledger, "S1", datetime.fromisoformat("2025-12-31T23:59:59Z")))
    cutoff = datetime.fromisoformat("2026-12-04T07:29:59.999999Z")
    assert len(list(replay(ledger, "S1", cutoff))) == 5
