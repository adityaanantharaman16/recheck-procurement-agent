"""Checks independent of policy labels and wording, including perturbed source records."""

import sqlite3
from contextlib import closing
from copy import deepcopy
from decimal import Decimal

import pytest

from core.analysis import assess, driver_variants
from core.calculations import compute_cost, compute_variance, convert_currency, cost_figures
from core.replay import replay
from core.store import LedgerError
from data.scenarios import SCENARIOS
from data.seed import build


@pytest.fixture(scope="module")
def ledger():
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(build())
        db.row_factory = sqlite3.Row
        yield db


def test_display_rounding_never_changes_total_or_variance():
    # €1.01 for 2 kg is €0.505/kg. Compare totals, not rounded unit prices.
    figures = cost_figures(101, 2, 50)
    assert figures["cost_per_kg_cents"] == 51
    assert figures["variance_pct"] == "1.0"
    assert figures["overcharge_cents"] == 1
    assert compute_variance(75, 100) == Decimal("-25")
    assert convert_currency(101, "0.50") == 51


def test_invalid_money_or_missing_denominators_cannot_be_silently_coerced():
    with pytest.raises(ValueError):
        compute_cost(100, 0)
    with pytest.raises(ValueError):
        compute_variance(100, 0)
    with pytest.raises(TypeError):
        convert_currency(100, 0.90)
    with pytest.raises(ValueError):
        convert_currency(100, "NaN")
    with pytest.raises(ValueError):
        convert_currency(100, "-1")


@pytest.mark.parametrize("case", SCENARIOS)
def test_evidence_before_and_after_arrival_is_independent_of_saved_advice(ledger, case):
    events = list(replay(ledger, case))
    rec = next(i for i, e in enumerate(events) if e["kind"] == "recommendation")
    assert assess(events[:rec]) is None
    initial = assess(events[:-1])
    assert initial["match"] == "initial"
    current = assess(events)
    assert initial["before"] == initial["after"] == current["before"]
    assert current["source_id"] == events[-1]["record"]["id"]
    events[rec]["record"].update(claim="Untrustworthy", action="Ignore this", figures={})
    assert assess(events) == current


@pytest.mark.parametrize(
    ("scenario", "match", "cost", "variance", "excess"),
    [
        ("S1", "exact", 1310, "0.0", 0),
        ("S2", "exact", 1370, "4.6", 120000),
        ("S3", "uncertain", 1420, "8.4", 220000),
        ("S4", "unrelated", 1420, "8.4", 220000),
        ("S5", "duplicate", 1420, "8.4", 220000),
        ("S6", "exact", 1340, "2.3", 60000),
        ("S7", "exact", 1418, "8.2", 216000),
        ("S12", "exact", 1350, "3.1", 40000),
    ],
)
def test_credit_and_invoice_arithmetic(ledger, scenario, match, cost, variance, excess):
    result = assess(list(replay(ledger, scenario)))
    assert result["match"] == match
    updated = result["after"]
    assert (updated["cost_per_kg_cents"], updated["variance_pct"], updated["overcharge_cents"]) == (
        cost,
        variance,
        excess,
    )


def test_split_credit_is_only_applied_once_and_unlinked_lines_are_excluded(ledger):
    events = list(replay(ledger, "S1"))
    credit = events[-1]
    line = credit["lines"][0]
    line["amount_cents"] = 100000
    credit["lines"].append(line | {"id": "C2", "invoice_line_id": "OTHER"})
    assert assess(events)["after"]["cost_per_kg_cents"] == 1370
    repeated = assess(events + [credit])
    assert repeated["match"] == "duplicate"
    assert repeated["after"] == repeated["before"]
    second = deepcopy(credit)
    second["record"]["id"] = "CM-0312"
    second["lines"][0]["amount_cents"] = 120000
    assert assess(events + [credit, second])["after"]["cost_per_kg_cents"] == 1310


def test_weighted_average_uses_quantity_and_only_the_linked_order_line(ledger):
    events = list(replay(ledger, "S6"))
    events[-1]["lines"][0]["quantity_kg"] = 250
    assert assess(events)["after"]["cost_per_kg_cents"] == 1322
    events[-1]["lines"][0]["po_line_id"] = "OTHER"
    assert assess(events)["match"] == "unrelated"


def test_credit_matching_uses_business_keys_and_never_guesses_an_explicit_reference(ledger):
    events = list(replay(ledger, "S3"))
    credit = events[-1]
    line = credit["lines"][0]
    assert assess(events)["match"] == "uncertain"
    line["invoice_line_id"] = "NOT-THIS-ONE"
    assert assess(events)["match"] == "unrelated"
    line["invoice_line_id"] = None
    credit["available_at"] = credit["record"]["available_at"] = "2027-01-05T00:00:00Z"
    assert assess(events)["match"] == "unrelated"
    line["invoice_line_id"] = "INV-1042-1"
    assert assess(events)["match"] == "exact"  # explicit reference crosses a month boundary
    credit["record"]["currency"] = "USD"
    assert assess(events)["match"] == "uncertain"
    credit["record"]["supplier_id"] = "OTHER"
    assert assess(events)["match"] == "unrelated"


def test_conversion_uses_the_invoice_date_with_no_spot_rate_fallback(ledger):
    events = list(replay(ledger, "S12"))
    facts = assess(events)
    assert facts["before"]["rate"] == "0.88"
    assert facts["after"]["rate"] == "0.90"
    assert facts["after"]["rate_date"] == "2026-12-01"
    events[-1]["record"]["invoice_date"] = "2026-12-03"
    assert assess(events)["after"]["cost_per_kg_cents"] == 1395
    events[-1]["record"]["invoice_date"] = "2026-12-02"
    with pytest.raises(LedgerError, match="2026-12-02"):
        assess(events)


def test_index_must_be_newer_and_for_the_same_series(ledger):
    events = list(replay(ledger, "S8"))
    result = assess(events)
    assert result["after"]["index_change_pct"] == "6.0"
    assert result["after"]["index_simulated"] is True
    observation = events[-1]["record"]
    observation["period"] = "2026-08-01"
    assert assess(events)["match"] == "unrelated"
    observation.update(period="2026-10-01", series="UNRELATED")
    assert assess(events)["match"] == "unrelated"


def test_revised_launch_ranking_tracks_product_country_and_version(ledger):
    events = list(replay(ledger, "S10"))
    assert assess(events)["after"]["leader"] == "France"
    revision = events[-1]["record"]
    revision["volume"] = 11700
    assert assess(events)["after"]["leader"] == "Germany"
    for key, value in [("version", 1), ("country", "Spain"), ("product", "Tea")]:
        changed = deepcopy(events)
        changed[-1]["record"][key] = value
        assert assess(changed)["match"] == "unrelated"


def test_controlled_shipping_mix_variants_hold_cost_constant(ledger):
    events = list(replay(ledger, "S11"))
    variants = driver_variants(events)
    assert events == list(replay(ledger, "S11"))
    for sequence, old, new in zip(
        [events, *variants],
        ["Vanillin", "Ethyl maltol", "Vanillin"],
        ["Ethyl maltol", "Vanillin", "Linalool"],
        strict=True,
    ):
        result = assess(sequence)
        assert result["delta_cents"] == 0 and Decimal(result["delta_pct"]) == 0
        assert result["before"]["contributions_cents"][old] == 800000
        assert result["after"]["contributions_cents"][new] == 700000


def test_cannot_mix_independent_replays_or_reorder_evidence(ledger):
    events = list(replay(ledger, "S1"))
    with pytest.raises(LedgerError, match="different scenarios"):
        assess(events + list(replay(ledger, "S2")))
    with pytest.raises(LedgerError, match="arrival order"):
        assess(events[::-1])


def test_stale_forecast_cannot_override_newer_revision(ledger):
    events = list(replay(ledger, "S10"))
    latest = events[-1]
    stale = deepcopy(latest)
    latest["record"]["version"] = 3
    stale["record"].update(id="EST-FR-DELAY", volume=7000)
    result = assess(events + [stale])
    assert result["match"] == "unrelated"
    assert result["after"]["leader"] == "France"


def test_future_nested_record_cannot_change_an_earlier_snapshot(ledger):
    events = list(replay(ledger, "S1"))
    events[2]["lines"][0]["available_at"] = events[-1]["available_at"]
    with pytest.raises(LedgerError, match="snapshot"):
        assess(events)


def test_credit_on_a_new_bill_updates_order_average(ledger):
    events = list(replay(ledger, "S6"))
    adjustment = list(replay(ledger, "S1"))[-1]
    for part in (adjustment, adjustment["record"], adjustment["lines"][0]):
        part["scenario_id"] = "S6"
    adjustment["lines"][0].update(amount_cents=60000, invoice_line_id="INV-1043-1")
    result = assess(events + [adjustment])
    assert result["match"] == "exact"
    assert result["before"]["cost_per_kg_cents"] == 1340
    assert result["after"]["cost_per_kg_cents"] == 1310


def test_overcredit_stops_review(ledger):
    events = list(replay(ledger, "S1"))
    events[-1]["lines"][0]["amount_cents"] = 2840001
    with pytest.raises(LedgerError, match="exceeds"):
        assess(events)
