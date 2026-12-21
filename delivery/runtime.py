"""Local application services. The browser has no networked model path."""

import json
from functools import partial
from itertools import islice
from pathlib import Path

from agent.service import analyze
from core.activity import activity, labels, remember
from core.replay import replay
from core.store import LedgerError, open_ledger
from delivery.presenter import TITLES, present
from evals.runner import evaluate, save_report


def catalog(path):
    with open_ledger(path) as db:
        counts = dict(db.execute("SELECT scenario_id,count(*) FROM events GROUP BY scenario_id"))
        return [
            {"id": case, "title": name, "steps": counts[case]}
            for case, name in TITLES.items()
            if case in counts
        ]


def recorded_review(path, case, result):
    """Only show non-blind API advice from this same case, instant and evidence."""
    if result is None:
        return None
    with activity(path) as db:
        candidates = db.execute(
            """SELECT details FROM audit_log
            WHERE scenario_id=? AND record_id=? AND available_at=?
              AND kind IN ('decision','recommendation')
              AND json_extract(details,'$.mode')='live' ORDER BY rowid DESC""",
            (case, result["event_id"], result["at"]),
        )
        for row in candidates:
            saved = json.loads(row[0])
            if (
                not saved["blind"]
                and saved.get("snapshot") == result["snapshot"]
                and all(
                    saved.get(k) == result[k]
                    for k in (
                        "kind",
                        "source_id",
                        "match",
                        "before",
                        "after",
                        "evidence",
                        "assumptions",
                    )
                )
            ):
                return saved
    return result


def screen(path, case, step=None, recorded=False):
    with open_ledger(path) as db:
        count = db.execute("SELECT count(*) FROM events WHERE scenario_id=?", (case,)).fetchone()[0]
        if step is None:
            step = count
        if case not in TITLES or step < 1 or step > count:
            raise LedgerError("Unknown scenario or event number.")
        events = list(islice(replay(db, case), step))
    result = analyze(events)
    if recorded:
        result = recorded_review(path, case, result)
    token, vote = remember(path, case, result) if result else (None, None)
    return present(events, count, result, token, vote)


def digest(path, recorded=False):
    items = []
    with open_ledger(path) as db:
        for case in TITLES:
            result = analyze(list(replay(db, case)))
            if recorded:
                result = recorded_review(path, case, result)
            if result["decision"] == "NEXT_DIGEST":
                remember(path, case, result)
                items.append(
                    dict(
                        scenario=case,
                        at=result["digest_at"],
                        headline=result["headline"],
                        message=result["message"],
                        flagged=result["flagged"],
                    )
                )
    return sorted(items, key=lambda x: (x["at"], not x["flagged"]))


def evaluations(path, directory=Path("evals/results"), judge=None):
    with open_ledger(path) as db:
        report = evaluate(db, partial(analyze, judge=judge), mode="live" if judge else "offline")
    if judge:
        report.update(model=judge.model, classifier=judge.classifier)
    report["feedback"] = labels(path)
    destination = save_report(report, directory)
    return report, destination
