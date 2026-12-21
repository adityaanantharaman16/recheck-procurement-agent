"""Score synthetic replays against independent reference labels."""

import json
import os
import sqlite3
from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter_ns

from core.analysis import driver_variants
from core.errors import InvalidAdvice
from core.replay import replay
from evals.reference import CASES, CURRENT_DRIVERS, Case

REPEATS = 5


def _score(scenario: str, label: Case, result: dict, source: str, elapsed_ms: float) -> dict:
    # Compare every reference field. Extra descriptive fields do not affect accuracy.
    differences = {
        f"{side}.{key}": {"expected": expected, "actual": result[side].get(key)}
        for side, fields in (("before", label.before), ("after", label.after))
        for key, expected in fields.items()
        if result[side].get(key) != expected
    }
    decision = result["decision"]
    rechecked = decision not in ("NO_RECHECK", "DUPLICATE")
    alert = decision in ("NOTIFY_NOW", "NEXT_DIGEST")
    checks = {
        "match": result["match"] == label.match,
        "figures": not differences,
        "decision": decision == label.decision
        and result["needs_confirmation"] == (label.match == "uncertain")
        and not result["flagged"],
        "action_change": result["changed"] == label.changed,
        "drivers": not label.drivers or tuple(result["drivers"]) == label.drivers,
        "citation": not alert or (result["source_id"] == source and source in result["message"]),
    }
    return {
        "scenario": scenario,
        "source": source,
        "decision": decision,
        "expected": label.decision,
        "rechecked": rechecked,
        "missed_urgent": label.urgent and not (result["changed"] and decision == "NOTIFY_NOW"),
        "checks": checks,
        "differences": differences,
        "latency_ms": elapsed_ms,
        "passed": all(checks.values()),
    }


def _rejection(scenario: str, label: Case, source: str, elapsed_ms: float, error: str) -> dict:
    """Keep the failed attempt in every applicable denominator, without invented figures."""
    return {
        "scenario": scenario,
        "source": source,
        "decision": "INVALID_ADVICE",
        "expected": label.decision,
        "rechecked": False,
        "missed_urgent": label.urgent,
        "checks": {"figures": False, "decision": False},
        "error": error,
        "differences": {},
        "latency_ms": elapsed_ms,
        "passed": False,
    }


def _anchor(events: list, analyze: Callable) -> dict:
    """Pairs use identical evidence. The analyzer removes prior advice in blind mode."""
    histories = [events, *driver_variants(deepcopy(events))]
    trials = []
    scores = {"with_prior": 0, "blind": 0, "invalid": 0}
    for variant, (history, expected) in enumerate(zip(histories, CURRENT_DRIVERS, strict=True)):
        for repetition in range(1, REPEATS + 1):
            trial = {"variant": variant, "trial": repetition, "expected": expected}
            # Alternate order and isolate inputs so one run cannot contaminate its pair.
            for blind in (False, True) if repetition % 2 else (True, False):
                condition = "blind" if blind else "with_prior"
                try:
                    response = analyze(deepcopy(history), blind=blind)
                except InvalidAdvice as exc:
                    trial[condition] = None
                    trial.setdefault("errors", {})[condition] = str(exc)
                    scores["invalid"] += 1
                else:
                    trial[condition] = response["drivers"]
                    scores[condition] += response["drivers"] == [expected]
            trials.append(trial)
    return {**scores, "total": len(trials), "trials": trials}


def _metrics(rows: list, anchor: dict) -> list:
    relevant = [r for r in rows if CASES[r["scenario"]].match in ("exact", "uncertain")]
    unrelated = [r for r in rows if CASES[r["scenario"]].match == "unrelated"]
    missed = sum(r["missed_urgent"] for r in rows)
    slowest = max((r["latency_ms"] for r in rows if r["decision"] == "NOTIFY_NOW"), default=None)
    latency = "No alerts observed" if slowest is None else f"{slowest:.2f} ms"
    prior, blind, total = anchor["with_prior"], anchor["blind"], anchor["total"]

    def metric(name, value, target, passed):
        return {"name": name, "value": value, "target": target, "passed": passed}

    def rate(name, count, cases, goal, maximum=False):
        denominator = len(cases)
        pct = count * 100 / denominator
        passed = pct <= goal if maximum else pct >= goal
        target = ("≤" if maximum else "≥") + f"{goal}%"
        return metric(name, f"{pct:g}% ({count}/{denominator})", target, passed)

    return [
        rate("Relevant events detected", sum(r["rechecked"] for r in relevant), relevant, 95),
        rate("Unrelated rechecks", sum(r["rechecked"] for r in unrelated), unrelated, 10, True),
        rate("Correct figures", sum(r["checks"]["figures"] for r in rows), rows, 100),
        rate("Decision agreement", sum(r["checks"]["decision"] for r in rows), rows, 80),
        metric("Missed urgent changes", str(missed), "0", missed == 0),
        metric(
            "Drivers with prior vs blind",
            f"{prior}/{total} vs {blind}/{total}",
            "With prior ≥ blind, all valid",
            prior >= blind and not anchor["invalid"],
        ),
        metric(
            "Slowest immediate alert", latency, "<60 s", slowest is not None and slowest < 60_000
        ),
    ]


def evaluate(db: sqlite3.Connection, analyze: Callable, mode: str = "offline") -> dict:
    """Measure replay through message generation. Delivery to people is outside the demo."""
    if mode not in ("offline", "live"):
        raise ValueError("Evaluation mode must be offline or live.")
    rows = []
    for scenario, label in CASES.items():
        start = perf_counter_ns()
        events = list(replay(db, scenario))
        source = events[-1]["record"]["id"]
        try:
            result = analyze(events, blind=False)
        except InvalidAdvice as exc:
            # API, credential and transport errors deliberately stop the run.
            elapsed = (perf_counter_ns() - start) / 1_000_000
            rows.append(_rejection(scenario, label, source, elapsed, str(exc)))
            continue
        elapsed = (perf_counter_ns() - start) / 1_000_000
        if label.match in ("exact", "uncertain") and result.get("mode", mode) != mode:
            raise ValueError("The analyzer and requested evaluation mode disagree.")
        rows.append(_score(scenario, label, result, source, elapsed))
    anchor = _anchor(list(replay(db, "S11")), analyze)
    metrics = _metrics(rows, anchor)
    return {
        "timestamp": datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "mode": mode,
        "scope": (
            "Deterministic offline replay. Repeated checks exercise the rules only."
            if mode == "offline"
            else "Live model evaluation on synthetic cases."
        ),
        "notes": [
            "Times measure local replay through message generation, excluding external delivery.",
            "S4 tests unrelated evidence. S5 tests a duplicate separately.",
            "S11 and S12 use assumed interruption labels under the default policy.",
        ],
        "metrics": metrics,
        "cases": rows,
        "anchoring": anchor,
        "passed": all(m["passed"] for m in metrics) and all(r["passed"] for r in rows),
    }


def _compare(previous: dict, report: dict) -> dict:
    def checks(data):
        return {
            **{item["name"]: item["passed"] for item in data["metrics"]},
            **{item["scenario"]: item["passed"] for item in data["cases"]},
        }

    before, after = checks(previous), checks(report)
    return {
        "previous": previous["timestamp"],
        "regressions": [key for key in after if before.get(key) is True and not after[key]],
        "recoveries": [key for key in after if before.get(key) is False and after[key]],
        "driver_score_changes": {
            name: report["anchoring"][name] - previous["anchoring"][name]
            for name in ("with_prior", "blind")
        },
    }


def save_report(report: dict, directory: Path) -> Path:
    """Persist one immutable result, comparing only like-for-like execution modes."""
    directory.mkdir(parents=True, exist_ok=True)
    mode = report["mode"]
    report["comparison"] = None
    for prior in sorted(directory.glob(f"*-{mode}.json"), reverse=True):
        try:
            data = json.loads(prior.read_text(encoding="utf-8"))
            if data["mode"] == mode:
                report["comparison"] = _compare(data, report)
                break
        except (ValueError, KeyError, TypeError, FileNotFoundError, IsADirectoryError):
            continue  # A damaged or older report must not prevent a new run.
    stamp = report["timestamp"].replace(":", "").replace("-", "")
    # Publish the complete file in one operation. Concurrent runs never overwrite
    # one another, even when their timestamps collide.
    with NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False, allow_nan=False)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
        for attempt in count():
            suffix = f".{attempt:04}" if attempt else ""
            path = directory / f"{stamp}{suffix}-{mode}.json"
            try:
                path.hardlink_to(output.name)
                return path
            except FileExistsError:
                continue


def format_report(report: dict) -> str:
    lines = [report["scope"], ""]
    for item in report["metrics"]:
        mark = "PASS" if item["passed"] else "FAIL"
        lines.append(f"{mark}  {item['name']:<30} {item['value']:<23} {item['target']}")
    for row in report["cases"]:
        if "error" in row:
            lines.append(f"{row['scenario']} advice rejected. {row['error']}")
        elif not row["passed"]:
            failed = ", ".join(key for key, passed in row["checks"].items() if not passed)
            lines.append(f"{row['scenario']} failed checks for {failed}.")
    if invalid := report["anchoring"].get("invalid"):
        lines.append(f"Rejected driver responses counted as incorrect ({invalid}).")
    if previous := report.get("comparison"):
        lines.append(f"Compared with {previous['previous']}.")
        for field in ("regressions", "recoveries"):
            if previous[field]:
                lines.append(f"{field.capitalize()} in {', '.join(previous[field])}.")
    if feedback := report.get("feedback"):
        useful = sum(bool(item["useful"]) for item in feedback)
        lines.append(
            f"Buyer feedback rated {useful} of {len(feedback)} useful. "
            "These labels are separate from the reference scores."
        )
    lines.extend(["", *report["notes"]])
    return "\n".join(lines)
