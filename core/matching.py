"""Resolve a recommendation's source lines, then screen later deliveries against them."""

from dataclasses import dataclass, field

from core.store import LedgerError


@dataclass
class Match:
    status: str
    detail: str
    lines: list[dict] = field(default_factory=list)


class Evidence:
    """Keep only the linked lines of each document, even on multi-material orders."""

    def __init__(self, previous: list[dict], links: list[dict]):
        self.documents: dict[str, list[dict]] = {}
        self.lines: dict[str, dict[str, dict]] = {}
        self.materials: dict[str, str] = {}
        self.latest: dict[tuple, dict] = {}
        sources = {(e["kind"], e["record"]["id"]): e for e in previous}
        for link in links:
            kind, doc, ref = link["doc_type"], link["document_id"], link["line_id"]
            event = sources.get((kind, doc))
            if not event:
                raise LedgerError(f"Missing source delivery for {doc}.")
            record = event["record"]
            self.documents.setdefault(kind, []).append(record)
            if kind == "sales_estimate":
                self.latest[(record["product"], record["country"])] = record
            if kind == "index_value":
                self.latest[(record["series"],)] = record
            self.materials.update(event["context"].get("materials", {}))
            if ref:
                item = next((line for line in event["lines"] if line["id"] == ref), None)
                if item is None:
                    raise LedgerError(f"Missing linked line {ref} on {doc}.")
                self.lines.setdefault(kind, {})[ref] = item

    def one(self, kind: str) -> dict:
        if not self.documents.get(kind):
            raise LedgerError(f"Missing linked {kind} evidence.")
        return self.documents[kind][0]

    def match(self, delivery: dict) -> Match:
        kind, new = delivery["kind"], delivery["record"]
        if kind == "sales_estimate":
            key = new["product"], new["country"]
            prior = self.latest.get(key)
            if prior and new["version"] > prior["version"]:
                self.latest[key] = new
                return Match("exact", f"Newer {new['country']} forecast for {new['product']}.")
        if kind == "index_value":
            key = (new["series"],)
            prior = self.latest.get(key)
            if prior and (new["period"], new["vintage_date"]) > (
                prior["period"],
                prior["vintage_date"],
            ):
                self.latest[key] = new
                return Match("exact", f"New observation of linked series {new['series']}.")
        if kind in ("credit_memo", "invoice"):
            source, key = (
                ("invoice", "invoice_line_id")
                if kind == "credit_memo"
                else ("purchase_order", "po_line_id")
            )
            return self._lines(delivery, source, key)
        if kind in ("contract", "purchase_order"):
            # A separate replacement document has no explicit predecessor field.
            for old in self.documents.get(kind, []):
                if old["supplier_id"] != new["supplier_id"]:
                    continue
                if kind == "contract":
                    same_item = old["material_id"] == new["material_id"]
                    overlap = (
                        old["valid_from"] <= new["valid_to"]
                        and new["valid_from"] <= old["valid_to"]
                    )
                else:
                    items = {x["material_id"] for x in self.lines[kind].values()}
                    same_item = any(x["material_id"] in items for x in delivery["lines"])
                    overlap = old["available_at"][:7] == new["available_at"][:7]
                if same_item and overlap:
                    return Match(
                        "uncertain",
                        "Supplier, material and period match. Confirm the replacement document.",
                    )
        return Match("unrelated", "No change to the linked evidence.")

    def _lines(self, delivery: dict, source: str, key: str) -> Match:
        new = delivery["record"]
        documents = {d["id"]: d for d in self.documents.get(source, [])}
        parent_key = "invoice_id" if source == "invoice" else "po_id"
        matched = []
        for item in delivery["lines"]:
            for ref, origin in self.lines.get(source, {}).items():
                parent = documents[origin[parent_key]]
                if (
                    new["supplier_id"] != parent["supplier_id"]
                    or item["material_id"] != origin["material_id"]
                ):
                    continue
                if item.get(key):
                    # An explicit link elsewhere must never fall back to fuzzy matching.
                    if item[key] != ref:
                        continue
                    if new["currency"] != parent["currency"]:
                        return Match("uncertain", "The linked line uses a different currency.")
                    matched.append(item)
                    break
                date = parent.get("invoice_date", parent["available_at"])
                if date[:7] == new.get("invoice_date", new["available_at"])[:7]:
                    return Match(
                        "uncertain",
                        "Supplier, material and month match, but the line reference is missing.",
                    )
        if matched:
            refs = ", ".join(dict.fromkeys(item[key] for item in matched))
            return Match("exact", f"Direct reference to {refs}.", matched)
        return Match("unrelated", "No linked line matches this delivery.")
