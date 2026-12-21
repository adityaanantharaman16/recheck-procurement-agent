# Recheck development notes

Phase 1 is the data and replay milestone. Review each phase with the owner before starting the next. Use Codex for development. The owner has put Claude Code on hold pending organizational approval. The proposed runtime API integration belongs to Phase 3.

| Phase | Review milestone |
| --- | --- |
| 1. Data and schema | Generate S1–S5 with a fixed seed and step through S1 from the CLI. |
| 2. Recalculation and matching | Test cost per kg, variance, totals and currency conversion. Check S1–S5 and S12 against hand-verified values. Distinguish exact links, uncertain matches, unrelated events and duplicate deliveries. |
| 3. Recommendations | Let the model request evidence and Python calculations through tools. Verify that S1 cites CM-0311 and the revised €13.10/kg figure. |
| 4. Interruption policy | Test all twelve scenarios against the expected actions and notification timing. Record each recheck and decision. |
| 5. Evaluation | Measure recall, unrelated rechecks, figure accuracy, decision agreement, missed urgent changes and latency. Compare S11 with and without prior advice across repeated runs. |
| 6. Demo | Build the [approved interface concept](recheck-concept.png), record S1 and S10, and verify setup from a clean clone. |

Keep transaction data synthetic. Public index observations must respect the information available on the replay date. Use Python for arithmetic. Keep outcomes and future documents out of model inputs. Supplier contact and ERP writes are out of scope.
