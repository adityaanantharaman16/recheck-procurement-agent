"""Invariants shared by all Phase 1 scenarios, independent of the CLI."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.models import TABLES, Event, PurchaseOrderLine, Supplier

SCHEMA = Path(__file__).resolve().parents[1] / "core" / "schema.sql"
AT = "2026-12-04T07:30:00Z"


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript(SCHEMA.read_text())
        yield conn


def test_every_table_has_a_model_and_a_scenario_scoped_key(db):
    tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
    assert {name for (name,) in tables} == set(TABLES)
    for table, model in TABLES.items():
        columns = db.execute(f"PRAGMA table_info({table})").fetchall()
        assert {col[1] for col in columns} == set(model.model_fields)
        assert [(c[1], c[5]) for c in columns if c[5]] == [("scenario_id", 1), ("id", 2)]
        assert any(c[1] == "available_at" and c[3] for c in columns)


def test_replay_times_are_canonical_utc(db):
    supplier = Supplier(
        id="S", scenario_id="S1", name="Example", available_at="2026-12-04T08:30:00+01:00"
    )
    assert supplier.model_dump(mode="json")["available_at"] == AT
    for bad_time in ["2026-12-04T07:30:00", "2026-12-04T07:30:00.123Z", "tomorrow"]:
        with pytest.raises(ValidationError):
            Supplier(id="S", scenario_id="S1", name="Example", available_at=bad_time)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO suppliers VALUES ('S1', 'S', ?, 'Example')", (bad_time,))


def test_scenarios_can_reuse_ids_but_cannot_borrow_foreign_keys(db):
    db.execute("INSERT INTO suppliers VALUES ('S1', 'S', ?, 'Supplier A')", (AT,))
    order = "INSERT INTO purchase_orders VALUES ('S2', 'PO', ?, 'S', 'EUR')"
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute(order, (AT,))
    db.execute("INSERT INTO suppliers VALUES ('S2', 'S', ?, 'Supplier B')", (AT,))
    db.execute(order, (AT,))


def test_line_identity_and_material_must_match_across_documents(db):
    db.execute("INSERT INTO suppliers VALUES ('S1', 'S', ?, 'Supplier')", (AT,))
    db.executemany(
        "INSERT INTO materials VALUES ('S1', ?, ?, 'Example', 'Flavours', 'kg')",
        [("A", AT), ("B", AT)],
    )
    db.execute("INSERT INTO purchase_orders VALUES ('S1', 'PO', ?, 'S', 'EUR')", (AT,))
    order_line = "INSERT INTO po_lines VALUES ('S1', ?, ?, 'PO', 1, 'A', 2000, 1310)"
    db.execute(order_line, ("L1", AT))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        db.execute(order_line, ("L2", AT))
    db.execute("INSERT INTO invoices VALUES ('S1', 'I', ?, 'S', 'EUR', '2026-12-01')", (AT,))
    line = "INSERT INTO invoice_lines VALUES ('S1', 'I1', ?, 'I', 1, 'L1', ?, 2000, 1420)"
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute(line, (AT, "B"))
    db.execute(line, (AT, "A"))


@pytest.mark.parametrize("price", [-1, 0, 13.1, 1310.0, True, "1310", 2**63])
def test_prices_require_positive_sqlite_integer_cents(price):
    with pytest.raises(ValidationError, match="price_cents"):
        PurchaseOrderLine(
            id="L",
            scenario_id="S1",
            available_at=AT,
            po_id="PO",
            material_id="A",
            line_no=1,
            quantity_kg=2000,
            price_cents=price,
        )


def test_delivery_payload_cannot_carry_an_answer_key():
    with pytest.raises(ValidationError, match="expected_decision"):
        Event(
            id="E",
            scenario_id="S1",
            available_at=AT,
            kind="invoice",
            payload={
                "table": "invoices",
                "record_id": "I",
                "line_ids": ["L"],
                "expected_decision": "NOTIFY_NOW",
            },
        )
