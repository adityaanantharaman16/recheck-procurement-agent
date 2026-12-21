# Recheck

A procurement buyer has a supplier call at 10:00. At 07:30 a credit memo arrives. What did the buyer know when they scheduled the call, and which invoice line does the new document reference?

**Phase 1** provides a reproducible, offline replay of five synthetic cases. The original recommendation is a dated fixture. Recalculation, matching, model-generated advice, alerts and the [proposed web interface](docs/recheck-concept.png) are later milestones.

## Run the demo

Install Make and [uv](https://docs.astral.sh/uv/). From the repository root, run

```sh
make seed
make step
```

Press Enter for the next event or type `q` to quit. The first run uses the lockfile to prepare a local Python 3.11 environment. It may download Python and packages. After setup, the demo needs no API keys or network services. Use `UV_OFFLINE=1 make step` to try it offline.

### Inspect the exact moment the credit becomes available

```sh
make replay AS_OF=2026-12-04T07:29:59Z
make replay AS_OF=2026-12-04T07:30:00Z
```

The first replay ends with the scheduled call. The second adds CM-0311 for €2,200 against INV-1042, line 1. Both include the original €2,200 price discrepancy, which was already known on 1 December. The arrival of the credit is the new fact.

| Command | Result |
| --- | --- |
| `make scenarios` | List the five cases |
| `make run` | Print the full S1 timeline |
| `make step SCENARIO=S4` | Inspect a two-material order one event at a time |
| `make replay SCENARIO=S3 JSON=1` | Print the event payloads, documents, lines, context and evidence links as JSON |
| `uv run --locked python -m delivery.cli replay --help` | List all replay options |
| `make test` | Run the pytest suite against isolated databases |
| `make check` | Run tests, lint and formatting checks |

The default database is `.local/recheck.sqlite3`. Running `make seed` again leaves an identical file untouched. A file with different contents is preserved. For a fresh file, use the same `DB` argument on each command, e.g. `make seed DB=.local/second.sqlite3` followed by `make step DB=.local/second.sqlite3`.

## What's in the replay

All times use UTC in a simulated 2026 calendar. Each case includes a contract, purchase order, invoice, original recommendation, scheduled call and final delivery. The recommendation cites C-207 and INV-1042 line 1. The invoice bills 2,000 kg of vanillin at €14.20/kg against €13.10/kg agreed. The initial fixture records an 8.4% difference.

| Case | Final delivery on 4 December at 07:30 | Scheduled call |
| --- | --- | --- |
| S1 | €2,200 credit for the vanillin line | 4 Dec at 10:00 |
| S2 | €1,000 partial credit for the same line | 9 Dec at 10:00 |
| S3 | Credit from the supplier with no invoice reference | 4 Dec at 10:00 |
| S4 | Credit for ethyl maltol on line 2 of the same invoice | 4 Dec at 10:00 |
| S5 | Second delivery of INV-1042 with the same document identity | 4 Dec at 10:00 |

The buyer's original advice remains visible at the end of each replay. The CLI never contacts a supplier, changes a calendar or connects to an ERP.

## How the evidence is stored

- [Synthetic fixtures](data/scenarios.py) use seed `20261201` to assign fictional supplier names. Hand-specified document amounts and times keep each scenario stable. The expected outcomes live in [tests](tests/test_scenarios.py) outside the replay database.
- [Pydantic models](core/models.py) and the [SQLite schema](core/schema.sql) define 19 tables. A scenario ID scopes all identities and foreign keys. Money is stored in integer cents, credit amounts are positive, and quantities use whole kilograms. Each record has a UTC `available_at` timestamp.
- [Seeding](data/seed.py) validates the records and replays each case before publishing the database. The audit log records the 30 delivery events and 5 original recommendations. Market data, estimates, notifications and feedback tables start empty.
- [Replay](core/replay.py) orders events by availability and then ID. It resolves each event's references at that event's own timestamp, even during a full replay. The optional cutoff is inclusive and must contain a timezone. A future appointment may be visible as soon as its scheduling event arrives.
- [CLI](delivery/cli.py) reads the database in read-only mode. Duplicate deliveries retain separate event IDs and share the original invoice. All five cases contain synthetic data only.
