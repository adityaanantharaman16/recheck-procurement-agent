"""Exercise the public JSON API on an ephemeral loopback port."""

import json
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from threading import Thread

import pytest

from data.seed import seed_database
from delivery.server import make_server


@contextmanager
def running(db, results):
    with make_server(db, 0, results) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        worker.start()

        def request(path, body=None, *, headers=None, status=200):
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
                options = {"Content-Type": "application/json", **(headers or {})}
                if body is None:
                    client.request("GET", path, headers=options)
                else:
                    client.request("POST", path, body=json.dumps(body), headers=options)
                response = client.getresponse()
                data = json.loads(response.read())
                assert response.status == status, data
                assert response.getheader("Cache-Control") == "no-store"
                return data

        try:
            yield request
        finally:
            server.shutdown()
            worker.join(timeout=5)


@pytest.fixture
def api(tmp_path):
    db = tmp_path / "seed.sqlite3"
    seed_database(db)
    with running(db, tmp_path / "reports") as request:
        yield request


def test_all_twelve_cases_are_replayable_and_digest_only_lists_queued_items(api):
    catalog = api("/api/scenarios")
    assert catalog["mode"] == "offline"
    assert {case["id"] for case in catalog["scenarios"]} == {f"S{i}" for i in range(1, 13)}
    for case in catalog["scenarios"]:
        path = "/api/replay?scenario=" + case["id"]
        for step in range(1, case["steps"] + 1):
            payload = api(f"{path}&step={step}")
            assert payload["scenario"] == case["id"] and payload["step"] == step
            assert all(row["at"] <= payload["at"] for row in payload["audit"])
        if case["id"] in {"S4", "S5"}:
            assert not any(row["kind"] == "recheck" for row in payload["audit"])
            assert payload["feedback_id"] is None
    items = api("/api/digest")["items"]
    assert sorted(item["scenario"] for item in items) == ["S12", "S2", "S6"]
    assert all(item["at"] == "2026-12-07T08:00:00Z" for item in items)


def test_rewinding_after_the_credit_hides_later_evidence_and_feedback(api):
    after = api("/api/replay?scenario=S1")
    before = api("/api/replay?scenario=S1&step=5")
    assert before["view"]["decision"] == "ORIGINAL"
    assert "8.4%" in before["view"]["message"]
    assert "CM-0311" not in json.dumps(before)
    assert before["feedback_id"] is before["feedback"] is None
    assert after["at"] == "2026-12-04T07:30:00Z"
    assert after["view"]["decision"] == "NOTIFY_NOW"
    rows = {row["label"]: (row["before"], row["after"]) for row in after["view"]["rows"]}
    assert rows["Cost per kg"] == ("€14.20", "€13.10")
    assert rows["Variance"] == ("+8.4%", "0.0%")
    credit = after["documents"][0]
    assert (credit["id"], credit["reference_id"]) == ("CM-0311", "INV-1042")
    assert [row["kind"] for row in after["audit"][-3:]] == ["credit_memo", "recheck", "decision"]
    assert all(row["source_id"] == "CM-0311" for row in after["audit"][-3:])


def test_feedback_survives_restart_and_updates_saved_evaluations(tmp_path):
    db, reports = tmp_path / "demo.sqlite3", tmp_path / "reports"
    seed_database(db)
    original = db.read_bytes()
    with running(db, reports) as api:
        token = api("/api/replay?scenario=S1")["feedback_id"]
        assert api("/api/evaluations")["feedback"] == []
        api("/api/feedback", {"id": token, "useful": True})
        assert api("/api/evaluations")["feedback"][0]["useful"] is True
        api("/api/feedback", {"id": token, "useful": False})
    with running(db, reports) as api:
        assert api("/api/replay?scenario=S1")["feedback"] is False
        report = api("/api/evaluations", {})
        assert report["mode"] == "offline" and report["passed"]
        (label,) = report["feedback"]
        assert label["notification"] == token and label["useful"] is False
        assert json.loads(max(reports.glob("*.json")).read_text()) == report
    assert db.read_bytes() == original


def test_invalid_requests_and_cross_origin_votes_are_rejected(api):
    api("/api/missing", status=404)
    api("/api/missing", {}, status=404)
    api("/api/replay?scenario=S99", status=400)
    api("/api/replay?scenario=S1&step=0", status=400)
    api("/api/scenarios", headers={"Host": "outside.invalid"}, status=403)
    endpoint = "/api/replay?scenario=S1"
    token = api(endpoint)["feedback_id"]
    api("/api/feedback", {"id": token, "useful": "yes"}, status=400)
    api(
        "/api/feedback",
        {"id": token, "useful": True},
        headers={"Origin": "https://outside.invalid"},
        status=403,
    )
    assert api(endpoint)["feedback"] is None
