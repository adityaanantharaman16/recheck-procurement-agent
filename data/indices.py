"""Read public vintage snapshots separately from the synthetic S8 scenario."""

import csv
import json
import os
from contextlib import closing
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from core.store import LedgerError, timestamp

SERIES = ("WPU06790999", "WPU061403997")
BUNDLE = Path(__file__).with_name("indices.csv")
CENTRAL = ZoneInfo("America/Chicago")


def _observations(series: str, vintage: str, key: str) -> list[dict]:
    # FRED supplies a closed real-time interval. Never substitute today's revised series.
    query = urlencode(
        {
            "series_id": series,
            "api_key": key,
            "file_type": "json",
            "realtime_start": vintage,
            "realtime_end": vintage,
            "observation_end": vintage,
            "sort_order": "desc",
            "limit": 5,
        }
    )
    try:
        # No redirects. Avoid including the key-bearing request or response in errors.
        with closing(HTTPSConnection("api.stlouisfed.org", timeout=12)) as client:
            client.request("GET", "/fred/series/observations?" + query)
            response = client.getresponse()
            if response.status != 200:
                raise LedgerError(f"FRED returned HTTP {response.status} for {series}.")
            data = json.loads(response.read())
    except (HTTPException, OSError, json.JSONDecodeError, UnicodeError):
        raise LedgerError(f"Could not read the FRED vintage for {series}.") from None
    if not isinstance(data, dict) or not isinstance(data.get("observations"), list):
        raise LedgerError("Missing observations in the FRED response.")
    items = data["observations"]
    for row in [data, *items]:
        if not isinstance(row, dict) or (row.get("realtime_start"), row.get("realtime_end")) != (
            vintage,
            vintage,
        ):
            raise LedgerError("FRED returned a different vintage. No values were loaded.")
    return items


def _remote(as_of: date, horizon: datetime, key: str) -> list[dict]:
    vintage = as_of.isoformat()
    # Date-only observations have no publication clock. Use the end of the requested
    # Central day, never the start of their observation month.
    return [
        {
            "series": series,
            "period": row.get("date"),
            "value": row.get("value"),
            "vintage_date": vintage,
            "available_at": timestamp(horizon),
        }
        for series in SERIES
        for row in _observations(series, vintage, key)
        if row.get("value") != "."
    ]


def load_indices(as_of: date) -> list[dict]:
    """Return up to five monthly values per series through the given US Central date."""
    key = os.getenv("FRED_API_KEY", "").strip()
    horizon = datetime.combine(as_of, time(23, 59, 59), CENTRAL)
    if key:
        records = _remote(as_of, horizon, key)
    else:
        with BUNDLE.open(encoding="utf-8", newline="") as file:
            records = list(csv.DictReader(file))

    results = []
    for row in records:
        try:
            vintage = date.fromisoformat(row["vintage_date"])
            published = datetime.fromisoformat(row["available_at"])
            period = date.fromisoformat(row["period"])
            value = Decimal(row["value"])
        except (KeyError, ValueError, InvalidOperation, TypeError):
            raise LedgerError("Invalid market observation.") from None
        if (
            published.utcoffset() is None
            or published.astimezone(CENTRAL).date() != vintage
            or period > vintage
            or period.day != 1
            or not value.is_finite()
            or value <= 0
            or row["series"] not in SERIES
        ):
            raise LedgerError("Inconsistent market observation or publication date.")
        if published.astimezone(UTC) <= horizon.astimezone(UTC):
            results.append(row | {"source": "FRED vintage API" if key else "Bundled FRED snapshot"})
    return sorted(results, key=lambda r: (r["series"], r["period"]))
