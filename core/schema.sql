-- Independent scenarios may reuse every business identifier.
-- All timestamps are UTC and have fixed second precision for as-of comparisons.
PRAGMA foreign_keys = ON;

CREATE TABLE suppliers (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    name TEXT NOT NULL,
    PRIMARY KEY (scenario_id, id)
) STRICT;

CREATE TABLE materials (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit TEXT NOT NULL CHECK (unit = 'kg'),
    PRIMARY KEY (scenario_id, id)
) STRICT;

CREATE TABLE contracts (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    supplier_id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    valid_from TEXT NOT NULL CHECK (valid_from IS date(valid_from)),
    valid_to TEXT NOT NULL CHECK (valid_to IS date(valid_to) AND valid_to >= valid_from),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, supplier_id) REFERENCES suppliers,
    FOREIGN KEY (scenario_id, material_id) REFERENCES materials
) STRICT;

CREATE TABLE purchase_orders (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    supplier_id TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, supplier_id) REFERENCES suppliers
) STRICT;

CREATE TABLE po_lines (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    po_id TEXT NOT NULL,
    line_no INTEGER NOT NULL CHECK (line_no > 0),
    material_id TEXT NOT NULL,
    quantity_kg INTEGER NOT NULL CHECK (quantity_kg > 0),
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, po_id, line_no),
    UNIQUE (scenario_id, id, material_id),
    FOREIGN KEY (scenario_id, po_id) REFERENCES purchase_orders,
    FOREIGN KEY (scenario_id, material_id) REFERENCES materials
) STRICT;

CREATE TABLE invoices (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    supplier_id TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    invoice_date TEXT NOT NULL CHECK (invoice_date IS date(invoice_date)),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, supplier_id) REFERENCES suppliers
) STRICT;

CREATE TABLE invoice_lines (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    invoice_id TEXT NOT NULL,
    line_no INTEGER NOT NULL CHECK (line_no > 0),
    po_line_id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    quantity_kg INTEGER NOT NULL CHECK (quantity_kg > 0),
    price_cents INTEGER NOT NULL CHECK (price_cents > 0),
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, invoice_id, line_no),
    UNIQUE (scenario_id, id, material_id),
    FOREIGN KEY (scenario_id, invoice_id) REFERENCES invoices,
    FOREIGN KEY (scenario_id, po_line_id, material_id)
        REFERENCES po_lines (scenario_id, id, material_id)
) STRICT;

CREATE TABLE credit_memos (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    supplier_id TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, supplier_id) REFERENCES suppliers
) STRICT;

CREATE TABLE credit_lines (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    memo_id TEXT NOT NULL,
    line_no INTEGER NOT NULL CHECK (line_no > 0),
    material_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    reason TEXT NOT NULL,
    invoice_line_id TEXT,  -- A missing reference is a valid, ambiguous delivery.
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, memo_id, line_no),
    FOREIGN KEY (scenario_id, memo_id) REFERENCES credit_memos,
    FOREIGN KEY (scenario_id, material_id) REFERENCES materials,
    FOREIGN KEY (scenario_id, invoice_line_id, material_id)
        REFERENCES invoice_lines (scenario_id, id, material_id)
) STRICT;

-- Market values retain decimal precision as text. Multiple vintages of a
-- published series may describe the same period.
CREATE TABLE fx_rates (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    rate_date TEXT NOT NULL CHECK (rate_date IS date(rate_date)),
    base_currency TEXT NOT NULL CHECK (base_currency GLOB '[A-Z][A-Z][A-Z]'),
    quote_currency TEXT NOT NULL CHECK (quote_currency GLOB '[A-Z][A-Z][A-Z]'),
    rate TEXT NOT NULL,
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, rate_date, base_currency, quote_currency, available_at)
) STRICT;

CREATE TABLE index_values (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    series TEXT NOT NULL,
    period TEXT NOT NULL CHECK (period IS date(period)),
    value TEXT NOT NULL,
    vintage_date TEXT NOT NULL CHECK (vintage_date IS date(vintage_date)),
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, series, period, vintage_date)
) STRICT;

CREATE TABLE sales_estimates (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    product TEXT NOT NULL,
    country TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    volume INTEGER NOT NULL CHECK (volume >= 0),
    as_of TEXT NOT NULL CHECK (as_of IS date(as_of)),
    PRIMARY KEY (scenario_id, id),
    UNIQUE (scenario_id, product, country, version)
) STRICT;

CREATE TABLE recommendations (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    claim TEXT NOT NULL,
    action TEXT NOT NULL,
    figures TEXT NOT NULL CHECK (json_valid(figures) AND json_type(figures) = 'object'),
    assumptions TEXT NOT NULL CHECK (json_valid(assumptions) AND json_type(assumptions) = 'array'),
    status TEXT NOT NULL,
    PRIMARY KEY (scenario_id, id)
) STRICT;

-- The importer resolves each polymorphic document and line at the link time.
CREATE TABLE evidence_links (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    recommendation_id TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    document_id TEXT NOT NULL,
    line_id TEXT,
    role TEXT NOT NULL,
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, recommendation_id) REFERENCES recommendations
) STRICT;

CREATE TABLE scheduled_actions (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    kind TEXT NOT NULL,
    due_at TEXT NOT NULL CHECK (due_at IS strftime('%Y-%m-%dT%H:%M:%SZ', due_at)),
    owner TEXT NOT NULL,
    recommendation_id TEXT NOT NULL,
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, recommendation_id) REFERENCES recommendations
) STRICT;

-- Two deliveries may point at the same immutable record.
CREATE TABLE events (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    kind TEXT NOT NULL,
    payload TEXT NOT NULL CHECK (json_valid(payload) AND json_type(payload) = 'object'),
    PRIMARY KEY (scenario_id, id)
) STRICT;

CREATE INDEX event_order ON events (scenario_id, available_at, id);

CREATE TABLE notifications (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    recommendation_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('NOTIFY_NOW', 'NEXT_DIGEST', 'LOG_ONLY')),
    reason TEXT NOT NULL,
    message TEXT NOT NULL,
    sent_at TEXT CHECK (sent_at IS strftime('%Y-%m-%dT%H:%M:%SZ', sent_at)),
    needs_confirmation INTEGER NOT NULL CHECK (needs_confirmation IN (0, 1)),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, recommendation_id) REFERENCES recommendations,
    FOREIGN KEY (scenario_id, event_id) REFERENCES events
) STRICT;

CREATE TABLE feedback (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    notification_id TEXT NOT NULL,
    useful INTEGER NOT NULL CHECK (useful IN (0, 1)),
    PRIMARY KEY (scenario_id, id),
    FOREIGN KEY (scenario_id, notification_id) REFERENCES notifications
) STRICT;

CREATE TABLE audit_log (
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    available_at TEXT NOT NULL CHECK (available_at IS strftime('%Y-%m-%dT%H:%M:%SZ', available_at)),
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    details TEXT NOT NULL CHECK (json_valid(details) AND json_type(details) = 'object'),
    PRIMARY KEY (scenario_id, id)
) STRICT;

CREATE INDEX audit_order ON audit_log (scenario_id, available_at, id);
