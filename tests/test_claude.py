"""Exercise the reviewer protocol with scripted in-process responses. No network."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.claude import ClaudeReviewer
from agent.service import analyze
from core.replay import replay
from core.store import LedgerError
from data.seed import build


def call(name, **args):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=f"tool-{name}")


def submit(action, *drivers, explanation="The evidence supports the revised action."):
    return call("submit", action=action, drivers=list(drivers), explanation=explanation)


class Script:
    """Capture each request before the reviewer adds subsequent messages."""

    def __init__(self, *turns):
        self.requests = []
        self.turns = iter(turns)
        self.judge = ClaudeReviewer(client=SimpleNamespace(messages=self))

    def create(self, **request):
        self.requests.append(deepcopy(request))
        blocks = next(self.turns, None)
        assert blocks is not None, "Unexpected additional request"
        return SimpleNamespace(content=blocks)

    def prompt(self):
        return json.loads(self.requests[0]["messages"][0]["content"])

    def outputs(self):
        return {
            result["tool_use_id"]: json.loads(result["content"])
            for message in self.requests[-1]["messages"][1:]
            if message["role"] == "user"
            for result in message["content"]
        }


@pytest.fixture(scope="module")
def ledger():
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(build())
        db.row_factory = sqlite3.Row
        yield db


def price_script(answer):
    return Script([call("query_db")], [call("compute_cost"), call("compute_variance")], [answer])


def test_initial_recommendation_cannot_see_credit_or_the_stored_answer(ledger):
    events = list(replay(ledger, "S1"))[:4]
    model = price_script(submit("Call supplier"))
    result = analyze(events, judge=model.judge)
    assert result["decision"] == "ORIGINAL" and result["mode"] == "live"
    assert result["action"] == "Call supplier"
    assert "prior_advice" not in model.prompt()
    visible = model.outputs()["tool-query_db"]
    assert [doc["kind"] for doc in visible] == ["contract", "purchase_order", "invoice"]
    assert "scenario_id" not in json.dumps(visible)
    assert "CM-0311" not in json.dumps(model.outputs())
    assert model.outputs()["tool-compute_variance"] == {"variance_pct": "8.4"}


def test_recheck_invokes_tools_and_notifies_with_computed_amount_and_source(ledger):
    model = price_script(submit("No call needed"))
    result = analyze(list(replay(ledger, "S1")), judge=model.judge)
    assert result["tools"] == ["query_db", "compute_cost", "compute_variance"]
    assert result["decision"] == "NOTIFY_NOW" and result["changed"]
    assert "€13.10/kg" in result["message"] and "CM-0311" in result["message"]
    assert model.outputs()["tool-compute_cost"]["cost_per_kg_cents"] == 1310
    assert model.outputs()["tool-compute_variance"] == {"variance_pct": "0.0"}
    assert [t["name"] for t in model.requests[-1]["tools"]] == ["submit"]


@pytest.mark.parametrize("blind", [True, False])
def test_anchoring_condition_only_changes_prior_context(ledger, blind):
    events = list(replay(ledger, "S11"))
    prior = next(e["record"] for e in events if e["kind"] == "recommendation")
    prior.update(claim="Prior claim sentinel.", action="Prior action sentinel.")
    model = Script(
        [call("query_db"), call("compute_cost")], [submit("Monitor mix", "Ethyl maltol")]
    )
    result = analyze(events, blind=blind, judge=model.judge)
    assert result["drivers"] == ["Ethyl maltol"]
    assert ("prior_advice" in model.prompt()) is not blind
    if not blind:
        assert model.prompt()["prior_advice"]["claim"] == prior["claim"]
    else:
        assert "sentinel" not in repr(model.requests)
    assert "sentinel" not in json.dumps(model.outputs())
    assert all(doc["kind"] != "recommendation" for doc in model.outputs()["tool-query_db"])


@pytest.mark.parametrize("action", ["Cancel meeting", "Call supplier"])
def test_both_unsupported_and_contradictory_actions_fail_closed(ledger, action):
    model = price_script(submit(action))
    with pytest.raises(LedgerError, match="unsupported|contradicts"):
        analyze(list(replay(ledger, "S1")), judge=model.judge)


@pytest.mark.parametrize(
    "invalid",
    [
        call("query_db", at="2027-01-01T00:00:00Z"),
        call("query_db", sql="SELECT * FROM events"),
        call("compute_cost", total_cents=0),
        call("send_email"),
        submit("No call needed"),
    ],
)
def test_model_cannot_change_scope_arithmetic_or_skip_tools(ledger, invalid):
    model = Script([invalid])
    with pytest.raises(LedgerError, match="Unexpected tool"):
        analyze(list(replay(ledger, "S1")), judge=model.judge)
    for tool in model.requests[0]["tools"]:
        assert tool["input_schema"]["properties"] == {}
        assert not tool["input_schema"]["additionalProperties"]


def test_repeated_call_cannot_retrieve_another_snapshot(ledger):
    model = Script([call("query_db")], [call("query_db")])
    with pytest.raises(LedgerError, match="Unexpected tool"):
        analyze(list(replay(ledger, "S1")), judge=model.judge)


@pytest.mark.parametrize("scenario", ["S4", "S5"])
def test_unrelated_and_duplicate_deliveries_skip_the_model(ledger, scenario):
    model = Script()
    result = analyze(list(replay(ledger, scenario)), judge=model.judge)
    assert result["decision"] in {"NO_RECHECK", "DUPLICATE"}
    assert not model.requests


def test_fuzzy_match_remains_unapplied_regardless_of_classifier_output(ledger):
    model = Script([call("classify", issue="missing_reference")])
    result = analyze(list(replay(ledger, "S3")), judge=model.judge)
    assert len(model.requests) == 1
    assert model.requests[0]["model"] == model.judge.classifier
    assert result["decision"] == "NOTIFY_NOW" and result["needs_confirmation"]
    assert result["before"] == result["after"]
    assert result["after"]["overcharge_cents"] == 220000
    assert result["classification"] == "missing_reference"
    assert "CM-0311" in result["message"]
    invalid = Script([call("classify", issue="approve")])
    with pytest.raises(LedgerError, match="classifier"):
        analyze(list(replay(ledger, "S3")), judge=invalid.judge)


def test_invoice_date_conversion_is_a_required_tool(ledger):
    model = Script(
        [call("query_db"), call("compute_cost"), call("compute_variance")],
        [call("convert_currency")],
        [submit("Check invoice")],
    )
    result = analyze(list(replay(ledger, "S12")), judge=model.judge)
    assert result["decision"] == "NEXT_DIGEST"
    assert [t["name"] for t in model.requests[1]["tools"]] == ["convert_currency"]
    assert model.outputs()["tool-convert_currency"] == {
        "eur_cents": 1350000,
        "rate_date": "2026-12-01",
    }


def test_no_tool_call_does_not_trigger_a_silent_fallback(ledger):
    model = Script([SimpleNamespace(type="text", text="Trust me.")])
    with pytest.raises(LedgerError, match="did not complete"):
        analyze(list(replay(ledger, "S1")), judge=model.judge)


def test_unobserved_material_cannot_be_submitted_as_a_driver(ledger):
    model = Script([call("query_db"), call("compute_cost")], [submit("Monitor mix", "Mint")])
    with pytest.raises(LedgerError, match="unsupported"):
        analyze(list(replay(ledger, "S11")), judge=model.judge)


def test_duplicate_tool_in_one_turn_is_rejected(ledger):
    other = call("query_db")
    other.id = "second-db-request"
    model = Script([call("query_db"), other])
    with pytest.raises(LedgerError):
        analyze(list(replay(ledger, "S1")), judge=model.judge)


@pytest.mark.parametrize(
    "answer",
    [
        call("submit", action="No call needed"),
        submit("No call needed", explanation="The credit is €9,999."),
        submit("No call needed", explanation=" "),
    ],
)
def test_malformed_or_unverified_numerical_answers_are_rejected(ledger, answer):
    model = price_script(answer)
    with pytest.raises(LedgerError):
        analyze(list(replay(ledger, "S1")), judge=model.judge)


def test_conflicting_submissions_in_a_single_reply_are_rejected(ledger):
    model = Script(
        [call("query_db"), call("compute_cost")],
        [submit("Launch in France"), submit("Launch in Germany")],
    )
    with pytest.raises(LedgerError, match="exactly one"):
        analyze(list(replay(ledger, "S10")), judge=model.judge)


def test_launch_uses_revised_forecast_and_limits_choices_to_observed_countries(ledger):
    model = Script([call("query_db"), call("compute_cost")], [submit("Launch in France")])
    result = analyze(list(replay(ledger, "S10")), judge=model.judge)
    assert result["decision"] == "NOTIFY_NOW" and result["changed"]
    assert set(model.prompt()["permitted_actions"]) == {"Launch in France", "Launch in Germany"}
    assert model.outputs()["tool-compute_cost"]["volumes"] == {"Germany": 12000, "France": 12800}
    assert "EST-FR-2" in result["message"]
