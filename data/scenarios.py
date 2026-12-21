"""Synthetic source records and delivery events for the replay library."""

from collections.abc import Iterator
from datetime import UTC, date, datetime
from random import Random
from typing import Any

from data import extra

SEED = 20261201
_VANILLIN = {
    "S1": "Vanillin · Friday supplier call",
    "S2": "Vanillin · Wednesday supplier call",
    "S3": "Vanillin · Supplier adjustment",
    "S4": "Vanillin · Two-material order",
    "S5": "Vanillin · Invoice intake",
}
SCENARIOS = {
    **_VANILLIN,
    "S6": "Vanillin · Order average",
    "S7": "Vanillin · Freight adjustment",
    "S8": "Vanillin · Simulated price index",
    "S9": "Citrus blend · Regional forecasts",
    "S10": "Citrus blend · Launch meeting",
    "S11": "Flavours · Shipment cost drivers",
    "S12": "Vanillin · USD invoice",
}
_SUPPLIERS = (
    "Alderfen Aromatics",
    "Bellwick Ingredients",
    "Cedarcoil Flavours",
    "Dunmere Essence",
    "Elmfold Ingredients",
    "Foxvale Aromatics",
    "Glenrook Flavours",
    "Highmere Essence",
)

# Material, amount in cents and invoice-line reference as supplied on CM-0311.
_CREDITS = {
    "S1": ("VAN", 220_000, "INV-1042-1"),
    "S2": ("VAN", 100_000, "INV-1042-1"),
    "S3": ("VAN", 220_000, None),
    "S4": ("EMT", 220_000, "INV-1042-2"),
}

Row = tuple[str, dict[str, Any]]


def generate(seed: int = SEED) -> Iterator[Row]:
    """Yield independent cases in foreign-key order. Only synthetic names vary."""
    rng = Random(seed)
    suppliers = rng.sample(_SUPPLIERS, len(_VANILLIN))
    for scenario_id, supplier in zip(_VANILLIN, suppliers, strict=True):
        yield from _scenario(scenario_id, supplier)
    other = [name for name in _SUPPLIERS if name not in suppliers]
    other.extend(["Islewick Extracts", "Juniperfen Oils"])
    rng.shuffle(other)
    yield from extra.average(other[0])
    yield from extra.freight(other[1])
    yield from extra.market(other[2])
    yield from extra.launch("S9", 11110)
    yield from extra.launch("S10", 12800)
    yield from extra.drivers(other[3])
    yield from extra.foreign_exchange(other[4])


def _scenario(scenario_id: str, supplier: str) -> Iterator[Row]:
    def row(table: str, key: str, at: datetime, **fields: Any) -> Row:
        return table, {
            "id": key,
            "scenario_id": scenario_id,
            "available_at": at,
            **fields,
        }

    def event(number: int, at: datetime, kind: str, table: str, record_id: str, *lines: str) -> Row:
        payload = {"table": table, "record_id": record_id, "line_ids": list(lines)}
        return row("events", f"EVT-{number:03d}", at, kind=kind, payload=payload)

    agreed = datetime(2026, 1, 1, tzinfo=UTC)
    ordered = datetime(2026, 11, 24, 9, tzinfo=UTC)
    billed = datetime(2026, 12, 1, 9, tzinfo=UTC)
    advised = datetime(2026, 12, 1, 9, 5, tzinfo=UTC)
    scheduled = datetime(2026, 12, 1, 9, 10, tzinfo=UTC)
    received = datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
    due = datetime(2026, 12, 9 if scenario_id == "S2" else 4, 10, tzinfo=UTC)

    # Document IDs are scoped to a single scenario.
    party = {"supplier_id": "SUP-001", "currency": "EUR"}
    yield row("suppliers", "SUP-001", agreed, name=supplier)
    yield row("materials", "VAN", agreed, name="Vanillin", category="Flavours", unit="kg")
    if scenario_id == "S4":
        yield row("materials", "EMT", agreed, name="Ethyl maltol", category="Flavours", unit="kg")
    yield row(
        "contracts",
        "C-207",
        agreed,
        **party,
        material_id="VAN",
        price_cents=1310,
        valid_from=agreed.date(),
        valid_to=date(2026, 12, 31),
    )
    yield event(1, agreed, "contract", "contracts", "C-207")

    # Material, quantity in kg, PO unit cents, invoiced unit cents.
    items = [("VAN", 2000, 1310, 1420)]
    if scenario_id == "S4":
        items.append(("EMT", 2000, 1140, 1250))

    yield row("purchase_orders", "PO-806", ordered, **party)
    po_lines = []
    for number, (material, kg, price, _) in enumerate(items, 1):
        line_id = f"PO-806-{number}"
        po_lines.append(line_id)
        yield row(
            "po_lines",
            line_id,
            ordered,
            po_id="PO-806",
            line_no=number,
            material_id=material,
            quantity_kg=kg,
            price_cents=price,
        )
    yield event(2, ordered, "purchase_order", "purchase_orders", "PO-806", *po_lines)

    yield row("invoices", "INV-1042", billed, **party, invoice_date=billed.date())
    invoice_lines = []
    for number, (material, kg, _, price) in enumerate(items, 1):
        line_id = f"INV-1042-{number}"
        invoice_lines.append(line_id)
        yield row(
            "invoice_lines",
            line_id,
            billed,
            invoice_id="INV-1042",
            line_no=number,
            po_line_id=po_lines[number - 1],
            material_id=material,
            quantity_kg=kg,
            price_cents=price,
        )
    yield event(3, billed, "invoice", "invoices", "INV-1042", *invoice_lines)

    # Historical advice supplied with the case, before any December 4 evidence.
    yield row(
        "recommendations",
        "REC-001",
        advised,
        claim="Vanillin on INV-1042 line 1 is 8.4% above contract C-207.",
        action=f"Call {supplier} about the vanillin price difference.",
        figures={"cost_per_kg_cents": 1420, "variance_pct": "8.4", "overcharge_cents": 220_000},
        assumptions=["C-207 covers all 2,000 kg of vanillin on INV-1042 line 1."],
        status="open",
    )
    yield row(
        "evidence_links",
        "LINK-001",
        advised,
        recommendation_id="REC-001",
        doc_type="invoice",
        document_id="INV-1042",
        line_id="INV-1042-1",
        role="invoiced_price",
    )
    yield row(
        "evidence_links",
        "LINK-002",
        advised,
        recommendation_id="REC-001",
        doc_type="contract",
        document_id="C-207",
        line_id=None,
        role="agreed_price",
    )
    yield event(4, advised, "recommendation", "recommendations", "REC-001")
    yield row(
        "scheduled_actions",
        "CALL-001",
        scheduled,
        kind="call",
        due_at=due,
        owner="Category buyer",
        recommendation_id="REC-001",
    )
    yield event(5, scheduled, "scheduled_action", "scheduled_actions", "CALL-001")

    if scenario_id == "S5":
        # A second delivery has its own event, but the original invoice identity.
        yield event(6, received, "invoice", "invoices", "INV-1042", *invoice_lines)
        return

    material, amount, reference = _CREDITS[scenario_id]
    yield row("credit_memos", "CM-0311", received, **party)
    yield row(
        "credit_lines",
        "CM-0311-1",
        received,
        memo_id="CM-0311",
        line_no=1,
        material_id=material,
        amount_cents=amount,
        reason="Unit price correction",
        invoice_line_id=reference,
    )
    yield event(6, received, "credit_memo", "credit_memos", "CM-0311", "CM-0311-1")
