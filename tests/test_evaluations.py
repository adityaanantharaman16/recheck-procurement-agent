"""End-to-end, network-free checks, including deliberately wrong predictions."""

import json
from collections import Counter

import pytest

from agent.service import analyze
from core.errors import InvalidAdvice
from core.store import LedgerError, open_ledger
from data.seed import seed_database
from evals.runner import evaluate, format_report, save_report


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("eval") / "replay.sqlite3"
    seed_database(path)
    with open_ledger(path) as ledger:
        yield ledger


def test_all_twelve_cases_and_both_driver_conditions(db):
    calls = Counter()

    def track(events, *, blind):
        assert not any("expected" in e for e in events)
        calls[blind] += 1
        return analyze(events, blind=blind)

    report = evaluate(db, track)
    assert report["passed"], format_report(report)
    assert len(report["cases"]) == 12
    assert all(c["latency_ms"] >= 0 for c in report["cases"])
    assert calls == {False: 27, True: 15}
    pairs = report["anchoring"]
    assert pairs["with_prior"] == pairs["blind"] == pairs["total"] == 15
    assert Counter(t["expected"] for t in pairs["trials"]) == {
        "Vanillin": 5,
        "Linalool": 5,
        "Ethyl maltol": 5,
    }
    assert "offline" in format_report(report)
    with pytest.raises(ValueError, match="mode"):
        evaluate(db, analyze, mode="live")


def test_missed_alerts_unrelated_recheck_and_wrong_numbers_are_visible(db):
    def incorrect(events, *, blind):
        result = analyze(events, blind)
        if result["decision"] == "NOTIFY_NOW":
            result["decision"] = "NO_RECHECK"
        elif result["match"] == "unrelated":
            result["decision"] = "LOG_ONLY"
        if result["kind"] == "fx":
            result["after"]["rate"] = "0.93"
        return result

    report = evaluate(db, incorrect)
    assert not report["passed"]
    failed = {m["name"]: m["value"] for m in report["metrics"] if not m["passed"]}
    assert failed["Missed urgent changes"] == "3"
    assert failed["Unrelated rechecks"] == "100% (1/1)"
    assert failed["Slowest immediate alert"] == "No alerts observed"
    assert "Relevant events detected" in failed
    assert "Correct figures" in failed and "Decision agreement" in failed
    assert report["cases"][-1]["differences"]["after.rate"] == {
        "expected": "0.90",
        "actual": "0.93",
    }


def test_paired_trials_detect_anchoring_and_saved_runs_show_regressions(db, tmp_path):
    def anchored(events, *, blind):
        result = analyze(events, blind)
        if result["kind"] == "drivers" and not blind:
            result["drivers"] = ["Vanillin"]
        return result

    first = evaluate(db, analyze)
    first_path = save_report(first, tmp_path)
    assert first["comparison"] is None
    (tmp_path / "invalid-offline.json").write_text("incomplete")
    second = evaluate(db, anchored)
    second_path = save_report(second, tmp_path)
    assert second_path != first_path
    assert json.loads(first_path.read_text()) == first
    assert json.loads(second_path.read_text()) == second
    assert not second["passed"]
    assert second["anchoring"]["with_prior"] == 5
    assert second["anchoring"]["blind"] == 15
    assert "S11" in second["comparison"]["regressions"]
    assert "Regressions" in format_report(second)


def test_feedback_is_separate_from_accuracy(db):
    report = evaluate(db, analyze)
    report["feedback"] = [{"scenario": "S1", "useful": False}]
    assert "0 of 1 useful" in format_report(report)
    assert report["passed"]


def test_rejected_advice_counts_as_a_failure_without_stopping_the_run(db):
    def reviewer(events, *, blind):
        if events[-1]["scenario_id"] == "S1":
            raise InvalidAdvice("Advice conflicts with the invoice.")
        return analyze(events, blind) | {"mode": "live"}

    report = evaluate(db, reviewer, mode="live")
    assert not report["passed"] and len(report["cases"]) == 12
    first, *rest = report["cases"]
    assert first["decision"] == "INVALID_ADVICE" and first["missed_urgent"]
    assert not first["passed"] and all(row["passed"] for row in rest)
    assert "Advice conflicts with the invoice." in format_report(report)
    assert report["anchoring"]["total"] == 15


def test_invalid_blind_trials_cannot_improve_the_anchoring_result(db):
    def reviewer(events, *, blind):
        if blind:
            raise InvalidAdvice("The response omits drivers.")
        return analyze(events, blind) | {"mode": "live"}

    report = evaluate(db, reviewer, mode="live")
    pairs = report["anchoring"]
    assert pairs["invalid"] == pairs["with_prior"] == pairs["total"] == 15
    assert pairs["blind"] == 0 and not report["passed"]
    assert all(t["blind"] is None and "blind" in t["errors"] for t in pairs["trials"])
    assert "counted as incorrect" in format_report(report)


@pytest.mark.parametrize("stop_at", [1, 14])
def test_service_failures_stop_before_another_request(db, stop_at):
    calls = 0

    def reviewer(events, *, blind):
        nonlocal calls
        calls += 1
        if calls == stop_at:
            raise LedgerError("API unavailable.")
        return analyze(events, blind) | {"mode": "live"}

    with pytest.raises(LedgerError, match="API unavailable"):
        evaluate(db, reviewer, mode="live")
    assert calls == stop_at


def test_atomic_publication_preserves_previous_results_and_timestamp_collisions(db, tmp_path):
    report = evaluate(db, analyze)
    first = save_report(report, tmp_path)
    original = first.read_bytes()
    second = save_report(report, tmp_path)
    assert first != second and first.read_bytes() == original
    assert json.loads(second.read_text()) == report
    with pytest.raises(TypeError):
        save_report(report | {"unserializable": object()}, tmp_path)
    assert set(tmp_path.iterdir()) == {first, second}
