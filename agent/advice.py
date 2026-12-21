"""Decision vocabulary and a deterministic, inspectable alternative to model calls."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass
class Advice:
    action: str
    drivers: list[str] = field(default_factory=list)
    explanation: str = ""


def choices(kind: str, figures: dict) -> list[str]:
    if kind == "launch":
        return [f"Launch in {country}" for country in figures["volumes"]]
    return {
        "price": ["Call supplier", "No call needed"],
        "average": ["Monitor average", "Review pricing"],
        "index": ["Reject increase", "Negotiate part"],
        "fx": ["Check invoice", "Review pricing"],
        "drivers": ["Monitor mix", "Review pricing"],
    }[kind]


def rules(kind: str, figures: dict) -> Advice:
    """No scenario IDs or labels. The unit of action in a mix review is monitoring."""
    if kind == "launch":
        return Advice(f"Launch in {figures['leader']}")
    if kind == "price":
        return Advice("Call supplier" if figures["overcharge_cents"] else "No call needed")
    if kind == "index":
        supported = Decimal(figures["index_change_pct"]) > 0
        return Advice("Negotiate part" if supported else "Reject increase")
    if kind == "drivers":
        costs = figures["contributions_cents"]
        return Advice("Monitor mix", [item for item in costs if costs[item] == max(costs.values())])
    return Advice(choices(kind, figures)[0])


def money(cents: int, symbol: str = "€") -> str:
    whole, fraction = divmod(abs(cents), 100)
    suffix = f".{fraction:02d}" if fraction else ""
    return f"{'-' if cents < 0 else ''}{symbol}{whole:,}{suffix}"


def unit(cents: int, symbol: str = "€") -> str:
    return f"{symbol}{Decimal(cents) / 100:,.2f}"


def describe(result: dict, due: dict | None) -> tuple[str, str]:
    """Bind figures and document identities in code, even in live mode."""
    source, kind = result["source_id"], result["kind"]
    match, now = result["match"], result["after"]
    if match == "duplicate":
        return (
            "This document is already on file.",
            f"{source} was delivered twice. Its lines count once.",
        )
    if match == "unrelated":
        return (
            "The original advice stands.",
            f"{source} does not apply to the evidence behind this recommendation.",
        )
    if match == "uncertain":
        if "reference is missing" not in result["detail"]:
            return "Check the document match.", f"{source} needs confirmation. {result['detail']}"
        return (
            "Which invoice does this credit cover?",
            f"Credit memo {source} has no matching line reference. Confirm the invoice before applying the credit.",
        )
    if kind == "launch":
        leader = now["leader"]
        volumes = now["volumes"]
        totals = " and ".join(
            f"{n:,} for {country}"
            for country, n in sorted(volumes.items(), key=lambda pair: -pair[1])
        )
        return (
            f"Launch in {leader} first.",
            f"{source} puts the forecast at {totals}. {leader} leads on projected units.",
        )
    price = unit(now["cost_per_kg_cents"]) + "/kg"
    if kind == "drivers":
        names = " and ".join(result["drivers"])
        stable = now["cost_per_kg_cents"] == result["before"]["cost_per_kg_cents"]
        return (
            f"{names} leads shipment costs.",
            f"{source} shows {names} as the largest share of material spend. Average cost {'stays at' if stable else 'is'} {price}.",
        )
    if kind == "average":
        return (
            "Keep monitoring the order.",
            f"{source} brings the weighted average to {price} across {now['quantity_kg']:,} kg.",
        )
    if kind == "fx":
        return (
            "Use the invoice-date rate.",
            f"{source} converts to {price} at €{now['rate']} per US dollar on {now['rate_date']}.",
        )
    if kind == "index":
        if result["action"] == "Reject increase":
            return (
                "Reject the proposed increase.",
                f"{source} provides no market support for the {now['variance_pct']}% increase.",
            )
        return (
            "Negotiate a partial increase.",
            f"Simulated reading {source} shows a {now['index_change_pct']}% rise. It supports only part of the {now['variance_pct']}% increase.",
        )
    if not now["overcharge_cents"]:
        clock = datetime.fromisoformat(due["due_at"]).strftime("%H:%M ") if due else ""
        return (
            f"You can skip the {clock}call.",
            f"Credit memo {source} brings vanillin back to the contract price of {price}. The price difference is fully covered.",
        )
    return (
        "Keep the supplier call.",
        f"{source} leaves vanillin at {price}, {now['variance_pct']}% above contract. The remaining difference is {money(now['overcharge_cents'])}.",
    )
