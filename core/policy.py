"""Decide how to surface a recheck, independently of the recommendation model."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.store import timestamp

CONFIG = Path(__file__).resolve().parents[1] / "policy.yaml"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    digest_day: Literal[
        "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
    ]
    digest_time: time
    min_change_pct: Decimal = Field(ge=0, allow_inf_nan=False)
    min_change_cents: int = Field(strict=True, ge=0)

    @field_validator("digest_time")
    @classmethod
    def minute_in_utc(cls, value: time) -> time:
        if value.tzinfo or value.second or value.microsecond:
            raise ValueError("Use HH:MM in UTC for digest_time.")
        return value


def load_policy(path: Path = CONFIG) -> Policy:
    try:
        return Policy.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid policy file {path}. Check the YAML syntax.") from exc


def _instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("Include a timezone in the policy timestamps.")
    return instant.astimezone(UTC)


def next_digest(now: datetime, policy: Policy) -> datetime:
    """The next dispatch strictly after the event, on the configured UTC weekday."""
    if now.utcoffset() is None:
        raise ValueError("Include a timezone in the digest clock.")
    now = now.astimezone(UTC)
    days = (DAYS.index(policy.digest_day) - now.weekday()) % 7
    candidate = datetime.combine(now.date() + timedelta(days=days), policy.digest_time, UTC)
    return candidate if candidate > now else candidate + timedelta(weeks=1)


def decide(
    *,
    match: str,
    changed: bool,
    due_at: str | None,
    now: str,
    delta_pct: str,
    delta_cents: int,
    policy: Policy | None = None,
    action_name: str = "action",
) -> dict:
    policy = policy or load_policy()
    instant = _instant(now)
    digest = next_digest(instant, policy)
    dispatch = f"{policy.digest_day} at {digest:%H:%M} UTC"

    def result(decision: str, reason: str, *, flagged: bool = False) -> dict:
        return {
            "decision": decision,
            "reason": reason,
            "needs_confirmation": match == "uncertain",
            "flagged": flagged,
            "digest_at": timestamp(digest),
        }

    if match == "unrelated":
        return result("NO_RECHECK", "This update concerns different evidence.")
    if match == "duplicate":
        return result("DUPLICATE", "This document is already on file.")
    if match == "uncertain":
        return result("NOTIFY_NOW", "Confirm the match before changing the recommendation.")
    if match != "exact":
        raise ValueError(f"Unsupported evidence match: {match}")

    if changed:
        due = _instant(due_at) if due_at else None
        if due and due < digest:
            day = "today" if due.date() == instant.date() else f"on {due:%d %b}"
            return result(
                "NOTIFY_NOW",
                f"The {action_name} is due {day} at {due:%H:%M} UTC. "
                f"The next digest is {dispatch}.",
            )
        reason = "The action changed. " + (
            "The next digest arrives by the deadline." if due else "There is no deadline."
        )
        return result("NEXT_DIGEST", reason, flagged=True)

    if abs(Decimal(delta_pct)) >= policy.min_change_pct:
        return result(
            "NEXT_DIGEST",
            f"The change meets the {policy.min_change_pct}% threshold. The action stays the same.",
        )
    if abs(delta_cents) >= policy.min_change_cents:
        euros = Decimal(policy.min_change_cents) / 100
        return result(
            "NEXT_DIGEST",
            f"The change meets the €{euros:,.2f} threshold. The action stays the same.",
        )
    return result(
        "LOG_ONLY", "The action is unchanged and the difference is below both thresholds."
    )
