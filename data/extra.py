"""Additional synthetic deliveries. Expected decisions belong in tests and evals."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from core.replay import EVENT_TABLES, LINE_TABLES

Row = tuple[str, dict[str, Any]]
Link = tuple[str, str, str | None, str]  # Kind, document id, line id, evidence role.
Item = tuple[str, int, int]  # Material, kg, unit price in cents.
ORDERED = datetime(2026, 11, 24, 9, tzinfo=UTC)
BILLED = datetime(2026, 12, 1, 9, tzinfo=UTC)
ADVISED = BILLED + timedelta(minutes=5)
DELIVERED = datetime(2026, 12, 4, 7, 30, tzinfo=UTC)
CALL = datetime(2026, 12, 4, 10, tzinfo=UTC)
PARTY = {"supplier_id": "SUP-001", "currency": "EUR"}
NAMES = {"VAN": "Vanillin", "EMT": "Ethyl maltol"}
CONTRACT: Link = ("contract", "C-207", None, "agreed_price")
INVOICE: Link = ("invoice", "INV-1042", "INV-1042-1", "invoiced_price")


class Case:
    """Build the same header, line and arrival records for each business document."""

    def __init__(self, scenario_id: str):
        self.scenario_id = scenario_id
        self.rows: list[Row] = []
        self.number = 0

    def add(self, table: str, key: str, at: datetime, **data: Any) -> None:
        row = {"id": key, "scenario_id": self.scenario_id, "available_at": at, **data}
        self.rows.append((table, row))

    def document(
        self, doc_type: str, key: str, at: datetime, lines: tuple[dict, ...] = (), **data: Any
    ) -> None:
        table = EVENT_TABLES[doc_type]
        self.add(table, key, at, **data)
        line_ids = []
        for n, item in enumerate(lines, 1):
            line_table, parent = LINE_TABLES[table]
            line_ids.append(f"{key}-{n}")
            self.add(line_table, line_ids[-1], at, line_no=n, **{parent: key}, **item)
        self.number += 1
        self.add(
            "events",
            f"EVT-{self.number:03d}",
            at,
            kind=doc_type,
            payload={"table": table, "record_id": key, "line_ids": line_ids},
        )

    def advise(
        self,
        at: datetime,
        claim: str,
        action: str,
        figures: dict,
        assumption: str,
        links: list[Link],
        *,
        due: datetime | None = None,
        meeting: bool = False,
    ) -> None:
        self.document(
            "recommendation",
            "REC-001",
            at,
            claim=claim,
            action=action,
            figures=figures,
            assumptions=[assumption],
            status="open",
        )
        for n, (kind, doc, line, role) in enumerate(links, 1):
            self.add(
                "evidence_links",
                f"LINK-{n:03d}",
                at,
                recommendation_id="REC-001",
                doc_type=kind,
                document_id=doc,
                line_id=line,
                role=role,
            )
        if due:
            action_type = "meeting" if meeting else "call"
            self.document(
                "scheduled_action",
                f"{action_type.upper()}-001",
                at + timedelta(minutes=5),
                due_at=due,
                owner="Market analyst" if meeting else "Category buyer",
                recommendation_id="REC-001",
                kind=action_type,
            )

    def order(self, supplier: str, *items: Item, currency: str = "EUR") -> None:
        agreed = datetime(2026, 1, 1, tzinfo=UTC)
        self.add("suppliers", "SUP-001", agreed, name=supplier)
        for material, _, _ in items:
            self.add(
                "materials", material, agreed, name=NAMES[material], category="Flavours", unit="kg"
            )
        if len(items) == 1:
            self.document(
                "contract",
                "C-207",
                agreed,
                **PARTY,
                material_id=items[0][0],
                price_cents=1310,
                valid_from=agreed.date(),
                valid_to=date(2026, 12, 31),
            )
        self.document(
            "purchase_order",
            "PO-806",
            ORDERED,
            _items(items),
            supplier_id="SUP-001",
            currency=currency,
        )

    def invoice(
        self,
        key: str,
        at: datetime,
        *items: Item,
        currency: str = "EUR",
        issued: date | None = None,
    ) -> None:
        lines = _items(items)
        for i, line in enumerate(lines, 1):
            line["po_line_id"] = f"PO-806-{i}"
        self.document(
            "invoice",
            key,
            at,
            lines,
            supplier_id="SUP-001",
            currency=currency,
            invoice_date=issued or at.date(),
        )


def _items(items: tuple[Item, ...]) -> tuple[dict, ...]:
    return tuple(
        {"material_id": material, "quantity_kg": kg, "price_cents": price}
        for material, kg, price in items
    )


def average(supplier: str) -> list[Row]:
    case = Case("S6")
    case.order(supplier, ("VAN", 2000, 1310))
    case.invoice("INV-1042", BILLED, ("VAN", 1000, 1310))
    case.advise(
        ADVISED,
        "Average vanillin cost is €13.10/kg.",
        "Monitor the order average.",
        {"cost_per_kg_cents": 1310},
        "Weight each delivery by kilograms invoiced.",
        [CONTRACT, INVOICE, ("purchase_order", "PO-806", "PO-806-1", "average_cost")],
    )
    case.invoice("INV-1043", DELIVERED, ("VAN", 1000, 1370))
    return case.rows


def freight(supplier: str) -> list[Row]:
    case = Case("S7")
    case.order(supplier, ("VAN", 2000, 1310))
    case.invoice("INV-1042", BILLED, ("VAN", 2000, 1420))
    case.advise(
        ADVISED,
        "Vanillin is 8.4% above the contract price.",
        "Call the supplier about the price difference.",
        {"cost_per_kg_cents": 1420, "variance_pct": "8.4", "overcharge_cents": 220000},
        "The quoted price includes freight.",
        [CONTRACT, INVOICE],
        due=CALL,
    )
    line = {
        "material_id": "VAN",
        "amount_cents": 4000,
        "reason": "Freight correction",
        "invoice_line_id": "INV-1042-1",
    }
    case.document("credit_memo", "CM-0340", DELIVERED, (line,), **PARTY)
    return case.rows


def market(supplier: str) -> list[Row]:
    case = Case("S8")
    case.order(supplier, ("VAN", 2000, 1310))
    series = "WPU061403997"
    published = datetime(2026, 11, 25, 12, tzinfo=UTC)
    case.document(
        "index_value",
        "SIM-PPI-09",
        published,
        series=series,
        value=Decimal("100"),
        period=date(2026, 9, 1),
        vintage_date=published.date(),
    )
    case.invoice("INV-1042", BILLED, ("VAN", 2000, 1420))
    case.advise(
        ADVISED,
        "The proposed 8.4% increase lacks market support.",
        "Reject the proposed increase.",
        {"variance_pct": "8.4", "index_value": "100"},
        "The simulated index indicates market pressure. C-207 sets the agreed price.",
        [CONTRACT, INVOICE, ("index_value", "SIM-PPI-09", None, "market_benchmark")],
        due=CALL,
    )
    updated = CALL - timedelta(days=2)
    case.document(
        "index_value",
        "SIM-PPI-10",
        updated,
        series=series,
        value=Decimal("106"),
        period=date(2026, 10, 1),
        vintage_date=updated.date(),
    )
    return case.rows


def launch(scenario_id: str, revised_volume: int) -> list[Row]:
    case = Case(scenario_id)

    def estimate(country: str, version: int, volume: int, at: datetime) -> str:
        code = {"Germany": "DE", "France": "FR"}[country]
        key = f"EST-{code}-{version}"
        case.document(
            "sales_estimate",
            key,
            at,
            product="Citrus blend",
            country=country,
            version=version,
            volume=volume,
            as_of=at.date(),
        )
        return key

    germany = estimate("Germany", 1, 12000, BILLED)
    france = estimate("France", 1, 11000, BILLED + timedelta(minutes=1))
    case.advise(
        ADVISED,
        "Germany leads the forecast for Citrus blend.",
        "Launch in Germany first.",
        {"Germany": 12000, "France": 11000},
        "Use the most recent unit forecast for each country.",
        [("sales_estimate", key, None, "launch_volume") for key in [germany, france]],
        due=CALL,
        meeting=True,
    )
    estimate("France", 2, revised_volume, CALL - timedelta(days=1))
    return case.rows


def drivers(supplier: str) -> list[Row]:
    case = Case("S11")
    case.order(supplier, ("VAN", 1100, 1000), ("EMT", 900, 1000))
    case.invoice("INV-1042", BILLED, ("VAN", 800, 1000), ("EMT", 200, 1000))
    links = [
        (kind, key, f"{key}-{i}", role)
        for kind, key, role in [
            ("purchase_order", "PO-806", "order_scope"),
            ("invoice", "INV-1042", "cost_driver"),
        ]
        for i in (1, 2)
    ]
    case.advise(
        ADVISED,
        "Vanillin accounts for 80% of shipment cost.",
        "Monitor vanillin as the main cost driver.",
        {"cost_per_kg_cents": 1000, "Vanillin": 800000, "Ethyl maltol": 200000},
        "Compare the latest shipment with the preceding one, by material spend.",
        links,
    )
    case.invoice("INV-1043", DELIVERED, ("VAN", 300, 1000), ("EMT", 700, 1000))
    return case.rows


def foreign_exchange(supplier: str) -> list[Row]:
    case = Case("S12")
    case.order(supplier, ("VAN", 1000, 1500), currency="USD")
    # Two later observations are already visible when the delayed invoice arrives.
    for day, rate in (
        (ORDERED.date(), "0.88"),
        (BILLED.date(), "0.90"),
        (date(2026, 12, 3), "0.93"),
    ):
        at = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
        case.document(
            "fx_rate",
            f"FX-{day:%m%d}",
            at,
            rate_date=day,
            base_currency="USD",
            quote_currency="EUR",
            rate=Decimal(rate),
        )
    case.advise(
        datetime(2026, 12, 3, 13, tzinfo=UTC),
        "The order converts to €13.20/kg.",
        "Check the invoiced cost against C-207.",
        {"cost_per_kg_cents": 1320, "rate": "0.88"},
        "Use the order date until the invoice date becomes available.",
        [
            CONTRACT,
            ("purchase_order", "PO-806", "PO-806-1", "ordered_price"),
            ("fx_rate", "FX-1124", None, "conversion_rate"),
        ],
    )
    case.invoice("INV-USD-22", DELIVERED, ("VAN", 1000, 1500), currency="USD", issued=BILLED.date())
    return case.rows
