"""Run the installed Anthropic SDK through an in-memory HTTP transport."""

import json

import httpx2
import pytest
from anthropic import Anthropic

from agent.claude import ClaudeReviewer
from agent.service import analyze
from core.replay import replay
from core.store import LedgerError, open_ledger
from data.seed import seed_database


@pytest.fixture
def events(tmp_path):
    path = tmp_path / "sdk.sqlite3"
    seed_database(path)
    with open_ledger(path) as db:
        return list(replay(db, "S1"))


def client(handler):
    return Anthropic(
        api_key="dummy-for-local-tests",
        max_retries=0,
        base_url="https://test.invalid",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )


def test_real_sdk_serializes_and_pairs_tool_turns(events):
    requests = []

    def reply(request):
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.path == "/v1/messages"
        assert body["tool_choice"] == {"type": "any"}
        tools = [tool["name"] for tool in body["tools"]]
        payload = {}
        if len(requests) == 1:
            assert set(tools) == {"query_db", "compute_cost", "compute_variance"}
        else:
            assert tools == ["submit"]
            results = body["messages"][-1]["content"]
            assert [r["tool_use_id"] for r in results] == ["use_0", "use_1", "use_2"]
            assert json.loads(results[1]["content"])["cost_per_kg_cents"] == 1310
            payload = {
                "action": "No call needed",
                "drivers": [],
                "explanation": "The credit covers the full discrepancy.",
            }
        return httpx2.Response(
            200,
            json={
                "id": "msg_local",
                "type": "message",
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": f"use_{i}", "name": tool, "input": payload}
                    for i, tool in enumerate(tools)
                ],
                "model": body["model"],
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {"input_tokens": 12, "output_tokens": 12},
            },
        )

    with client(reply) as api:
        result = analyze(events, judge=ClaudeReviewer(api))
    assert len(requests) == 2 and result["decision"] == "NOTIFY_NOW"
    assert "CM-0311" in result["message"] and "€13.10" in result["message"]


def test_service_error_stops_without_secrets_or_fallback(events):
    def unavailable(request):
        return httpx2.Response(
            401,
            json={
                "type": "error",
                "error": {"type": "authentication_error", "message": "private detail"},
            },
        )

    with client(unavailable) as api, pytest.raises(LedgerError, match="AuthenticationError") as exc:
        analyze(events, judge=ClaudeReviewer(api))
    assert "private detail" not in str(exc.value)
