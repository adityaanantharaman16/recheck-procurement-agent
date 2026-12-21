"""Local, read-only scenario replay after a single explicit seeding step."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import AwareDatetime, TypeAdapter

from agent.advice import unit
from agent.claude import ClaudeReviewer
from agent.service import analyze
from core.activity import remember
from core.replay import replay
from core.store import LedgerError, open_ledger, timestamp
from data.indices import load_indices
from data.scenarios import SCENARIOS, SEED
from data.seed import seed_database
from delivery.runtime import digest, evaluations
from delivery.server import make_server
from evals.runner import format_report

app = typer.Typer(
    help="Recheck · Replay synthetic procurement records in the order they became available.",
    add_completion=False,
    pretty_exceptions_show_locals=False,
)
DEFAULT_DB = Path(".local/recheck-v2.sqlite3")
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
    """Create the twelve synthetic cases without overwriting an existing database."""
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
            "SELECT DISTINCT scenario_id FROM events ORDER BY length(scenario_id), scenario_id"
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
            sign = "$" if record["currency"] == "USD" else "€"
            yield (
                f"Line {line['line_no']} · {name} · {line['quantity_kg']:,} kg "
                f"at {unit(line['price_cents'], sign)}/kg"
            )
    elif event["kind"] == "recommendation":
        yield record["claim"]
        if "overcharge_cents" in record["figures"]:
            yield f"Price difference · {euros(record['figures']['overcharge_cents'])}"
        yield record["action"]
        sources = [item["line_id"] or item["document_id"] for item in event["evidence"]]
        yield f"Sources · {' and '.join(sources)}"
    elif event["kind"] == "scheduled_action":
        yield f"{record['owner']} · {record['kind'].capitalize()} on {display_time(record['due_at'])} UTC"
    elif event["kind"] == "fx_rate":
        yield f"{record['rate_date']} · {record['rate']} EUR per USD"
    elif event["kind"] == "sales_estimate":
        yield f"{record['country']} · {record['volume']:,} projected units of {record['product']}"
    elif event["kind"] == "index_value":
        yield f"Simulated {record['series']} · {record['period']} · {record['value']}"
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
    """Step through historical evidence and its local recheck. JSON gives raw events only."""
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
        prefix = []
        for event in events:
            if step and prefix:
                choice = typer.prompt(
                    "Enter for next event or q to stop", default="", show_default=False
                )
                if choice.strip().lower() == "q":
                    return
            show_event(event)
            prefix.append(event)
        if not prefix:
            typer.echo("No evidence available yet.")
        elif (result := analyze(prefix)) and result["match"] != "initial":
            remember(db, case, result)
            show_result(result)


def show_result(result):
    typer.secho(f"\n{result['decision']} · {result['mode']}", bold=True, fg="green")
    typer.echo(result["headline"])
    typer.echo(result["message"])
    if result["explanation"] and result["message"] != result["explanation"]:
        typer.echo(result["explanation"])
    typer.echo(result["reason"])
    if result["decision"] == "NEXT_DIGEST":
        typer.echo(f"Digest · {result['digest_at']}")
    if result.get("tools"):
        typer.echo("Tools · " + ", ".join(result["tools"]))


Live = Annotated[
    bool,
    typer.Option("--live", help="Use the Anthropic API on synthetic evidence. May incur charges."),
]


@app.command()
def review(
    scenario: str,
    db: Database = DEFAULT_DB,
    as_of: str | None = None,
    blind: bool = False,
    live: Live = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
):
    """Generate the original recommendation or reconsider the latest delivery."""
    with cli_errors(), open_ledger(db) as ledger:
        case = scenario.upper()
        events = list(replay(ledger, case, parse_cutoff(as_of)))
        result = analyze(events, blind=blind, judge=ClaudeReviewer() if live else None)
        if not result:
            raise LedgerError("No recommendation is due yet. Advance the replay clock.")
        remember(db, case, result)
        if as_json:
            typer.echo(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            show_result(result)


@app.command("digest")
def weekly(db: Database = DEFAULT_DB):
    """Show the upcoming digest across the twelve independent replays."""
    with cli_errors():
        for item in digest(db):
            flag = " · Flagged" if item["flagged"] else ""
            typer.echo(
                f"{item['at']} · {item['scenario']}{flag} · {item['headline']}\n{item['message']}\n"
            )


@app.command("eval")
def run_eval(db: Database = DEFAULT_DB, live: Live = False, results: Path = Path("evals/results")):
    """Score all cases and run paired anchoring trials. Live mode makes multiple paid requests."""
    with cli_errors():
        report, dest = evaluations(db, results, ClaudeReviewer() if live else None)
        typer.echo(format_report(report))
        typer.echo(f"\nSaved {dest}")
        if not report["passed"]:
            raise typer.Exit(1)


@app.command()
def indices(as_of: Annotated[str, typer.Option("--as-of")]):
    """Show a public index snapshot by Central date (YYYY-MM-DD). S8 stays synthetic."""
    with cli_errors():
        rows = load_indices(date.fromisoformat(as_of))
        typer.echo(json.dumps(rows, indent=2))


@app.command()
def serve(
    db: Database = DEFAULT_DB,
    port: Annotated[int, typer.Option(min=1, max=65535)] = 8765,
    recorded: Annotated[
        bool, typer.Option(help="Show matching saved non-blind Claude reviews where available.")
    ] = False,
):
    """Open a local-only web server. No model credentials are used."""
    with cli_errors():
        if not db.exists():
            seed_database(db)
        with make_server(db, port, recorded=recorded) as server:
            typer.echo(f"Recheck · http://127.0.0.1:{port} · synthetic data")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    app()
