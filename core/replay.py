"""Reconstruct each event from the evidence available when it arrived."""

import sqlite3
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from core.models import TABLES
from core.store import LedgerError, decode, timestamp

DOCUMENTS = {
    "contract": "contracts",
    "purchase_order": "purchase_orders",
    "invoice": "invoices",
    "credit_memo": "credit_memos",
    "index_value": "index_values",
    "sales_estimate": "sales_estimates",
    "fx_rate": "fx_rates",
}
EVENT_TABLES = {
    **DOCUMENTS,
    "recommendation": "recommendations",
    "scheduled_action": "scheduled_actions",
}
LINE_TABLES = {
    "purchase_orders": ("po_lines", "po_id"),
    "invoices": ("invoice_lines", "invoice_id"),
    "credit_memos": ("credit_lines", "memo_id"),
}


class Snapshot:
    """Scope every lookup, including indirect references, to a case and instant."""

    def __init__(self, db: sqlite3.Connection, scenario: str, at: str):
        self.db = db
        self.scenario = scenario
        self.at = at

    def get(self, table: str, key: str) -> dict[str, Any]:
        # table comes from the mappings above, never directly from the event payload.
        if table not in TABLES:
            raise LedgerError("Unknown source table.")
        row = self.db.execute(
            f"SELECT * FROM {table} WHERE scenario_id = ? AND id = ? AND available_at <= ?",
            (self.scenario, key, self.at),
        ).fetchone()
        if row is None:
            raise LedgerError(f"Missing {table} record at {self.scenario} / {self.at}.")
        return decode(table, row)

    def lines(self, table: str, document_id: str) -> list[dict[str, Any]]:
        if table not in LINE_TABLES:
            return []
        source, parent_key = LINE_TABLES[table]
        rows = self.db.execute(
            f"""SELECT * FROM {source}
                WHERE scenario_id = ? AND {parent_key} = ? AND available_at <= ?
                ORDER BY line_no""",
            (self.scenario, document_id, self.at),
        )
        lines = [decode(source, row) for row in rows]
        if not lines:
            raise LedgerError(f"No lines available for {document_id} at {self.at}.")
        return lines

    def evidence(self, recommendation_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            """SELECT * FROM evidence_links
               WHERE scenario_id = ? AND recommendation_id = ? AND available_at <= ?
               ORDER BY id""",
            (self.scenario, recommendation_id, self.at),
        )
        links = [decode("evidence_links", row) for row in rows]
        if not links:
            raise LedgerError("Recommendation has no available supporting evidence.")
        for link in links:
            table = DOCUMENTS.get(link["doc_type"])
            if not table:
                raise LedgerError("Unknown evidence document type.")
            self.get(table, link["document_id"])
            if table in LINE_TABLES or link["line_id"] is not None:
                available = self.lines(table, link["document_id"])
                if not any(row["id"] == link["line_id"] for row in available):
                    raise LedgerError("Evidence must reference a known line on its document.")
        return links

    def expand(self, event: dict[str, Any]) -> dict[str, Any]:
        payload = event["payload"]
        table = EVENT_TABLES.get(event["kind"])
        if not table or payload["table"] != table:
            raise LedgerError(f"Invalid source for {event['id']}.")
        key = payload["record_id"]
        record = self.get(table, key)
        lines = self.lines(table, key)
        if [line["id"] for line in lines] != payload["line_ids"]:
            raise LedgerError(f"Event lines for {key} must list each available line once in order.")
        evidence = self.evidence(key) if table == "recommendations" else []
        context: dict[str, Any] = {}
        if "supplier_id" in record:
            context["supplier"] = self.get("suppliers", record["supplier_id"])["name"]
        for item in [record, *lines]:
            if "material_id" in item:
                material = item["material_id"]
                info = self.get("materials", material)
                context.setdefault("materials", {})[material] = info["name"]
            if item.get("invoice_line_id"):
                self.get("invoice_lines", item["invoice_line_id"])
            if "po_line_id" in item:
                self.get("po_lines", item["po_line_id"])
        if table == "scheduled_actions":
            self.get("recommendations", record["recommendation_id"])
        return {**event, "record": record, "lines": lines, "evidence": evidence, "context": context}


def replay(
    db: sqlite3.Connection, scenario: str, as_of: datetime | None = None
) -> Iterator[dict[str, Any]]:
    """An event may cite an earlier record, as with a duplicate invoice delivery."""
    if not db.execute("SELECT 1 FROM events WHERE scenario_id = ?", (scenario,)).fetchone():
        raise LedgerError(f"Unknown scenario {scenario}. Run 'scenarios' for available cases.")
    cutoff = timestamp(as_of) if as_of is not None else None
    rows = db.execute(
        """SELECT * FROM events
           WHERE scenario_id = ? AND (? IS NULL OR available_at <= ?)
           ORDER BY available_at, id""",
        (scenario, cutoff, cutoff),
    )
    for row in rows:
        event = decode("events", row)
        yield Snapshot(db, scenario, event["available_at"]).expand(event)
