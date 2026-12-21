# Recheck milestones

| Phase | Delivered | Verification |
| --- | --- | --- |
| 1. Data and schema | Synthetic procurement ledger with as-of replay | Original five cases and credit cutoff |
| 2. Calculations and matching | Line resolution, ambiguity, deduplication, totals, FX and market observations | Unit tests, modified inputs and hand-checked amounts |
| 3. Recommendations | Local rules and opt-in Anthropic tools with recorded playback | Scripted replies and installed SDK against a mock transport. Live account validation remains open. |
| 4. Interruption policy | Configurable timing, digest, audit and buyer feedback | Twelve scenarios and threshold tests |
| 5. Evaluation | Saved reports, paired driver checks and comparison with prior runs | [Offline report](offline-evaluation.json). Model anchoring requires a live run. |
| 6. Demo | Responsive interface, interactive replay and [walkthrough](recheck-walkthrough.mp4) | Chromium tests at three viewport sizes |

See [setup and operation](../README.md) and [architecture and assumptions](ARCHITECTURE.md). The [original design concept](recheck-concept.png) and [implemented screen](recheck.png) are available for comparison.
