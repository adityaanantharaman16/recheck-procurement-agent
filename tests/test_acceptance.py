"""Phase 1 acceptance checks using only the public CLI and fresh SQLite files."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ("S1", "S2", "S3", "S4", "S5")
ARRIVAL = "2026-12-04T07:30:00Z"


def cli(db, *args, expect_error=False):
    result = subprocess.run(
        [sys.executable, "-m", "delivery.cli", *args, "--db", str(db)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=20,
    )
    if expect_error:
        assert result.returncode != 0
        assert "Traceback" not in result.stderr + result.stdout
        return result.stderr + result.stdout
    assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout


def replay(db, scenario="S1", *, at=None):
    cutoff = ["--as-of", at] if at else []
    return json.loads(cli(db, "replay", scenario, "--json", *cutoff))


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("procurement") / "demo.sqlite3"
    cli(path, "seed")
    assert path.is_file()
    return path


@pytest.fixture(scope="module")
def histories(db):
    return {key: replay(db, key) for key in SCENARIOS}


def test_seed_is_repeatable_across_processes(histories, tmp_path):
    other = tmp_path / "again.sqlite3"
    cli(other, "seed")
    cli(other, "seed")
    listing = cli(other, "scenarios")
    for key, events in histories.items():
        assert key in listing
        assert replay(other, key) == events
        assert len({event["id"] for event in events}) == len(events)
        for event in events:
            assert event["scenario_id"] == key
            assert event["available_at"].endswith("Z")
            assert event["payload"]["record_id"] == event["record"]["id"]
            assert event["payload"]["line_ids"] == [line["id"] for line in event["lines"]]
            for row in [event["record"], *event["lines"], *event["evidence"]]:
                assert row["scenario_id"] == key
                assert row["available_at"] <= event["available_at"]


def test_s1_original_advice_is_grounded_in_december_1_evidence(db):
    events = replay(db, at="2026-12-01T09:05:00Z")
    assert [(e["kind"], e["available_at"]) for e in events] == [
        ("contract", "2026-01-01T00:00:00Z"),
        ("purchase_order", "2026-11-24T09:00:00Z"),
        ("invoice", "2026-12-01T09:00:00Z"),
        ("recommendation", "2026-12-01T09:05:00Z"),
    ]
    contract, order, invoice, recommendation = events
    assert contract["record"]["id"] == "C-207"
    assert contract["record"]["price_cents"] == 1310
    assert invoice["record"]["id"] == "INV-1042"
    assert invoice["record"]["currency"] == contract["record"]["currency"] == "EUR"
    (line,) = invoice["lines"]
    assert (line["invoice_id"], line["line_no"]) == ("INV-1042", 1)
    assert line["po_line_id"] in {row["id"] for row in order["lines"]}
    assert line["material_id"] == contract["record"]["material_id"]
    assert (line["quantity_kg"], line["price_cents"]) == (2000, 1420)
    advice = recommendation["record"]
    assert "vanillin" in advice["claim"].lower()
    assert advice["assumptions"] and advice["status"] == "open"
    assert "call" in advice["action"].lower()
    assert advice["figures"]["cost_per_kg_cents"] == 1420
    assert advice["figures"]["variance_pct"] == "8.4"
    assert advice["figures"]["overcharge_cents"] == 220_000
    links = recommendation["evidence"]
    assert all(link["recommendation_id"] == advice["id"] for link in links)
    assert {(link["doc_type"], link["document_id"], link["line_id"]) for link in links} == {
        ("contract", "C-207", None),
        ("invoice", "INV-1042", line["id"]),
    }


def test_s1_credit_becomes_visible_at_0730_utc_and_no_sooner(db, histories):
    before = replay(db, at="2026-12-04T07:29:59Z")
    assert len(before) == 5
    assert "CM-0311" not in json.dumps(before)
    assert before[-1]["kind"] == "scheduled_action"
    assert before[-1]["available_at"] == "2026-12-01T09:10:00Z"
    call = before[-1]["record"]
    assert call["due_at"] == "2026-12-04T10:00:00Z"
    assert call["recommendation_id"] == before[-2]["record"]["id"]

    at = replay(db, at=ARRIVAL)
    assert at[:-1] == before
    assert at == histories["S1"]
    assert before == replay(db, at="2026-12-04T08:29:59+01:00")
    memo = at[-1]
    assert memo["kind"] == "credit_memo"
    assert memo["available_at"] == ARRIVAL
    assert memo["record"]["id"] == "CM-0311"
    (credit,) = memo["lines"]
    assert credit["memo_id"] == "CM-0311"
    assert credit["invoice_line_id"] == before[2]["lines"][0]["id"]
    assert credit["amount_cents"] == 220_000


def test_s1_text_replay_shows_documents_in_order(db):
    text = cli(db, "replay", "S1")
    assert text.index("C-207") < text.index("INV-1042") < text.index("CM-0311")
    assert "CM-0311" not in cli(db, "replay", "S1", "--as-of", "2026-12-04T07:29:59Z")


def test_s2_partial_credit_and_later_call(histories):
    _, _, invoice, _, call, memo = histories["S2"]
    assert call["record"]["due_at"] == "2026-12-09T10:00:00Z"
    (line,) = invoice["lines"]
    (credit,) = memo["lines"]
    assert credit["invoice_line_id"] == line["id"]
    assert (line["quantity_kg"], credit["amount_cents"]) == (2000, 100_000)


@pytest.mark.parametrize("scenario", ["S3", "S4"])
def test_credit_from_same_supplier_without_a_link_to_the_original_line(histories, scenario):
    _, _, invoice, _, _, memo = histories[scenario]
    assert memo["kind"] == "credit_memo"
    assert memo["record"]["supplier_id"] == invoice["record"]["supplier_id"]
    line = invoice["lines"][0]
    (credit,) = memo["lines"]
    if scenario == "S3":
        assert credit["invoice_line_id"] is None
        assert credit["material_id"] == line["material_id"]
    else:
        other = invoice["lines"][1]
        assert credit["material_id"] == other["material_id"] != line["material_id"]
        assert credit["invoice_line_id"] == other["id"] != line["id"]


def test_s5_two_deliveries_reference_the_same_invoice(histories):
    first, second = [event for event in histories["S5"] if event["kind"] == "invoice"]
    assert first["id"] != second["id"]
    assert first["available_at"] == "2026-12-01T09:00:00Z"
    assert second["available_at"] == ARRIVAL
    assert first["record"] == second["record"]
    assert first["lines"] == second["lines"]


@pytest.mark.parametrize(
    ("args", "hint"),
    [
        (("replay", "S99"), "scenario"),
        (("replay", "S1", "--as-of", "yesterday"), "as-of"),
        (("replay", "S1", "--as-of", "2026-12-04T07:30:00+00:99"), "as-of"),
        (("replay", "S1", "--as-of", "0001-01-01T00:00:00+01:00"), "as-of"),
        (("replay", "S1", "--as-of", "2026-12-04T07:30:00"), "as-of"),
    ],
)
def test_bad_input_has_actionable_error(db, args, hint):
    assert hint in cli(db, *args, expect_error=True).lower()
