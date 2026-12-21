"""Interruption policy examples are independent of fixture IDs and inference."""

import pytest

from core.policy import decide, load_policy

NOW = "2026-12-04T07:30:00Z"
DIGEST = "2026-12-07T08:00:00Z"


def decision(**changes):
    inputs = dict(match="exact", changed=False, now=NOW, due_at=None, delta_pct="0", delta_cents=0)
    return decide(**(inputs | changes))


@pytest.mark.parametrize(
    ("pct", "cents", "expected"),
    [
        ("1.9999", 99_999, "LOG_ONLY"),
        ("2", 0, "NEXT_DIGEST"),
        ("-2", 0, "NEXT_DIGEST"),
        ("0", -100_000, "NEXT_DIGEST"),
        ("0", 100_000, "NEXT_DIGEST"),
    ],
)
def test_either_threshold_is_inclusive_and_direction_independent(pct, cents, expected):
    result = decision(delta_pct=pct, delta_cents=cents)
    assert result["decision"] == expected
    assert not result["flagged"] and not result["needs_confirmation"]


@pytest.mark.parametrize(
    ("match", "expected"),
    [("duplicate", "DUPLICATE"), ("unrelated", "NO_RECHECK"), ("uncertain", "NOTIFY_NOW")],
)
def test_evidence_quality_takes_priority_over_change(match, expected):
    result = decision(match=match, changed=True, delta_pct="8.4", delta_cents=220_000)
    assert result["decision"] == expected
    assert result["needs_confirmation"] == (match == "uncertain")


def test_different_utc_offsets_do_not_change_call_urgency():
    result = decision(changed=True, action_name="call", due_at="2026-12-04T11:00:00+01:00")
    assert result["decision"] == "NOTIFY_NOW" and result["digest_at"] == DIGEST
    assert "call" in result["reason"] and "10:00" in result["reason"]
    assert "Monday" in result["reason"] and "08:00" in result["reason"]


@pytest.mark.parametrize("due", [None, DIGEST, "2026-12-09T10:00:00Z"])
def test_change_without_deadline_before_digest_is_flagged(due):
    result = decision(changed=True, due_at=due)
    assert result["decision"] == "NEXT_DIGEST" and result["flagged"]


def test_dispatch_boundary_and_week_rollover():
    assert decision(now="2026-12-07T07:59:59Z")["digest_at"] == DIGEST
    assert decision(now=DIGEST)["digest_at"] == "2026-12-14T08:00:00Z"
    assert decision(now="2026-12-31T19:00:00Z")["digest_at"] == "2027-01-04T08:00:00Z"


def test_configurable_weekday_time_and_thresholds(tmp_path):
    config = tmp_path / "policy.yaml"
    config.write_text(
        'digest_day: Friday\ndigest_time: "12:45"\nmin_change_pct: 3.5\nmin_change_cents: 150000\n'
    )
    policy = load_policy(config)
    result = decision(policy=policy, delta_pct="3.49", delta_cents=149999)
    assert result["decision"] == "LOG_ONLY"
    assert result["digest_at"] == "2026-12-04T12:45:00Z"
    assert decision(policy=policy, delta_pct="3.5")["decision"] == "NEXT_DIGEST"
    assert decision(policy=policy, delta_cents=150000)["decision"] == "NEXT_DIGEST"
    config.write_text("digest_day: Funday\n")
    with pytest.raises(ValueError):
        load_policy(config)


def test_bad_match_and_unzoned_clock_fail_closed():
    with pytest.raises(ValueError):
        decision(match="missing")
    with pytest.raises(ValueError):
        decision(now="2026-12-04T10:00:00")
