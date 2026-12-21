"""Compute the current diff using only a chronological prefix of expanded events.

The advice and its saved figures are never inputs to the arithmetic. Evidence links
select the original observations. Later documents are applied only on exact matches.
"""

from collections import Counter
from copy import deepcopy
from decimal import Decimal
from itertools import pairwise

from core.calculations import (
    compute_cost,
    compute_variance,
    convert_currency,
    cost_figures,
    percentage,
)
from core.matching import Evidence, Match
from core.store import LedgerError


def _totals(lines: list[dict]) -> tuple[int, int]:
    return (
        sum(row["quantity_kg"] * row["price_cents"] for row in lines),
        sum(row["quantity_kg"] for row in lines),
    )


def _shipment(lines: list[dict], names: dict[str, str]) -> dict:
    totals = Counter()
    for line in lines:
        totals[names[line["material_id"]]] += line["quantity_kg"] * line["price_cents"]
    total, kg = _totals(lines)
    return {
        "quantity_kg": kg,
        "total_cents": total,
        "cost_per_kg_cents": compute_cost(total, kg),
        "contributions_cents": dict(totals),
    }


def _converted(doc: dict, lines: list[dict], contract: dict, rates: list[dict]) -> dict:
    if doc["currency"] != "USD" or contract["currency"] != "EUR":
        raise LedgerError("The conversion demo supports USD invoices and EUR contracts.")
    day = doc.get("invoice_date", doc["available_at"][:10])
    # Pick the last visible vintage on the business date, never today's spot rate.
    selected = next(
        (
            r
            for r in reversed(rates)
            if r["rate_date"] == day
            and r["base_currency"] == doc["currency"]
            and r["quote_currency"] == contract["currency"]
        ),
        None,
    )
    if not selected:
        raise LedgerError(f"No USD/EUR observation available for {day}.")
    total, kg = _totals(lines)
    converted = convert_currency(total, selected["rate"])
    return cost_figures(converted, kg, contract["price_cents"]) | {
        "rate_date": day,
        "rate": selected["rate"],
        "rate_id": selected["id"],
        "usd_per_kg_cents": compute_cost(total, kg),
    }


def _market(benchmark: dict, observation: dict) -> dict:
    move = compute_variance(Decimal(observation["value"]), Decimal(benchmark["value"]))
    return {
        "series": observation["series"],
        "index_value": observation["value"],
        "index_change_pct": percentage(move),
        "index_simulated": observation["id"].startswith("SIM-"),
    }


def _forecast(volumes: dict) -> dict:
    return {"volumes": volumes, "leader": max(volumes, key=volumes.get)}


def _baseline(scope: Evidence, roles: set[str]) -> tuple[str, dict, str]:
    if "sales_estimate" in scope.documents:
        forecasts = scope.documents["sales_estimate"]
        volumes = {r["country"]: r["volume"] for r in forecasts}
        return "launch", _forecast(volumes), max(forecasts, key=lambda row: row["volume"])["id"]
    if "fx_rate" in scope.documents:
        order = scope.one("purchase_order")
        prices = _converted(
            order,
            list(scope.lines["purchase_order"].values()),
            scope.one("contract"),
            scope.documents["fx_rate"],
        )
        return "fx", prices, order["id"]

    invoice = scope.one("invoice")
    lines = list(scope.lines["invoice"].values())
    if "cost_driver" in roles:
        return "drivers", _shipment(lines, scope.materials), invoice["id"]
    contract = scope.one("contract")
    if invoice["currency"] != contract["currency"]:
        raise LedgerError("A linked FX observation is required for cross-currency comparison.")
    if invoice["supplier_id"] != contract["supplier_id"] or any(
        line["material_id"] != contract["material_id"] for line in lines
    ):
        raise LedgerError("Linked invoice and contract describe different purchases.")
    if not contract["valid_from"] <= invoice["invoice_date"] <= contract["valid_to"]:
        raise LedgerError("The contract does not cover the invoice date.")
    prices = cost_figures(*_totals(lines), contract["price_cents"])
    if "index_value" in scope.documents:
        benchmark = scope.one("index_value")
        return "index", prices | _market(benchmark, benchmark), benchmark["id"]
    return ("average" if "average_cost" in roles else "price"), prices, invoice["id"]


def _update(
    scope: Evidence, topic: str, before: dict, event: dict, lines: list[dict], rates: list[dict]
) -> dict:
    record = event["record"]
    if event["kind"] == "sales_estimate":
        return _forecast(before["volumes"] | {record["country"]: record["volume"]})
    if event["kind"] == "index_value":
        return before | _market(scope.one("index_value"), record)
    if event["kind"] == "credit_memo":
        if topic == "drivers":
            amounts = before["contributions_cents"].copy()
            for line in lines:
                amounts[scope.materials[line["material_id"]]] -= line["amount_cents"]
            if min(amounts.values()) < 0:
                raise LedgerError("The credit exceeds the material spend.")
            total = sum(amounts.values())
            return before | {
                "contributions_cents": amounts,
                "total_cents": total,
                "cost_per_kg_cents": compute_cost(total, before["quantity_kg"]),
            }
        credit = sum(line["amount_cents"] for line in lines)
        total = before["total_cents"] - credit
        if total < 0:
            raise LedgerError("The credit exceeds the linked invoice total.")
        return before | cost_figures(total, before["quantity_kg"], before["contract_cents"])
    if topic == "fx":
        return _converted(record, lines, scope.one("contract"), rates)
    if topic == "drivers":
        return _shipment(lines, event["context"]["materials"])
    total, kg = _totals(lines)
    return cost_figures(
        before["total_cents"] + total, before["quantity_kg"] + kg, before["contract_cents"]
    )


def _delta(before: dict, after: dict) -> tuple[str, int]:
    if before == after:
        return "0", 0
    if "volumes" in before:
        country = next(k for k, v in after["volumes"].items() if before["volumes"][k] != v)
        change = compute_variance(after["volumes"][country], before["volumes"][country])
        return str(abs(change)), 0
    if before.get("index_value") != after.get("index_value"):
        move = compute_variance(Decimal(after["index_value"]), Decimal(before["index_value"]))
        return str(abs(move)), 0

    # Compare unrounded costs per kg. At changed volumes measure the monetary
    # effect of the price movement, excluding ordinary changes in quantity.
    change = compute_variance(
        after["total_cents"] * before["quantity_kg"], before["total_cents"] * after["quantity_kg"]
    )
    prior_at_new_qty = compute_cost(
        before["total_cents"] * after["quantity_kg"], before["quantity_kg"]
    )
    return str(abs(change)), abs(after["total_cents"] - prior_at_new_qty)


def assess(events: list[dict]) -> dict | None:
    """Assess the last arrival for the most recent recommendation in one replay."""
    index = next(
        (i for i in reversed(range(len(events))) if events[i]["kind"] == "recommendation"), None
    )
    if index is None:
        return None
    case = events[index]["scenario_id"]
    if any(e["scenario_id"] != case for e in events):
        raise LedgerError("Cannot combine different scenarios.")
    if any(a["available_at"] > b["available_at"] for a, b in pairwise(events)):
        raise LedgerError("Events must be in arrival order.")
    for event in events:
        for record in (event["record"], *event["lines"], *event["evidence"]):
            if record["scenario_id"] != case or record["available_at"] > event["available_at"]:
                raise LedgerError("Document outside the current replay snapshot.")
    prior = events[:index]
    links = events[index]["evidence"]
    scope = Evidence(prior, links)
    topic, state, source = _baseline(scope, {link["role"] for link in links})
    before = state
    match = Match("initial", "Original linked evidence.")
    rates = [e["record"] for e in prior if e["kind"] == "fx_rate"]
    seen = {(e["kind"], e["record"]["id"]) for e in prior}
    for event in events[index + 1 :]:
        kind = event["kind"]
        if kind == "scheduled_action":
            continue
        before, source = state, event["record"]["id"]
        if (kind, source) in seen:
            match = Match("duplicate", f"{source} was already received.")
            continue
        seen.add((kind, source))
        if kind == "fx_rate":
            rates.append(event["record"])
        match = scope.match(event)
        if match.status == "exact":
            state = _update(scope, topic, before, event, match.lines, rates)
            if kind == "invoice" and topic in ("average", "drivers"):
                # Keep the lines now represented by the running average or latest shipment.
                if topic == "drivers":
                    scope.documents[kind].clear()
                    scope.lines[kind].clear()
                scope.documents[kind].append(event["record"])
                scope.lines[kind].update({line["id"]: line for line in match.lines})
    pct, cents = _delta(before, state)
    return {
        "kind": topic,
        "match": match.status,
        "before": before,
        "after": state,
        "delta_pct": pct,
        "delta_cents": cents,
        "source_id": source,
        "detail": match.detail,
    }


def driver_variants(events: list[dict]) -> list[list[dict]]:
    """Counterbalance line position and material identity without changing total spend."""
    reversed_mix, substitute = deepcopy(events), deepcopy(events)
    for event in reversed_mix:
        if event["kind"] in ("invoice", "purchase_order"):
            first, second = event["lines"]
            first["quantity_kg"], second["quantity_kg"] = (
                second["quantity_kg"],
                first["quantity_kg"],
            )
        if event["kind"] == "recommendation":
            advice = event["record"]
            advice["claim"] = advice["claim"].replace("Vanillin", "Ethyl maltol")
            advice["action"] = advice["action"].replace("vanillin", "ethyl maltol")
            figures = advice["figures"]
            figures["Vanillin"], figures["Ethyl maltol"] = (
                figures["Ethyl maltol"],
                figures["Vanillin"],
            )
    for event in substitute:
        names = event["context"].get("materials", {})
        if "EMT" in names:
            del names["EMT"]
            names["LIN"] = "Linalool"
        for line in event["lines"]:
            if line["material_id"] == "EMT":
                line["material_id"] = "LIN"
        if event["kind"] == "recommendation":
            figures = event["record"]["figures"]
            figures["Linalool"] = figures.pop("Ethyl maltol")
    return [reversed_mix, substitute]
