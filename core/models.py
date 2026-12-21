"""Validated records for the synthetic procurement ledger."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    model_validator,
)
from typing_extensions import TypedDict


def _utc_second(value: datetime) -> datetime:
    # SQLite compares the canonical YYYY-MM-DDTHH:MM:SSZ strings chronologically.
    if value.microsecond:
        raise ValueError("Use whole seconds for replay timestamps")
    return value.astimezone(UTC)


Timestamp = Annotated[AwareDatetime, AfterValidator(_utc_second)]
Text = Annotated[str, Field(min_length=1)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
PositiveInt = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
PositiveDecimal = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scenario_id: Text
    id: Text
    available_at: Timestamp


class Supplier(Record):
    name: Text


class Material(Record):
    name: Text
    category: Text
    unit: Literal["kg"] = "kg"


class Contract(Record):
    supplier_id: Text
    material_id: Text
    price_cents: PositiveInt
    currency: Currency
    valid_from: date
    valid_to: date

    @model_validator(mode="after")
    def valid_interval(self) -> Self:
        if self.valid_to < self.valid_from:
            raise ValueError("Contract ends before its start date")
        return self


class PurchaseOrder(Record):
    supplier_id: Text
    currency: Currency


class PurchaseOrderLine(Record):
    po_id: Text
    line_no: PositiveInt
    material_id: Text
    quantity_kg: PositiveInt
    price_cents: PositiveInt


class Invoice(Record):
    supplier_id: Text
    currency: Currency
    invoice_date: date


class InvoiceLine(Record):
    invoice_id: Text
    line_no: PositiveInt
    po_line_id: Text
    material_id: Text
    quantity_kg: PositiveInt
    price_cents: PositiveInt


class CreditMemo(Record):
    supplier_id: Text
    currency: Currency


class CreditLine(Record):
    memo_id: Text
    line_no: PositiveInt
    material_id: Text
    amount_cents: PositiveInt
    reason: Text
    invoice_line_id: Text | None = None


class FxRate(Record):
    rate_date: date
    base_currency: Currency
    quote_currency: Currency
    rate: PositiveDecimal


class IndexValue(Record):
    series: Text
    period: date
    value: PositiveDecimal
    vintage_date: date


class SalesEstimate(Record):
    product: Text
    country: Text
    version: PositiveInt
    volume: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    as_of: date


class Recommendation(Record):
    claim: Text
    action: Text
    # Use integer cents or exact decimal strings, never binary floats.
    figures: dict[Text, StrictInt | Text]
    assumptions: list[Text]
    status: Text


class EvidenceLink(Record):
    recommendation_id: Text
    doc_type: Text
    document_id: Text
    line_id: Text | None = None
    role: Text


class ScheduledAction(Record):
    kind: Text
    due_at: Timestamp
    owner: Text
    recommendation_id: Text


class EventPayload(TypedDict):
    """The delivery envelope references a document, never a future outcome."""

    table: Text
    record_id: Text
    line_ids: list[Text]


class Event(Record):
    kind: Text
    payload: EventPayload


class Notification(Record):
    recommendation_id: Text
    event_id: Text
    decision: Literal["NOTIFY_NOW", "NEXT_DIGEST", "LOG_ONLY"]
    reason: Text
    message: str
    sent_at: Timestamp | None = None
    needs_confirmation: bool = False


class Feedback(Record):
    notification_id: Text
    useful: bool


class AuditEntry(Record):
    kind: Text
    record_id: Text
    details: dict[str, JsonValue]


# Insertion order respects foreign keys. Later phases populate the market,
# forecast and notification tables without adding those records to S1–S5.
TABLES: dict[str, type[Record]] = {
    "suppliers": Supplier,
    "materials": Material,
    "contracts": Contract,
    "purchase_orders": PurchaseOrder,
    "po_lines": PurchaseOrderLine,
    "invoices": Invoice,
    "invoice_lines": InvoiceLine,
    "credit_memos": CreditMemo,
    "credit_lines": CreditLine,
    "fx_rates": FxRate,
    "index_values": IndexValue,
    "sales_estimates": SalesEstimate,
    "recommendations": Recommendation,
    "evidence_links": EvidenceLink,
    "scheduled_actions": ScheduledAction,
    "events": Event,
    "notifications": Notification,
    "feedback": Feedback,
    "audit_log": AuditEntry,
}
