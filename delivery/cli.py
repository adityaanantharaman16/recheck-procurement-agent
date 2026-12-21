"""Local, read-only scenario replay after a single explicit seeding step."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import AwareDatetime, TypeAdapter

from core.replay import replay
from core.store import LedgerError, open_ledger, timestamp
from data.scenarios import SCENARIOS, SEED
from data.seed import seed_database

app = typer.Typer(
    help="Recheck · Replay synthetic procurement records in the order they became available.",
    add_completion=False,
    pretty_exceptions_show_locals=False,
)
DEFAULT_DB = Path(".local/recheck.sqlite3")
Database = Annotated[Path, typer.Option("--db", help="Local SQLite database path.")]


@contextmanager
def cli_errors() -> Iterator[None]:
    try:
        yield
    except (OSError, OverflowError, sqlite3.Error, ValueError) as exc:
        typer.secho(f"Error: {exc}", fg="red", err=True)
        raise typer.Exit(1) from exc


@app.command()
def seed(db: Database = DEFAULT_DB) -> None:
    """Create the five synthetic cases without overwriting an existing database."""
    with cli_errors():
        created = seed_database(db)
        with open_ledger(db) as ledger:
            count = ledger.execute("SELECT count(*) FROM events").fetchone()[0]
        result = "Created" if created else "Already seeded"
        typer.echo(f"{result} {db} · {len(SCENARIOS)} scenarios · {count} events · seed {SEED}")


@app.command()
def scenarios(db: Database = DEFAULT_DB) -> None:
    """List the cases available to replay."""
    with cli_errors(), open_ledger(db) as ledger:
        for (case,) in ledger.execute(
            "SELECT DISTINCT scenario_id FROM events ORDER BY scenario_id"
        ):
            typer.echo(f"{case}  {SCENARIOS.get(case, 'Synthetic scenario')}")


def parse_cutoff(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        # Pydantic rejects malformed offsets. Exclude plain Unix timestamps as well.
        if "T" in value.upper() or " " in value:
            return TypeAdapter(AwareDatetime).validate_python(value).astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    raise LedgerError(
        "Use an ISO timestamp with a timezone for --as-of, e.g. 2026-12-04T07:30:00Z."
    )


def euros(cents: int) -> str:
    whole, fraction = divmod(cents, 100)
    return f"€{whole:,}.{fraction:02d}"


def display_time(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b %Y  %H:%M")


def describe(event: dict[str, Any]) -> Iterator[str]:
    record = event["record"]
    context = event["context"]
    materials = context.get("materials", {})
    if event["kind"] == "contract":
        material = materials[record["material_id"]]
        yield f"{context['supplier']} · {material} at {euros(record['price_cents'])}/kg"
    elif event["kind"] in ("invoice", "purchase_order"):
        if record["available_at"] != event["available_at"]:
            yield f"Redelivery of the document first seen on {display_time(record['available_at'])} UTC"
        for line in event["lines"]:
            name = materials[line["material_id"]]
            yield (
                f"Line {line['line_no']} · {name} · {line['quantity_kg']:,} kg "
                f"at {euros(line['price_cents'])}/kg"
            )
    elif event["kind"] == "recommendation":
        yield record["claim"]
        yield f"Price difference · {euros(record['figures']['overcharge_cents'])}"
        yield record["action"]
        sources = [item["line_id"] or item["document_id"] for item in event["evidence"]]
        yield f"Sources · {' and '.join(sources)}"
    elif event["kind"] == "scheduled_action":
        yield f"{record['owner']} · Supplier call on {display_time(record['due_at'])} UTC"
    elif event["kind"] == "credit_memo":
        for line in event["lines"]:
            name = materials[line["material_id"]]
            reference = line["invoice_line_id"] or "No invoice line reference"
            yield f"{name} · {euros(line['amount_cents'])} credit · {reference}"


def show_event(event: dict[str, Any]) -> None:
    title = event["kind"].replace("_", " ").capitalize()
    if title == "Recommendation":
        title = "Original advice (synthetic)"
    typer.echo()
    typer.secho(
        f"{display_time(event['available_at'])}   {title} · {event['record']['id']}",
        bold=True,
        fg="cyan",
    )
    for line in describe(event):
        typer.echo(f"    {line}")


@app.command("replay")
def replay_command(
    scenario: Annotated[str, typer.Argument(help="Case ID, e.g. S1.")],
    db: Database = DEFAULT_DB,
    as_of: Annotated[
        str | None, typer.Option(help="Inclusive ISO timestamp with timezone.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Emit the full records as JSON.")] = False,
    step: Annotated[bool, typer.Option("--step", help="Pause between events.")] = False,
) -> None:
    """Show historical records and advice. No automatic decisions are made in Phase 1."""
    if as_json and step:
        raise typer.BadParameter("Choose either --json or --step.")
    with cli_errors(), open_ledger(db) as ledger:
        case = scenario.upper()
        cutoff = parse_cutoff(as_of)
        events = replay(ledger, case, cutoff)
        if as_json:
            typer.echo(json.dumps(list(events), indent=2, ensure_ascii=False))
            return
        label = f"through {timestamp(cutoff)}" if cutoff else "UTC"
        typer.secho(f"Recheck   /   {case}   /   Synthetic replay   /   {label}", bold=True)
        seen = False
        for event in events:
            if step and seen:
                choice = typer.prompt(
                    "Enter for next event or q to stop", default="", show_default=False
                )
                if choice.strip().lower() == "q":
                    return
            show_event(event)
            seen = True
        if not seen:
            typer.echo("No evidence available yet.")
        else:
            typer.echo(
                "\nEnd of replay · Phase 1 shows recorded evidence and historical advice only."
            )


if __name__ == "__main__":
    app()
