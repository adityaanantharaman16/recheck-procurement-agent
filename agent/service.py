"""Pure analysis boundary shared by the CLI, local app and evaluation harness."""

import hashlib
import json

from agent.advice import describe, rules
from core.analysis import assess
from core.errors import InvalidAdvice
from core.policy import decide, load_policy


def find(events, kind):
    return next((event for event in reversed(events) if event["kind"] == kind), None)


def analyze(events: list[dict], blind: bool = False, *, judge=None) -> dict | None:
    """Events are chronological snapshots, already filtered by the replay clock."""
    assessment = assess(events)
    if not assessment:
        return None
    rec = find(events, "recommendation")
    baseline = rec["record"]
    appointment = find(events, "scheduled_action")
    due = appointment["record"] if appointment else None
    match, kind = assessment["match"], assessment["kind"]
    original = rules(kind, assessment["before"])
    policy = load_policy()
    # Never reuse a recorded review with a different document, clock, or policy.
    snapshot = json.dumps([events, policy.model_dump(mode="json")], sort_keys=True).encode()
    result = dict(
        assessment,
        original_action=original.action,
        snapshot=hashlib.sha256(snapshot).hexdigest(),
        mode="offline",
        recommendation_id=baseline["id"],
        evidence=[
            {k: link[k] for k in ("document_id", "line_id", "role")} for link in rec["evidence"]
        ],
        assumptions=baseline["assumptions"],
        event_id=events[-1]["id"],
        at=events[-1]["available_at"],
        tools=[],
        blind=blind,
    )
    if match in ("initial", "duplicate", "unrelated", "uncertain"):
        advice = original
    else:
        advice = rules(kind, assessment["after"])
    if judge is not None and match not in ("duplicate", "unrelated"):
        result["mode"] = "live"
        result["model"] = judge.model
        if match == "uncertain":
            result["classification"] = judge.classify(events[-1])
            result["model"] = judge.classifier
        else:
            advice, result["tools"] = judge.review(
                events, assessment, None if blind or match == "initial" else baseline
            )
            # No model can suppress an open contractual discrepancy or reorder a launch
            # against the observed ranking. Fail closed on conflicting tool evidence.
            if (
                kind in ("price", "index", "launch")
                and advice.action != rules(kind, assessment["after"]).action
            ):
                raise InvalidAdvice(
                    "The model's action contradicts the recorded evidence. Review required."
                )
    result.update(
        action=advice.action,
        drivers=advice.drivers,
        changed=advice.action != original.action,
        explanation=advice.explanation,
    )
    if match == "initial":
        result.update(
            decision="ORIGINAL",
            reason="The original advice was issued against the evidence then available.",
            needs_confirmation=False,
            flagged=False,
            digest_at=None,
            changed=False,
            headline=baseline["action"],
            message=baseline["claim"],
        )
        if judge:
            result.update(headline=advice.action, message=advice.explanation)
        return result
    if match == "uncertain":
        result["action"] = "Confirm match"
    result.update(
        decide(
            policy=policy,
            match=match,
            changed=result["changed"],
            now=result["at"],
            due_at=due["due_at"] if due else None,
            action_name=due["kind"] if due else "action",
            delta_pct=result["delta_pct"],
            delta_cents=result["delta_cents"],
        )
    )
    result["headline"], result["message"] = describe(result, due)
    if advice.action == "Review pricing":
        result["headline"] = "Review the updated pricing."
    return result
