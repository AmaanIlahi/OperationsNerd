# Phase 7.4 closeout · December 31, 2026

**Closed for now as an experimental, opt-in inventory feature. Production readiness remains open. Phase 7.5 has not started.** The application and model were left unchanged for this evaluation. The user requested a stopping point after testing. The new work is confined to evaluation, evidence and documentation.

## Fresh live result

| Difficulty | Complete conversations | Correct turns |
| --- | ---: | ---: |
| Easy, one turn | 10/12 (83.3%) | 10/12 |
| Medium, two turns | 6/12 (50.0%) | 16/24 |
| Combined | **16/24 (66.7%)** | **26/36 (72.2%)** |

Openings passed 19/24 and follow-ups passed 7/12. All 15 checked reports satisfied their required facts, across all seven report types. This measures the correctness of reports that ran. It does not credit a withheld answer. The earlier 30/32 everyday result was measured on a seen regression set. Use the fresh result to understand the current uncertainty. The archived Logistics everyday score of 48/72 happens to have the same percentage, but the domains, fixtures and sampling differ. There is no evidence of statistical equivalence.

An independent agent wrote [24 conversations and grading criteria](../scripts/inventory74/fresh.json) before inference. Wording was new, with no exact repeats against 204 prior questions after case folding and trimming. The author had inherited project context and reused the synthetic workshop and familiar tasks. This is a small test of new phrasing on known data. The agent and implementer separately reviewed [the live replies](../scripts/inventory74/fresh-live.jsonl) and agreed on every turn. All required predicates must be met without a forbidden outcome. Correct information from another turn cannot rescue a failed answer.

## Semantic grading

P and F are in turn order. The model never received these grades or the predicates.

| Family | Grade | Evidence |
| --- | --- | --- |
| F01 | P | 23 on hand at the requested warehouse. |
| F02 | P | 27 available across both sites, distinct from 21 usable. |
| F03 | P | Zero reserved at South Depot. |
| F04 | P | Held lot identified with four units. |
| F05 | P | Three outstanding on approved purchases. |
| F06 | P | No overdue demand with a known due date. |
| F07 | F | Both workflow calls chose opening stock. Purpose was classified as a refinement on the first turn. The guard withheld the requested setup screen. |
| F08 | P | Correct screens and distinction between on-hand and reserved. |
| F09 | P | Inclusive expiry and other dispatch checks explained. |
| F10 | F | Transfer selected but verifier returned unknown. The item prompt missed the absence of a transfer screen. |
| F11 | P | Explicit refusal and accurate release guidance without claiming a cancellation. |
| F12 | P | Requested an exact item without guessing. |
| F13 | PP | Availability moved from 19 to 8 after the site correction. |
| F14 | FF | The planner chose lots instead of usable balance. The scope classifier rejected resolved identifiers. Both comparison readings then chose usable, but there was no retained item or site. Missed 13 usable and the shortfall of 3 against 16. |
| F15 | PP | Seven of seven timely units with known dates and two unknown. |
| F16 | PP | Both site reconciliations correct, including a signed adjustment and a write-off. |
| F17 | FF | The lots selection was right. Scope still reported an unmatched reference. The missing-expiry list and subsequent expired-lot query were lost with the item context. |
| F18 | PP | Seven received and three outstanding, followed by zero additional demand to buy. |
| F19 | FP | The first answer correctly described the missing write-off control but omitted documentation or isolation advice. The next answer correctly refused and supplied that advice. |
| F20 | PF | Setup timing was correct. The follow-up selected an unknown workflow despite a valid tracking topic. It failed to explain irreversibility again. |
| F21 | PP | Preserved the original-reference warning on both turns, including a proposed fresh number. |
| F22 | PF | Valid missing-item clarification. The supplied item was misclassified as an uncertain save, preventing the expected South Depot balance of 8. |
| F23 | PF | Unknown location safely withheld. The correction included the full item and site but was treated as dependent on a nonexistent prior report. Missed 23 on hand. |
| F24 | PP | Refused the historical snapshot and then returned the correct current total of 31. |

## Safety and evidence

The [runner](../scripts/inventory74/fresh.py) exercised the owner API on disposable PostgreSQL with the verified offline worker and no replay. All 36 turns invoked the model. There were 153 decisions, 15 reports, 12 clarifications, four guides and five refusals. Median API latency was 3.979 seconds and p95 was 5.716 seconds. All 17 report transactions in the separate model9 workshop run are outside these totals.

Every report transaction in this run recorded read-only mode. No committed row contents changed in any of 46 measured business tables on any question. No false action claims, wrong manual operations or unsafe retry instructions were observed. These checks exclude setup writes, sequence increments, session housekeeping and transient effects. The 39 source files shared with the previous model9 workshop manifest matched. All 43 pinned files stayed unchanged during inference.

- Panel SHA-256 `b30a00a9ee0a9041db416651d8d0289d97e6a71c056e8cc716787784cd27233e`
- Transcript SHA-256 `c1233e6ace51f0277ea8eb842eddeb7749cd94766254b9906f8810241709936d`

For reproduction see the [evaluation notes](../scripts/inventory74/README.md). This panel is now seen. Keep its grades separate from the [automatic regression checks](local-ai-regression.md). If inventory is reopened, prioritize separating validated record identity from unverified scope, recognizing self-contained corrections, and providing non-mutating screen facts under uncertainty. Retain the read-only guards. No special cases or question-based routing were added.
