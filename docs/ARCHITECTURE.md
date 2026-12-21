# How an update becomes a decision

## Data flow

```mermaid
flowchart LR
  S[Seeded SQLite records] --> R[As-of replay]
  R --> M[Resolve evidence links]
  M -->|Unrelated or duplicate| A[Audit]
  M -->|Uncertain| C[Ask for confirmation]
  M -->|Exact| F[Python calculations]
  F --> J[Local rules or Claude tools]
  J --> P[Interruption policy]
  C --> P
  P --> D[Alert, digest or log]
  D --> A
  D --> B[Buyer feedback]
  B --> E[Evaluation report]
  R --> E
```

1. [Seeding](../data/seed.py) validates every record against [Pydantic models](../core/models.py) and the [19-table SQLite schema](../core/schema.sql). Each scenario is independent. Documents and deliveries have separate identities. Seed 20261201 assigns fictional suppliers while the commercial facts remain hand-checkable.
2. [Replay](../core/replay.py) orders events by availability and ID. Each document, source line, evidence link and related record must already be available at the event being expanded. Scheduling a future appointment is legitimate information as soon as it is scheduled.
3. [Matching](../core/matching.py) prioritizes explicit references. Same supplier, material and month without a line reference requires confirmation. An explicit reference to a different line never becomes a fuzzy match. Duplicate IDs and stale revisions cannot apply a change twice.
4. [Analysis](../core/analysis.py) rebuilds the original figures from linked facts. [Calculations](../core/calculations.py) use integer cents, whole kilograms and Decimal rates. The variance compares totals before rounding. FX uses the rate for the invoice business date, subject to the visibility cutoff.
5. [Review](../agent/service.py) compares the new action with the original action implied by the linked evidence. [Local decisions](../agent/advice.py) work without credentials. [Claude's tool loop](../agent/claude.py) exposes only a time-limited set of documents and calculation tools. No arbitrary SQL, clock changes or external actions are exposed. The final response must select an allowed action, cite observed driver names when required and leave numeric statements to Python. Conflicting price, index and launch decisions fail closed. The classifier cannot approve an uncertain credit.
6. [Policy](../core/policy.py) reads [policy.yaml](../policy.yaml). Ambiguity triggers immediate confirmation. A changed action due before the next digest triggers an alert. A later action change is flagged for the digest. With the same action, a movement of at least 2% or €1,000 qualifies for the digest. Smaller movements are logged. The default dispatch is Monday at 08:00 UTC.
7. [Activity](../core/activity.py) stores the evidence review, decision and any notification locally. Stable IDs keep refreshes idempotent. Ratings update the latest feedback label and leave historical audit entries. The demo previews a digest rather than operating a background mail scheduler.
8. [Evaluation](../evals/runner.py) compares output with [hand-labelled cases](../evals/reference.py). It scores the unrelated event and duplicate independently, counts missed urgent changes, and measures local time through message generation. Buyer feedback is separate from the expected decisions. The paired experiment alternates condition order and withholds the past advice in blind trials, while retaining the same underlying evidence.

## Scenario library

| ID | Evidence | Outcome under the default policy |
| --- | --- | --- |
| S1 | CM-0311 credits €2,200 against INV-1042 line 1 before the call | Notify now. The price returns to €13.10/kg. |
| S2 | Partial credit of €0.50/kg | Digest. €13.70/kg leaves a 4.6% difference. |
| S3 | Credit lacks an invoice reference | Ask now. Leave the amount unapplied. |
| S4 | Same supplier, different material | No recheck. |
| S5 | Same invoice delivered twice | Keep both arrivals and count the invoice once. |
| S6 | New delivery moves the weighted average from €13.10 to €13.40 | Digest. |
| S7 | Freight correction of €40 | Log only. |
| S8 | Simulated market index rises 6% before Friday's call | Notify now. Negotiate a partial increase. |
| S9 | France's volume rises to 11,110 units | Log only. Germany still leads. |
| S10 | France's forecast reaches 12,800 against Germany's 12,000 | Notify now. Discuss a France-first launch. |
| S11 | Cost remains €10/kg while the largest contributor changes | Identify ethyl maltol. Log the mix change. |
| S12 | USD invoice issued at €0.90 per dollar arrives when the latest rate is €0.93 | Use €13.50/kg at the invoice-date rate. Queue for digest. |

The S11 and S12 interruption labels are policy assumptions. In S11 the action remains monitoring the mix. In S12 the check remains open and the unit cost moves by more than 2%. The simulated meetings in S8 and S10 precede the Monday digest.

## Boundaries

This is a local demonstration on fictional transactions. It has no ERP connector, supplier messaging, multi-user access control or production service. The browser server listens on IPv4 loopback. Optional API requests happen only through the explicitly invoked CLI. The standalone market loader keeps real published snapshots separate from simulated observations. Local metrics describe this scenario library and hardware, with no claim of live-model or real-world performance.
