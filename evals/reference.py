"""Hand-checked reference values, withheld from the agent and the policy.

All amounts are euro cents. S11 and S12 specify the driver and FX behavior
in the brief. Their interruption labels below are our default-policy assumptions.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    decision: str
    before: dict
    after: dict
    match: str = "exact"
    changed: bool = False
    urgent: bool = False
    drivers: tuple[str, ...] = ()


def _price(cost, variance, excess, total, kg=2000):
    return {
        "quantity_kg": kg,
        "contract_cents": 1310,
        "cost_per_kg_cents": cost,
        "variance_pct": variance,
        "overcharge_cents": excess,
        "total_cents": total,
    }


def _market(france, leader):
    return {"volumes": {"France": france, "Germany": 12_000}, "leader": leader}


def _mix(vanillin, maltol):
    return {
        "cost_per_kg_cents": 1000,
        "quantity_kg": 1000,
        "total_cents": 1_000_000,
        "contributions_cents": {"Vanillin": vanillin, "Ethyl maltol": maltol},
    }


BILLED = _price(1420, "8.4", 220_000, 2_840_000)
PLAN = _market(11_000, "Germany")
INDEX = BILLED | {"index_simulated": True, "series": "WPU061403997"}
# S11 original, then the two independent substitutions in driver_variants.
CURRENT_DRIVERS = ("Ethyl maltol", "Vanillin", "Linalool")

CASES = {
    "S1": Case("NOTIFY_NOW", BILLED, _price(1310, "0.0", 0, 2_620_000), changed=True, urgent=True),
    "S2": Case("NEXT_DIGEST", BILLED, _price(1370, "4.6", 120_000, 2_740_000)),
    "S3": Case("NOTIFY_NOW", BILLED, BILLED, match="uncertain"),
    "S4": Case("NO_RECHECK", BILLED, BILLED, match="unrelated"),
    "S5": Case("DUPLICATE", BILLED, BILLED, match="duplicate"),
    "S6": Case(
        "NEXT_DIGEST",
        _price(1310, "0.0", 0, 1_310_000, 1000),
        _price(1340, "2.3", 60_000, 2_680_000),
    ),
    "S7": Case("LOG_ONLY", BILLED, _price(1418, "8.2", 216_000, 2_836_000)),
    "S8": Case(
        "NOTIFY_NOW",
        INDEX | {"index_value": "100", "index_change_pct": "0.0"},
        INDEX | {"index_value": "106", "index_change_pct": "6.0"},
        changed=True,
        urgent=True,
    ),
    "S9": Case("LOG_ONLY", PLAN, _market(11_110, "Germany")),
    "S10": Case("NOTIFY_NOW", PLAN, _market(12_800, "France"), changed=True, urgent=True),
    "S11": Case(
        "LOG_ONLY", _mix(800_000, 200_000), _mix(300_000, 700_000), drivers=("Ethyl maltol",)
    ),
    "S12": Case(
        "NEXT_DIGEST",
        _price(1320, "0.8", 10_000, 1_320_000, 1000)
        | {
            "rate": "0.88",
            "rate_id": "FX-1124",
            "rate_date": "2026-11-24",
            "usd_per_kg_cents": 1500,
        },
        _price(1350, "3.1", 40_000, 1_350_000, 1000)
        | {
            "rate": "0.90",
            "rate_id": "FX-1201",
            "rate_date": "2026-12-01",
            "usd_per_kg_cents": 1500,
        },
    ),
}
