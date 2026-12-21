"""No network or real credentials in tests. Use FRED's public JSON response shape."""

import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from core.store import LedgerError
from data import indices


def test_bundled_observations_follow_publication_dates(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    assert indices.load_indices(date(2026, 11, 12)) == []
    nov = indices.load_indices(date(2026, 11, 13))
    assert {r["series"] for r in nov} == {"WPU06790999"}
    assert {r["available_at"] for r in nov} == {"2026-11-13T15:20:00Z"}
    assert [r["value"] for r in nov] == ["303.067", "296.621", "299.018", "314.039", "323.349"]
    assert indices.load_indices(date(2026, 12, 14)) == nov
    all_rows = indices.load_indices(date(2026, 12, 15))
    assert len(all_rows) == 10
    dec = [r for r in all_rows if r["series"] == "WPU061403997"]
    assert {r["available_at"] for r in dec} == {"2026-12-15T15:10:00Z"}
    assert [r["value"] for r in dec] == ["188.913"] + ["189.380"] * 4
    assert all(r["source"] == "Bundled FRED snapshot" for r in all_rows)


VINTAGE = date(2026, 7, 15)


@pytest.fixture
def fred(monkeypatch):
    window = {"realtime_start": "2026-07-15", "realtime_end": "2026-07-15"}
    data = {
        **window,
        "observations": [
            {**window, "date": "2026-06-01", "value": "."},
            {**window, "date": "2026-05-01", "value": "111.200"},
        ],
    }
    requests = []

    class FakeConnection:
        status = 200

        def __init__(self, host, timeout):
            assert host == "api.stlouisfed.org" and timeout > 0

        def request(self, method, url):
            assert method == "GET" and urlsplit(url).path == "/fred/series/observations"
            requests.append(parse_qs(urlsplit(url).query))

        def getresponse(self):
            return self

        def read(self):
            return json.dumps(data).encode()

        def close(self):
            pass

    monkeypatch.setenv("FRED_API_KEY", "fixture-only")
    monkeypatch.setattr(indices, "HTTPSConnection", FakeConnection)
    return requests, data


def test_api_pins_both_dates_and_skips_missing_values(fred):
    requests, _ = fred
    rows = indices.load_indices(VINTAGE)
    assert len(rows) == len(requests) == 2
    assert {r["series"] for r in rows} == set(indices.SERIES)
    for query in requests:
        assert query["realtime_start"] == query["realtime_end"] == [VINTAGE.isoformat()]
        assert query["observation_end"] == [VINTAGE.isoformat()]
    # Daylight time in July. Date-only snapshots become available at end of Central day.
    assert all(r["available_at"] == "2026-07-16T04:59:59Z" for r in rows)
    assert all(r["value"] == "111.200" for r in rows)
    assert "fixture-only" not in json.dumps(rows)


@pytest.mark.parametrize(
    ("field", "bad"),
    [("realtime_start", "2026-07-16"), ("date", "2026-08-01"), ("value", "NaN")],
)
def test_invalid_or_future_observation_fails_closed(fred, field, bad):
    _, data = fred
    data["observations"][1][field] = bad
    with pytest.raises(LedgerError):
        indices.load_indices(VINTAGE)


def test_api_errors_do_not_echo_urls_or_fall_back_to_another_vintage(monkeypatch, fred):
    def reject_request(self, method, url):
        raise OSError(f"Connection failed for {url}")

    monkeypatch.setattr(indices.HTTPSConnection, "request", reject_request)
    with pytest.raises(LedgerError, match="FRED") as info:
        indices.load_indices(VINTAGE)
    assert "fixture-only" not in str(info.value)
    assert "api_key" not in str(info.value)
