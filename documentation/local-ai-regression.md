# Local AI checks before adding a module

Run from the OperationsLogisticsNerd root with the development requirements installed. The database runners create disposable PostgreSQL clusters and ignore configured application databases.

## Automatic checks

```sh
.venv/bin/python -B scripts/local_ai_regression.py
```

The [test workflow](../.github/workflows/tests.yml) runs this command on pull requests and pushes to main or local-ai. It checks the packaged Pre7 worker and weights, JavaScript controls, grading code, and the registered delivery and inventory API tests. The API tests simulate the model. They exercise the actual host, database calculations, permission changes, malformed replies, scope enforcement and read-only behavior. The offline tests cannot detect a model interpretation change.

## Local performance checks

```sh
.venv/bin/python -B scripts/local_ai_regression.py --source ../logisticsnerd
.venv/bin/python -B scripts/local_ai_regression.py --live
```

The optional source path is a trusted checkout with verified archives as described in [Pre7 parity](../scripts/pre7_parity/README.md). It is needed only to reproduce source comparisons. The first command compares all 47 frozen conversations and their 98 turns, verifies the exact request and weight replay, and checks the result against the archived live trajectory. The second runs the existing eight live Logistics API requests and the live inventory regression suite. Start the [verified local worker](../local_ai/README.md) first. Both flags may be combined.

The inventory suite compares 95 turns from four panels on one synthetic business, then checks another 14 turns on an independent catalog with three additional products and two sites. The reference is the reviewed model9 run and a check that preserves every earlier model8 pass. The test pins the question and expectation digest. It also checks the evidence digests in the ledger. Each family starts with an empty context. It requires the expected set of turn IDs. A lost pass, wrong checked report, changed previously failing answer or changed previously correct answer blocks the regression check for review. For rolling dates, compare the number of days from the report date. A new pass cannot offset a loss. Preserve raw results and review altered advice even if the new answer passes the original predicate. Passing this check means the measured behavior was preserved. It is insufficient for release approval.

The workbook and the [69-turn workshop](../scripts/inventory74/README.md) have separate commands and rubrics. The workbook is an external file. The workshop uses a different fixture, ownership events and a table-by-table snapshot. Its score requires reading entire conversations. Compare the workshop on inventory or shared planner changes. Use the broader 910-case source comparison for changes to the shared Logistics runtime. Keep fully live runs separate from replay.

## Extending coverage

1. Add an isolated module suite to the runner registry. Retain all earlier suites. Include wrong module, disabled module, previous-session tokens, foreign business, read versus action, and disconnected owner checks. Assert no business writes on both successful and failed requests.
2. Freeze distinct everyday, safety, multi-turn and withheld questions before prompt iteration. Include common workplace shorthand, unfamiliar identifiers and realistic corrections. Separate easy and medium scores. Test the same skill with different facts and labels. Keep the prompt and classifier code free of fixture text, benchmark IDs, grades and lookup tables of questions.
3. Commit versioned evidence for every promoted panel, including the prompt and fixture hashes, expected answers, command, runtime and a list of prior passes. Add the live comparator under the live flag. Avoid approving a new baseline solely because the average went up.
4. Require review of every changed answer, particularly new verified calculations, missing qualifiers, advice about an irreversible action and changes in authorization. Compare computation time and call volume under equivalent load. Publish the limitations and open failures.

The [experiment journal](local-ai-experiments.md) records measured changes and open questions. The independent review and new families required by the [Phase 7 plan](local-ai-phase-7.md) remain separate release criteria.

## CRM since Phase 7.5

The same registry now checks core CRM separately from Logistics and Inventory. CI also exercises the frozen case digests and the CRM comparator. The live path retains both previous module suites, followed by 118 CRM turns across two businesses. The [workbook and candidate command](local-ai-phase-7-5.md) is separate. A trial creates a new transcript and summary. Review individual answers before promoting either file.

While CRM has no reviewed baseline the live check requires all CRM rubrics to pass. A reviewed baseline consists of `scripts/crm75/baseline.jsonl` and its matching `baseline.summary.json`. The comparison requires matching IDs, checked status, result kind, grades and answer text, with normalization of exact current and prior calendar windows only. Replacing a loss with a gain in a different conversation still fails. Keep the older module checks and run the full integration suite before adding a domain.

## Accounting since Phase 7.6

The same registry now runs [Accounting](local-ai-phase-7-6.md) as a fourth isolated module. New entries automatically receive a live invocation. Inventory keeps both specialized comparisons. A failed live panel no longer prevents later live panels from running. The overall command still fails when any panel fails.

For unpromoted CRM, the live test first checks the exact 118 non-workbook turn signatures against the pinned trial 5 transcript. It then applies the existing all-pass requirement, which remains unmet even if the eleven prior failures are unchanged. An unchanged trial does not confer release approval. Accounting uses an analogous all-pass gate with separate candidate comparison. Never overwrite archived transcripts to clear a failure.

## HR and earlier-module protection since Phase 7.7

The default runner now checks HR alongside Logistics, Inventory, CRM and Accounting. A route registration test compares the local API routes and registered suites. An isolated API suite failure is reported after attempting the remaining API suites. The browser tests cover HR opt-in, reset, switching and stale replies.

The new [host comparisons](../tests_integration/test_local_ai_contracts.py) run 537 turns without a GPU on every normal CI run. They exercise 95 Inventory turns plus 14 on its alternate catalog, 118 CRM turns, 198 Accounting turns and 112 HR turns. The HR check also pins the runtime files against Trial 4 and checks all three outcome changes (gain, loss or changed answer at the same grade). Each uses the historical constrained choices as test doubles through the current API, with fresh databases and new context tokens. Tests check decision consumption, stock head selection, ordered system prompts, grammar, options, verification, result kind, answer text and business snapshots. Prompt digests cover the current host. The old transcripts did not include original request bytes, so this cannot establish model parity or detect every change in input construction. Keep the independent frozen Logistics replay and live runs.

The [Accounting comparison](../scripts/accounting76/regression.py) checks the full non-workbook Trial 7 panel, replacing the prior Trial 2 loss printout. It normalizes current aging dates and ages only when the party row and cutoff match independent expectations. Fixed dates and amounts remain exact. HR, CRM and Accounting retain separate all-pass release requirements. An unchanged failing transcript still fails those requirements. Do not update reference hashes just to clear a failure.

For a new module, add its CLI flag, registry entry, browser checks, deterministic tests and frozen live comparison before extending the chat surface. Include whole conversations, changed answers at unchanged grades, rejected lookups, paired fixtures and missing-turn tests. Run the default command in CI and the live checks on the local worker. Keep any changed answer visible for review.

## Customer activity since Phase 7.8

The [combined checks](local-ai-phase-7-8.md) join the default registry, with 25 more archived turns beyond the earlier 537. The new route also has independent tests for current permissions, session changes, concurrent payments, mapping ambiguity, rejected edits, missing evidence and counting units. Run `.venv/bin/python -B scripts/test_local_ai.py --combined --live` for the exact live comparison. Use `--combined-output NEWFILE` for a separate development run. The two full-app walkthroughs require Playwright and the Olist archive and are separate from CI.
