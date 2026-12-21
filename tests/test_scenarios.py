"""Fixture checks. Hand labels stay out of the evidence the agent will see."""

from collections import defaultdict
from datetime import UTC, datetime
from itertools import pairwise
from random import getstate

import pytest

from core.models import TABLES
from data.scenarios import SCENARIOS, SEED, generate

EXPECTED_OUTCOMES = {
    "S1": "NOTIFY_NOW: €13.10/kg after CM-0311, call no longer needed",
    "S2": "NEXT_DIGEST: €13.70/kg, 4.6% variance, call still needed",
    "S3": "NOTIFY_NOW: NEEDS_CONFIRMATION",
    "S4": "NO_RECHECK",
    "S5": "NO_CHANGE: duplicate invoice",
}


def case(scenario_id):
    rows = defaultdict(list)
    for table, record in generate():
        if record["scenario_id"] == scenario_id:
            rows[table].append(record)
    return rows


def test_seed_is_repeatable_and_local():
    state = getstate()
    original = list(generate())
    assert original == list(generate(SEED))
    assert getstate() == state
    names = [row["name"] for table, row in original if table == "suppliers"]
    assert len(names) == len(set(names)) == 10
    assert names != [row["name"] for table, row in generate(SEED + 1) if table == "suppliers"]
    assert (
        SCENARIOS.keys()
        == {f"S{i}" for i in range(1, 13)}
        == {r["scenario_id"] for _, r in original}
    )


def test_each_event_references_existing_records_in_its_own_scenario():
    line_tables = {
        "purchase_orders": ("po_lines", "po_id"),
        "invoices": ("invoice_lines", "invoice_id"),
        "credit_memos": ("credit_lines", "memo_id"),
    }
    seen = {}
    for table, raw in generate():
        assert table not in {"notifications", "feedback", "audit_log"}
        assert TABLES[table].model_validate(raw).model_dump() == raw
        assert raw["available_at"].tzinfo is UTC
        scenario = raw["scenario_id"]
        key = scenario, table, raw["id"]
        assert key not in seen
        seen[key] = raw
        if table != "events":
            continue
        payload = raw["payload"]
        parent, ref = payload["table"], payload["record_id"]
        header = seen[scenario, parent, ref]
        assert header["available_at"] <= raw["available_at"]
        if parent in line_tables:
            line_table, fk = line_tables[parent]
            lines = [
                line
                for (case_id, kind, _), line in seen.items()
                if case_id == scenario and kind == line_table and line[fk] == ref
            ]
            assert lines and [line["id"] for line in lines] == payload["line_ids"]
            assert all(line["available_at"] == header["available_at"] for line in lines)
        else:
            assert payload["line_ids"] == []


@pytest.mark.parametrize("scenario_id", EXPECTED_OUTCOMES)
def test_original_advice_only_cites_known_evidence(scenario_id):
    rows = case(scenario_id)
    events = rows["events"]
    assert [e["kind"] for e in events] == [
        "contract",
        "purchase_order",
        "invoice",
        "recommendation",
        "scheduled_action",
        "invoice" if scenario_id == "S5" else "credit_memo",
    ]
    assert all(a["available_at"] < b["available_at"] for a, b in pairwise(events))
    assert events[-1]["available_at"] == datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
    (advice,) = rows["recommendations"]
    assert advice["available_at"] == datetime(2026, 12, 1, 9, 5, tzinfo=UTC)
    assert advice["figures"] == {
        "cost_per_kg_cents": 1420,
        "variance_pct": "8.4",
        "overcharge_cents": 220_000,
    }
    assert "CM-0311" not in str(advice)
    links = rows["evidence_links"]
    assert all(link["recommendation_id"] == advice["id"] for link in links)
    assert all(link["available_at"] == advice["available_at"] for link in links)
    assert {(link["doc_type"], link["document_id"], link["line_id"]) for link in links} == {
        ("contract", "C-207", None),
        ("invoice", "INV-1042", "INV-1042-1"),
    }
    (call,) = rows["scheduled_actions"]
    assert call["kind"] == "call" and call["recommendation_id"] == advice["id"]
    assert call["due_at"] == datetime(2026, 12, 9 if scenario_id == "S2" else 4, 10, tzinfo=UTC)


def test_anchor_document_values():
    rows = case("S1")
    (contract,) = rows["contracts"]
    (line,) = rows["invoice_lines"]
    (item,) = rows["materials"]
    assert item["name"] == "Vanillin"
    assert item["id"] == contract["material_id"] == line["material_id"]
    assert contract["id"] == "C-207" and contract["price_cents"] == 1310
    assert (line["invoice_id"], line["line_no"]) == ("INV-1042", 1)
    assert (line["quantity_kg"], line["price_cents"]) == (2000, 1420)
    assert line["available_at"] == datetime(2026, 12, 1, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("scenario_id", "cents", "reference"),
    [
        ("S1", 220_000, "INV-1042-1"),
        ("S2", 100_000, "INV-1042-1"),
        ("S3", 220_000, None),
        ("S4", 220_000, "INV-1042-2"),
    ],
)
def test_credit_amount_and_line_reference(scenario_id, cents, reference):
    rows = case(scenario_id)
    (invoice,) = rows["invoices"]
    (memo,) = rows["credit_memos"]
    (credit,) = rows["credit_lines"]
    assert memo["supplier_id"] == invoice["supplier_id"]
    assert memo["available_at"] == rows["events"][-1]["available_at"]
    assert memo["currency"] == invoice["currency"] == "EUR"
    assert memo["id"] == credit["memo_id"] == "CM-0311"
    assert credit["amount_cents"] == cents and credit["invoice_line_id"] == reference
    materials = {line["id"]: line["material_id"] for line in rows["invoice_lines"]}
    assert credit["material_id"] == materials[reference or "INV-1042-1"]
    if scenario_id == "S4":
        assert credit["material_id"] != materials["INV-1042-1"]


def test_two_invoice_deliveries_share_one_document():
    rows = case("S5")
    first, second = [e for e in rows["events"] if e["kind"] == "invoice"]
    assert first["id"] != second["id"]
    assert first["payload"] == second["payload"]
    assert len(rows["invoices"]) == len(rows["invoice_lines"]) == 1
    assert not rows["credit_memos"] and not rows["credit_lines"]
