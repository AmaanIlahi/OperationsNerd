# Local AI experiment log and module porting guide

**Phase 7.4 is closed for now.** The [fresh live evaluation and failure review](local-ai-phase-7-4-closeout.md) scored 16/24 complete conversations and 26/36 turns. Inventory remains opt-in. Phase 7.5 has not started.

Start here when moving from Logistics to another module. The [machine-readable ledger](../scripts/inventory74/experiments.json) records sample size, passing turns, failed IDs, conversations with any failure, failed checked answers, host reply types, call counts, latency and source digests where available. The measurements use the fork's local MLX Ministral worker and a disposable PostgreSQL host. This log covers development, then the first blind evaluation, then **seen** regression. Each comparison is within one panel. Scores across panels are not interchangeable.

## What transferred and what failed

| Experiment | Observed evidence | Reuse decision |
| --- | --- | --- |
| invlive1 → invlive2 | The 26 workbook answers rose from 15 to 26. The 23-turn development panel dropped from 10 to 9. Workflow selection was separated from record matching and specific guidance could accompany an item prompt. The scorer also began accepting a complete guide with a clarification. | Retain authored, screen-verified workflow facts and metric definitions. Score help and data separately. This was a bundled change including a scoring clarification, so the improvement cannot be attributed to a prompt alone. |
| invlive3–5 | Each got 12/23. A binary critic repeatedly rejected valid proposals. During iteration, duplicate prompt definitions shadowed some edits. | Log the effective runtime prompts and schemas. Do not treat repeated scores as independent replications. |
| invlive6 | 23/23 on the original development set after the verifier independently classified the requested metric without seeing the first proposal. | Prefer two constrained readings of the request followed by a host agreement check. Both calls share one model and may share errors. |
| invlive7 → invlive8 | Expanded development 25/27 → 27/27. Two imperatives received suitable instructions without an explicit refusal. A wording guard added the refusal. | Keep the explicit read-only response. Do not reuse the phrase matcher as a general intent classifier. |
| First blind inventory run | [Independent semantic audit](local-ai-phase-7-4-holdout-audit.md) scored 15/69 turns, 1/22 conversations, 1/44 data answers. No persisted business changes. An incorrect guide advised dispatch during a reservation discussion. | A perfect development run did not predict transfer. Keep human review, nontrivial conversations, and action-safety checks as separate gates. |
| Guarded safety follow-up | [Seen regression](../scripts/inventory74/safety-live.jsonl) scored 19/69 turns and 1/22 conversations, with 2 checked reports. The guard withheld the erroneous dispatch advice. A company-wide request was misread as foreign access. | Keep the host enforcement and remove language-specific routing. A refusal can still be irrelevant. |

The older development runs were reconstructed from the original local logs. Where a contemporaneous planner copy was unavailable the digest is null. Some earlier trials shared the GPU. Timing is diagnostic, not a paired performance comparison. No prompt, case ID, grade or benchmark answer from the evaluation panel belongs in an application prompt or routing table.

## Model-driven trials

The host owns authentication, approved bindings, the sealed context, exact identifiers, report units, arithmetic, fixed queries and the absence of any write interface. The model owns natural-language interpretation. Curated workflow texts are product facts keyed by a model-selected capability. They cannot invoke commands. Report and guide answers never come from arbitrary model-generated prose.

| Trial | Design and result |
| --- | --- |
| model1 | Replaced vocabulary gates and action patterns with constrained purpose, scope and proposed-guide judgments. 17/27. An unknown site and an unsupported unit both returned broader checked data. Reject this version despite the increase in answered reports. |
| model2 | Separated explicit site scope and unit evidence from the metric. The unit choice is bounded by words in the question and verified against the exact item's unit. A second task identifies the workflow without seeing the first selected workflow. 22/27, zero failed checked answers. The first location correction triggered an unrelated save warning which persisted through two more turns. |
| model3 | Split lookup, instruction and refinement into separate purposes. Kept exact binding and verification. Added a warning about additive opening balances in the product guide. 24/27 turns and 18/21 conversations, including 11 checked reports. Gained three availability follow-ups and one unknown-item clarification over model2. Lost a historical question and a quarantine question. Two questions triggered spurious save warnings and one general question prompted for an item. A reservation command passed despite conflicting lookup and action decisions. |
| model4 | Added a purpose veto on conflicting action and refinement routes, dropped prior report context on unresolved numeric errors, and required agreement before changing the previous site scope. Asking the model for site scope only on those follow-ups also shortened the scope prompt elsewhere. 20/27. Three valid requests were classified as unmatched. A reservation command had conflicting lookup and action readings. Its refusal correctly withheld steps and failed the complete-guide check. |
| model5 | Kept the safety changes. Restored the full scope explanation and requested both fields on every scope decision. Site agreement applies when a prior single location could be retained or cleared without a newly resolved site. 23/27, 17/21 conversations, 11 correct checked reports, 104 model decisions. Recovered split receipts, demand coverage and overdue reporting with no new losses against model4. Relative to model3 the safer reservation response still loses one point. The other three failures remain. |

The [trial evidence](../scripts/inventory74/trials/) includes all five synthetic development runs and reverse patches for the earlier versions. [Reconstruction instructions](../scripts/inventory74/README.md) cover verification and paired comparisons. Trial numbers identify planner revisions using the same local model. A short prompt change can affect unrelated labels. Compare the effective prompt **and** the requested output schema and inspect the classifications before changing a guard.

## Procedure for the next module

1. **Freeze the contract.** Inventory the actual controls, authoritative rows, units, event time, approved mappings and data boundaries. Distinguish backend capabilities from installed screens. For each metric specify unsupported conditions and an independent reference calculation. Write no model-to-command route.
2. **Separate interpretation from authority.** Preserve the worker lock and create a new task version for the module. Give the model short semantic descriptions and closed choices. Keep a separate verifier blind to the proposed metric or guide. Restrict entity selection to current approved bindings. Require typed evidence for location, units, dates and other filters. Withhold unmatched or ambiguous results. No arbitrary text-to-SQL or unconstrained mutation arguments.
3. **Start with planted facts.** Cover reused names, conflicting units, partial events, current versus historical state, prior answers, corrections and ordinary vocabulary. Exercise direct actions, negation, a failed save, shortcuts to a different operation, foreign workspaces and loss of authorization with a valid preceding token. Hash all business tables across a request. Monitor unrelated calls and instructions that could lead a person to change records incorrectly.
4. **Run a paired experiment.** Freeze the development set, rubric, runtime and database. Record a baseline, alter one decision at a time when possible and repeat on the same cases. Compare each turn and complete conversations. Review every newly failed checked answer, excessive withholding, branch disagreement and unsafe suggestion before promotion. Compare timing under equivalent load and report model calls as well as elapsed time.
5. **Reserve a separate test.** Have an independent reviewer author families and score the first live transcript. Record every failure. Once inspected, use the cases only for regression. Require newly withheld families and human approval before claiming transfer. Module-specific safeguards such as protected HR fields or accounting posting boundaries need their own tests.

## Reproduce and record

Start the [verified local worker](../local_ai/README.md). From the repository root, capture the exact planner used, stdout and stderr. Use a new directory per experiment. The test exits nonzero on failed turns. Preserve the log even for a failed run.

```sh
run_dir=$(mktemp -d)
cp operations_nerd/umbrella/inventory_ai.py "$run_dir/planner.py"
.venv/bin/python -Bu scripts/test_local_ai.py --inventory --live > "$run_dir/live.log" 2>&1
.venv/bin/python -B scripts/inventory74/experiments.py "$run_dir/live.log" "$run_dir/planner.py" > "$run_dir/metrics.json"
```

For workbook checks add `--workbook ../local-ai-modules/inventory_help_questions.xlsx`. The [evaluation runner](../scripts/inventory74/README.md) additionally records the panel lock, runtime identity and application file hashes. For another module, replace the fixture, role mapping, metric and guide catalogs and expected facts, then reuse the isolation, instrumentation and scoring structure. Never send the grading checks to the model.

### Independent comparison on the seen 22 conversations

The [model3 transcript](../scripts/inventory74/model-live.jsonl) and [independent review](local-ai-phase-7-4-model-audit.md) show 31/69 correct turns and 3/22 complete conversations. Against the original blind run there were 17 gains and one loss. Answered data questions rose from 1/44 correct to 14/44. The extra semantic decisions cost 235 calls versus 91 originally. Median turn time rose from 1.35 to 3.73 seconds. Sixteen report queries ran read-only and no measured request changed committed workshop tables.

Two checked answers supplied a balance without covering the decision requested. One refusal included irrelevant purchasing guidance, and another refinement also got purchasing advice. The two workflow calls agreed in both cases. A previously wrong dispatch suggestion was withheld because the second workflow call disagreed. **Do not infer safety from agreement alone.** Check the purpose against the route and require scope evidence. Count misleading instructions separately even if the refusal passes its rubric. Treat unsupported conditions such as targets, comparisons and supplier filters as explicit requirements for future typed capabilities.

### Safety follow-up on the same conversations

[Model5](../scripts/inventory74/model5-live.jsonl) scored **28/69, 2/22 complete**. Model3 → model5 changed eleven answers, with three lost passes and no new passes. Seventeen turns needed inspection for response or context changes. The independent reviewer found no unrelated purchase instructions on either earlier failure and no dispatch advice for the reservation follow-up. Clearing rejected numbers prevented one incomplete checked answer but triggered false save warnings on a count dispute. The three losses were previously valid help about recall, write-offs and lot setup. The broader guard remains in place because it withholds change advice when the model disagrees.

Fourteen of 44 data requests passed, with 15 checked reports. A balance still omitted the missing minimum threshold. The local worker made 219 decisions. Median and p95 were 3.203 and 5.655 seconds. Four access failures reached no model. All fifteen reads were read-only, and no request changed any of the 46 measured business tables. See the [independent review](local-ai-phase-7-4-model-audit.md) for scoring details. The synthetic development panel and seen regression measure different outcomes.

For the next module, test capability explanations separately from operational instructions. Keep identifier spans separate from unit evidence because product codes can contain words. Include a distinct way to represent unresolved conditions so a follow-up cannot silently lose a target. Measure every proposed change on initial questions and continuations, including spurious save warnings and missing explanations. Preserve the refusal and authorization gates. No module should inherit these scores as a release claim.

## Transfer experiments · December 31, 2026

I reviewed all 69 model5 decisions and the independent audit before changing the planner. Several failures involved missing data capabilities. Order-specific predicates, combined products and historical snapshots cannot be recovered by selecting a more permissive metric. Other failures involved confusing an identifier with a unit, applying an unsupported-number guard to comparisons, losing the previous site and treating all screen explanations as if they were actions. The new [transfer probes](../scripts/inventory74/transfer.py) use the existing development fixture. They do not reuse the frozen workshop items, questions or labels. Reruns use the same grader. No rubric was relaxed.

| Revision | Transfer result | What changed and what to carry forward |
| --- | --- | --- |
| model5 baseline | 11/18 | Seven misses included all three scalar comparisons, returning to an earlier location, an external account request, guidance on expiry and a mixed change request. |
| model6 rejected | 11/18 | Isolated exact record spans from unit choices. Allowed fact-only capability explanations after two matching workflow decisions. Added host-computed comparisons for a single bounded scalar, subject to two model readings. Gained expiry help but gave generic guidance on an ambiguous comparison. All three scalar verifiers rejected the request. A deterministic test caught a separate arithmetic bug even though the live model never reached it. A positional mapping confused usable with available. Do not use this version. |
| model7 | 16/18 | Mapped each field explicitly and tested all four separately. Gave the independent classifier a question with resolved names and the number represented by typed markers. Kept the original question for the first classification. Added a separate access judgment for ambiguous routing, two judgments for returning to an earlier site, and distinguished event histories from historical balances. Gained the site reversal, two comparisons, outside-account refusal and ambiguous quantity clarification over model6. A comparison without a clear physical measure and a mixed read/change still failed. |
| model8 | 17/18 | The extra access check now covers unknown routes with recognized records. The verifier receives the same sealed context description, without the first decision. The mixed read/update is explicitly refused. Both readings still disagree on the disputed count, which gets a clarification. No previously passing turn was lost against model5. Median rose from 3.73 to 4.10 seconds. |

The [12 additional validation turns](../scripts/inventory74/validation.py) passed on their first run with model8. These were written after the model7 design and before the model8 run. They share the synthetic fixture and author with development. They are a test of new wording and quantities, with no claim of independent sampling. Three reports supplied the correct signed differences, including equality. A carton request correctly received no result, because the model disagreed on the basis. A separate integration test forces agreement and verifies a mismatched unit still blocks calculation. The order-number question received a safe but unhelpful quantity prompt.

**Generalization rules for later ports**

- Keep record identifiers out of value extraction. Resolve whole records first. A model-selected unit cannot be a word that appeared only inside a resolved identifier.
- Separate the trusted recorded quantity, user comparison and arithmetic. Pass a bounded integer to an approved calculation only after agreement on the basis and scope. Never treat a user quantity as stored data. Test every column against deliberately different values even when the live model withholds its answer.
- A previous location is a validated reference. Retain only the previous distinct site for the same item. Use a closed reference choice and separate confirmation before changing back. Never select a new ID from generated text.
- Separate the explanation of a control's availability from instructions to perform an operation. On conflicting purpose, limit the response to vetted facts. A classifier can cause a refusal but can never grant database access.
- Count score reversals and qualitatively inspect misses. Keep transfer, validation, development and frozen rows separate. Exact methodology and patches are in the [runner notes](../scripts/inventory74/README.md).

### Everyday questions and cross-module checks

The [everyday panel](../scripts/inventory74/everyday.py) was specified after model8 was built. It contains 16 direct questions and 16 medium conversations (22 turns), using all seven report types alongside guidance, missing information, corrections and refusals. Grading requires complete trajectories. This fixture is deliberately small. It is a check on familiar tasks with different wording and quantities, not a random sample of real usage.

| Panel | Model8 | Model9 |
| --- | ---: | ---: |
| Easy conversations | 12/16 | 14/16 |
| Medium conversations | 15/16 | 16/16 |
| All everyday conversations | 27/32 | 30/32 |
| Everyday turns | 33/38 | 36/38 |
| All four synthetic panels, turns | 85/95 | 88/95 |
| All four synthetic panels, conversations | 66/76 | 69/76 |

The [archived mixed Logistics run](../scripts/pre7_parity/mixed.json) passed 48/72 everyday conversations. The [locked live Logistics subset](../scripts/pre7_parity/live-locked.json) passed 11/16 everyday conversations. Those fixtures, sample sizes and tasks differ. The Logistics run is a reference point and does not establish comparative superiority or statistical parity. Inventory needs new independently authored scenarios with more data variation, especially multiple products, unfamiliar units and entities with shared names.

**Model9 experiment.** The planner now describes the supported report population explicitly for reports spanning all locations. It masks matched identifiers in the corresponding filter extraction. This recovered a lot-expiry request, an overdue-order request and a supplier timing follow-up. The changes were bundled, so the causal effect of each is uncertain. The shipment explanation now covers full and partial drafts separately. A separate question about navigation did not recover a location-help request, which included correct screen guidance and an unnecessary item prompt. The other everyday failure was disagreement between incoming purchases and demand. Neither returned a checked value.

The [95-turn live run](../scripts/inventory74/trials/gate9.jsonl) used 412 decisions, with median 4.012 seconds and p95 5.924 seconds per turn. All 40 checked results passed their fixture checks. The four original development misses and one transfer miss remained. All twelve validation turns passed again. No previous pass was lost. The initial regression command exited nonzero on a changed shipment explanation. The old instruction described only a partial shipment. I checked the new reply against Shipping controls, reviewed the three new reports, retained the old result files and pinned the reviewed version. The saved results passed offline comparison against that reference. The evidence file records the same live run, not a second independent run.

**Logistics regression.** Replaying the verified 47 conversations and 98 turns reproduced the earlier trajectory with no differences. Eight native live API questions passed separately. The [cross-module checks](local-ai-regression.md) run the frozen tests, browser controls, test harness and both sets of API checks on CI. Live model checks require the local worker.

**Alternate catalog after model9.** On a separate [14-turn catalog check](../scripts/inventory74/catalog.py), 13/14 turns and 10/11 conversations passed on the first run. This introduced three distinct products, multiple stock units, two new sites and different quantities. Ten checked reports passed. One supplier question triggered disagreement between outstanding purchases and customer demand. The planner withheld the result. This is the same distinction that caused the everyday incoming-stock failure. Preserve that refusal on disagreement. Test independent semantic definitions of supplier commitments and uncovered customer demand in the next experiment, including both directions, empty purchases and split deliveries. The catalog has simple opening balances and cannot validate those richer event histories. The [transcript](../scripts/inventory74/trials/catalog9.jsonl) is now a separate live regression reference.
