"""Render a clock-limited replay as source documents, changes and an audit timeline."""

from datetime import datetime

from agent.advice import money, unit
from agent.service import find
from core.calculations import compute_cost
from data.scenarios import SCENARIOS

TITLES = {
    **SCENARIOS,
    "S1": "Vanillin price variance",
    "S2": "Partial credit",
    "S3": "Unlinked credit",
    "S4": "Two-material order",
    "S5": "Invoice intake",
    "S6": "Average vanillin cost",
    "S7": "Freight adjustment",
    "S8": "Market benchmark",
    "S9": "Regional forecasts",
    "S10": "Citrus blend launch",
    "S11": "Shipment cost drivers",
    "S12": "USD invoice",
}


def date(at, full=False):
    instant = datetime.fromisoformat(at)
    return f"{instant.day} {instant:%b}" + (f" {instant.year}" if full else "")


def row(label, value):
    return {"label": label, "value": str(value)}


def document(event, lines_by_id):
    kind, rec = event["kind"], event["record"]
    lines = event["lines"]
    key = rec["id"]
    title = kind.replace("_", " ").capitalize()
    materials = event["context"].get("materials", {})
    rows = []
    ref = ref_id = total = None
    label = f"{key} · {title}"
    symbol = "$" if rec.get("currency") == "USD" else "€"
    if kind == "contract":
        summary = unit(rec["price_cents"], symbol) + "/kg"
        rows = [
            row("Material", materials[rec["material_id"]]),
            row("Supplier", event["context"]["supplier"]),
            row("Valid through", date(rec["valid_to"], True)),
        ]
        total = row("Agreed price", summary)
    elif kind in ("purchase_order", "invoice"):
        for line in lines:
            name = materials[line["material_id"]]
            rows.extend(
                [
                    row(f"Line {line['line_no']} · {name}", f"{line['quantity_kg']:,} kg"),
                    row("Unit price", unit(line["price_cents"], symbol) + "/kg"),
                ]
            )
        if len(lines) == 1 and kind == "invoice":
            label = f"{key} · Line 1"
            po = lines_by_id[lines[0]["po_line_id"]]
            ref_id = po["po_id"]
            ref = f"{ref_id} · Line {po['line_no']}"
        total = row(
            "Total", money(sum(line["price_cents"] * line["quantity_kg"] for line in lines), symbol)
        )
        summary = rows[1]["value"] if len(lines) == 1 else total["value"]
    elif kind == "credit_memo":
        line = lines[0]
        matched = lines_by_id.get(line["invoice_line_id"])
        if matched:
            ref_id = matched["invoice_id"]
            ref = f"{ref_id} · Line {matched['line_no']}"
            rows = [
                row(materials[line["material_id"]], f"{matched['quantity_kg']:,} kg"),
                row(
                    "Credit per kg",
                    unit(compute_cost(line["amount_cents"], matched["quantity_kg"]), symbol),
                ),
            ]
        else:
            ref = "No invoice line reference"
            rows = [
                row("Material", materials[line["material_id"]]),
                row("Supplier", event["context"]["supplier"]),
            ]
        summary = money(line["amount_cents"], symbol)
        total = row("Total credit", summary)
    elif kind == "sales_estimate":
        title = "Sales estimate"
        label = f"{key} · {rec['country']}"
        summary = f"{rec['volume']:,} units"
        rows = [
            row("Product", rec["product"]),
            row("Country", rec["country"]),
            row("Version", rec["version"]),
        ]
        total = row("Forecast", summary)
    elif kind == "index_value":
        title = "Simulated index" if key.startswith("SIM-") else "Market index"
        label = f"{key} · {title}"
        summary = rec["value"]
        rows = [
            row("Series", rec["series"]),
            row("Period", rec["period"]),
            row("Vintage", rec["vintage_date"]),
        ]
        total = row("Index level", summary)
    elif kind == "fx_rate":
        title = "FX rate"
        label = f"{key} · USD to EUR"
        summary = f"€{rec['rate']} / $1"
        rows = [row("Rate date", rec["rate_date"]), row("Currency pair", "USD / EUR")]
        total = row("Exchange rate", summary)
    else:
        raise ValueError("Unsupported document type.")
    return dict(
        id=key,
        kind=title,
        date=date(rec.get("invoice_date", rec["available_at"]), True),
        label=label,
        summary=summary,
        rows=rows,
        total=total,
        reference=ref,
        reference_id=ref_id,
        botanical="VAN" in materials and all(line["material_id"] == "VAN" for line in lines),
    )


def comparison(result):
    left, right = result["before"], result["after"]
    rows = []

    def add(name, fn):
        rows.append(dict(label=name, before=fn(left), after=fn(right)))

    kind = result["kind"]
    if kind == "launch":
        for country in left["volumes"]:
            add(f"{country} · units", lambda d, c=country: f"{d['volumes'][c]:,}")
        add("Lead market", lambda d: d["leader"])
    else:
        if kind == "index":
            add("Price index", lambda d: d["index_value"])
            add("Index change", lambda d: d["index_change_pct"] + "%")
        if kind == "fx":
            add("USD to EUR", lambda d: "€" + d["rate"])
        add("Cost per kg", lambda d: unit(d["cost_per_kg_cents"]))
        if kind == "drivers":
            for material in left["contributions_cents"]:
                add(material, lambda d, m=material: money(d["contributions_cents"].get(m, 0)))
        else:

            def variance(d):
                pct = d["variance_pct"]
                return ("" if pct.startswith("-") or pct == "0.0" else "+") + pct + "%"

            add("Variance", variance)
            if kind not in ("index", "fx"):
                add("Overcharge", lambda d: money(d["overcharge_cents"]))
    rows.append(dict(label="Advice", before=result["original_action"], after=result["action"]))
    return rows


def timing(event, now):
    if not event:
        return "No scheduled action"
    scheduled = event["record"]
    seconds = (
        datetime.fromisoformat(scheduled["due_at"]) - datetime.fromisoformat(now)
    ).total_seconds()
    if seconds < 0:
        return "Past the scheduled time"
    days, minutes = divmod(int(seconds // 60), 1440)
    hours, minutes = divmod(minutes, 60)
    bits = [f"{n}{u}" for n, u in [(days, "d"), (hours, "h"), (minutes, "m")] if n]
    return f"{' '.join(bits) or '0m'} before the {scheduled['kind']}"


def present(events, steps, result, feedback_id=None, feedback=None):
    case = events[0]["scenario_id"]
    now = events[-1]["available_at"]
    lines = {line["id"]: line for event in events for line in event["lines"]}
    docs = {}
    audit = []

    def log(kind, title, detail, key=None):
        audit.append(
            dict(
                at=event["available_at"],
                kind=kind,
                title=title,
                detail=detail,
                source_id=key,
                step=_step,
            )
        )

    for _step, event in enumerate(events, 1):
        rec, kind = event["record"], event["kind"]
        if kind == "recommendation":
            refs = ", ".join(item["line_id"] or item["document_id"] for item in event["evidence"])
            log(
                kind,
                rec["action"],
                f"{rec['claim']} Sources · {refs}. {' '.join(rec['assumptions'])}",
            )
        elif kind == "scheduled_action":
            due = datetime.fromisoformat(rec["due_at"])
            log(
                kind,
                f"{rec['kind'].capitalize()} scheduled",
                f"{rec['owner']} · {date(rec['due_at'])} at {due:%H:%M} UTC",
            )
        else:
            doc = document(event, lines)
            key = doc["id"]
            repeat = key in docs
            docs[key] = doc
            detail = doc["summary"] + (" · " + doc["reference"] if doc["reference"] else "")
            log(
                kind,
                doc["kind"] + " " + key + (" received again" if repeat else " received"),
                detail,
                key,
            )
    # Keep the triggering evidence first, then the original references and other context.
    advice = find(events, "recommendation")
    scheduled = find(events, "scheduled_action")
    if result:
        source = result["source_id"]
        keys = [source, *[x["document_id"] for x in advice["evidence"]], *reversed(docs)]
        if result["kind"] == "fx":
            keys.insert(1, result["after"]["rate_id"])
        view = {
            k: result[k]
            for k in (
                "decision",
                "headline",
                "message",
                "reason",
                "needs_confirmation",
                "changed",
                "flagged",
                "source_id",
            )
        }
        view.update(
            before_date=date(advice["available_at"]),
            after_date=date(now),
            timing=timing(scheduled, now),
            rows=comparison(result),
        )
        view["reason"] = view["reason"].replace(" UTC.", ".").replace(" is due today", " is today")
        if result["match"] == "initial":
            view.update(
                headline=result["headline"],
                message=result["message"],
                reason=" ".join(advice["record"]["assumptions"]),
                rows=view["rows"][:-1],
                after_date="",
            )
        else:
            if result["match"] in ("exact", "uncertain"):
                log("recheck", "Evidence rechecked", result["detail"], source)
            log(
                "decision",
                result["decision"].replace("_", " ").capitalize(),
                result["reason"],
                source,
            )
    else:
        keys = list(reversed(docs))
        source = keys[0]
        doc = docs[source]
        view = dict(
            decision="EVIDENCE",
            source_id=source,
            headline=f"{doc['kind']} received.",
            timing="Awaiting recommendation",
            message=f"{source} · {doc['summary']}",
            reason="Only documents available at this point in the replay are visible.",
            needs_confirmation=False,
            flagged=False,
            before_date="",
            after_date="",
            changed=False,
            rows=[],
        )
    if result and result["mode"] == "live":
        note = result["explanation"] or result.get("classification", "").replace("_", " ")
        log("model", "Recorded review · " + result["model"], note, source)
        if result["tools"]:
            log("tools", "Evidence tools", ", ".join(result["tools"]), source)
        if result["match"] != "initial" and note:
            view["reason"] += f" {note}"
    return dict(
        scenario=case,
        title=TITLES[case],
        steps=steps,
        step=len(events),
        at=now,
        view=view,
        mode=result["mode"] if result else "offline",
        documents=[docs[k] for k in dict.fromkeys(keys) if k in docs],
        audit=audit,
        feedback_id=feedback_id,
        feedback=feedback,
    )
