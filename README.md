# Recheck

A buyer scheduled a supplier call for 10:00. At 07:30, a €2,200 credit landed against the exact invoice line that prompted the call. Recheck follows the evidence back to the original advice and tells the buyer what changed while there is still time to act.

[Watch the two-minute walkthrough](docs/recheck-walkthrough.mp4) · [Read the architecture](docs/ARCHITECTURE.md) · [Inspect a saved evaluation](docs/offline-evaluation.json)

![Recheck showing the updated supplier recommendation and linked credit memo](docs/recheck.png)

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Make. From the repository root run

```sh
make demo
```

Open [Recheck on localhost](http://127.0.0.1:8765). Use `make demo PORT=8766` if the port is busy. Without Make, use `uv run --locked python -m delivery.cli serve`. The first run can download Python 3.11 and locked packages. The default demo runs locally with synthetic transactions and no keys. Stop it with Ctrl+C.

### A two-minute tour

1. Start [one step before the credit](http://127.0.0.1:8765/?scenario=S1&step=5). Open the invoice and contract. The buyer was billed €14.20/kg against €13.10/kg for 2,000 kg.
2. Press **→**. The new memo clears the full discrepancy. Open the highlighted line to trace it back to the invoice. **←** hides the later document again. Space plays or pauses the timeline.
3. Switch to **S3**. The same amount arrived without a line reference. The buyer must confirm the link before the price can change.
4. Open [S10 before the meeting](http://127.0.0.1:8765/?scenario=S10&step=4). Advance once. France moves from second to first on projected unit volume.
5. Visit **Audit log** for the decision history and **Weekly digest** for changes that can wait. **Evaluations** reruns the checks and shows user ratings separately.

The browser labels its execution mode. Local rules use an original recommendation supplied with each case. The optional Claude path generates advice from tool results. All notifications are local. Nothing contacts a supplier, edits a calendar or writes to an ERP.

## CLI

```sh
make seed
make scenarios
make step SCENARIO=S1
make replay SCENARIO=S1 AS_OF=2026-12-04T07:29:59Z
make review SCENARIO=S1 AS_OF=2026-12-04T07:30:00Z JSON=1
make digest
make eval
make check
```

All case times are UTC. Cutoffs are inclusive and accept explicit offsets. `replay` with `JSON=1` returns only the records available so far. `review` with `JSON=1` includes the figures, action, decision, citations and policy reason. Try `uv run --locked python -m delivery.cli review S11 --blind --json` to withhold the earlier advice.

The seed file is `.local/recheck-v2.sqlite3`. The separate `.local/recheck-v2.activity.sqlite3` working copy holds local decisions and ratings. Neither goes into Git. The v2 filename preserves a prior five-case database. Use a fresh path such as `DB=.local/experiment.sqlite3` consistently on Make commands to start a new experiment. Repeated seeding leaves identical files untouched and refuses to replace different contents.

## What the evaluation establishes

The [offline reference run](docs/offline-evaluation.json) detected 10 of 10 relevant arrivals, ignored the unrelated one, recognized the duplicate separately, and matched the reference figures and interruption decisions for all 12 cases. It missed zero urgent action changes. These small, hand-labelled examples check the implementation. They cannot establish production accuracy or human agreement.

The driver test uses three shipment mixes, five pairs each. The local rules found the current driver in 15/15 runs with prior advice and 15/15 blind. The rules ignore prose by design. Measuring model anchoring requires the live experiment below. Each run saves a comparison with the last run of the same mode under `evals/results/`.

## Optional Claude integration

With authorized API access, set `ANTHROPIC_API_KEY` in the process environment. Keep secrets out of the repository. Commands with `--live` send synthetic evidence to Anthropic and can incur charges. No Claude Code installation is needed. The configured IDs are `claude-sonnet-5-5` for recommendations and `claude-haiku-5-5` for uncertain cases. Override with `RECHECK_MODEL` and `RECHECK_CLASSIFIER` to match account access.

```sh
uv run --locked python -m delivery.cli review S1 --as-of 2026-12-01T09:05:00Z --live
uv run --locked python -m delivery.cli review S1 --live
uv run --locked python -m delivery.cli serve --recorded
```

Recorded mode displays a saved non-blind review only when the case, clock, evidence and policy match. Otherwise the screen identifies itself as **Local rules**. The browser makes no API calls to Anthropic. To measure a real model, use `uv run --locked python -m delivery.cli eval --live`. This runs 12 cases and 30 driver trials, with multiple tool turns per model review. Rejected advice counts as a failure. Service or authentication errors stop the run. The included verification used scripted responses and the real SDK with an in-memory transport. No live model results are claimed.

## Market data

```sh
uv run --locked python -m delivery.cli indices --as-of 2026-12-16
```

The index command uses [bundled observations](data/indices.csv) unless `FRED_API_KEY` is set. With a key it requests a [date-specific FRED vintage](https://fred.stlouisfed.org/docs/api/fred/series_observations.html). Only observations available through the requested U.S. Central date are returned. S8 uses an explicitly simulated 6% move to keep its expected outcome reproducible.

Public observations are from the U.S. Bureau of Labor Statistics via FRED, Federal Reserve Bank of St. Louis. [Chemical preparations, WPU06790999](https://fred.stlouisfed.org/series/WPU06790999) uses the 13 November 2026 snapshot. [Flavor and perfume materials, WPU061403997](https://fred.stlouisfed.org/series/WPU061403997) uses the 15 December 2026 snapshot.

## Browser checks and recording

```sh
uv run --locked --group browser playwright install --only-shell chromium
make browser
make record
```

The browser tests use disposable local databases and check all 69 event positions at desktop and two phone widths. The recording command captures a fresh captioned walkthrough in real time. It replaces the local MP4 under `docs/`. The interface uses locally bundled [Inter](docs/Inter-LICENSE.txt) and [Source Serif 4](docs/SourceSerif-LICENSE.txt) from Fontsource.
