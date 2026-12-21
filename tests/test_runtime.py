"""The offline site can show an explicitly saved API review without guessing its provenance."""

import json
import sqlite3
from contextlib import closing

import pytest
from typer.testing import CliRunner

from agent.advice import Advice
from agent.service import analyze
from core.activity import activity, remember
from core.replay import replay
from core.store import LedgerError, open_ledger
from data.seed import seed_database
from delivery.cli import app
from delivery.runtime import screen


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "cases.sqlite3"
    seed_database(path)
    return path


class Reviewer:
    model = "integration-test"

    def review(self, events, assessment, prior):
        return Advice(
            "No call needed", explanation="The linked adjustment covers the discrepancy."
        ), ["query_db", "compute_cost", "compute_variance"]


def test_only_matching_recordings_are_visible(source):
    with open_ledger(source) as db:
        history = list(replay(db, "S1"))
    review = analyze(history, judge=Reviewer())
    remember(source, "S1", dict(review, blind=True))
    remember(source, "S1", dict(review, snapshot="changed"))
    assert screen(source, "S1", recorded=True)["mode"] == "offline"
    token, _ = remember(source, "S1", review)
    assert screen(source, "S1")["mode"] == "offline"
    assert screen(source, "S1", 5, recorded=True)["mode"] == "offline"
    page = screen(source, "S1", recorded=True)
    assert page["mode"] == "live" and page["feedback_id"] == token
    assert "linked adjustment" in page["view"]["reason"]
    assert "compute_cost" in page["audit"][-1]["detail"]


def test_refreshes_do_not_repeat_the_same_decision(source):
    for _ in range(3):
        for scenario in ["S1", "S2", "S4", "S5", "S7"]:
            screen(source, scenario)
    with activity(source) as db:
        totals = dict(db.execute("SELECT kind,count(*) FROM audit_log GROUP BY kind"))
        assert totals["recheck"] == 3 and totals["decision"] == 5
        receipts = dict(db.execute("SELECT decision,sent_at FROM notifications"))
        assert receipts == {
            "NOTIFY_NOW": "2026-12-04T07:30:00Z",
            "NEXT_DIGEST": None,
            "LOG_ONLY": None,
        }
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_preserve_unrelated_database_at_activity_path(source):
    other = source.with_suffix(".activity.sqlite3")
    with closing(sqlite3.connect(other)) as conn:
        conn.execute("CREATE TABLE unrelated(value TEXT)")
    old = other.read_bytes()
    with pytest.raises(LedgerError, match="Unrecognized"):
        screen(source, "S1")
    assert old == other.read_bytes()


def test_cli_never_contacts_model_by_default(source, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    runner = CliRunner()
    command = ["review", "S1", "--db", str(source)]
    assert json.loads(runner.invoke(app, [*command, "--json"]).output)["decision"] == "NOTIFY_NOW"
    error = runner.invoke(app, [*command, "--live"])
    assert error.exit_code == 1 and "ANTHROPIC_API_KEY" in error.output
    before = runner.invoke(app, [*command, "--as-of", "2026-12-01T09:05:00Z"])
    assert before.exit_code == 0 and "CM-0311" not in before.output
    for case in range(1, 13):
        replayed = runner.invoke(app, ["replay", f"S{case}", "--db", str(source)])
        assert replayed.exit_code == 0, replayed.output
        assert "offline" in replayed.output
    digest = runner.invoke(app, ["digest", "--db", str(source)])
    assert digest.exit_code == 0 and digest.output.count("2026-12-07T08:00:00Z") == 3
