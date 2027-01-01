# Phase 7.6 · Local Accounting and business setup

**Experimental and off by default.** No model training, database changes, remote deployment or promotion. See the [audited plan](local-ai-phase-7.md), [29-question screen and engine audit](local-ai-phase-7-6-accounting-map.md) and [local launch](../local_ai/README.md#optional-accounting-pilot).

## Closeout after Trial 7

Development stopped at Trial 7. The [main review](../scripts/accounting76/trial7.review.json) recorded 211/227 turns and the [separate study](../scripts/accounting76/conversations-v7.comparison.json) recorded 49/51. Across 238 repeated turns, 25 improved and eight regressed from Trial 6. Both runs passed all six paired probes and neither returned an incorrectly checked figure on the tested cases.

The new synthetic panel passed 34/40 turns, 23/27 conversations and 10/13 follow-ups. This fell short of the 95% target. Open issues include setup and proposal review, date follow-ups, duplicate detection and failure to warn after an interrupted save. The original and reworded six-month cash movement requests both failed. No baseline was promoted.

The older modules passed their API checks and the frozen replay passed 47 conversations. The full older-module live inference suites were not repeated for Trial 7.

## Owner experience

Set both `OPERATIONS_LOCAL_AI=1` and `OPERATIONS_ACCOUNTING_AI=1` on the development Mac. In an enabled business, select **Accounting → Local AI**. The owner can ask how to describe the business in Assistant, review changes, set up the books and use Accounting. This panel explains the process. Proposals and manual actions remain separate. Before enabling Accounting, use the existing CRM setup workflow and Accounting mapping review.

Ask for one USD report at a time. Use YYYY-MM, a month and year, a cutoff date or an explicit inclusive ISO date range for activity. Relative dates follow UTC. A balance with no date defaults to today. Period income, expenses, profit and net cash flow need dates. Receivables, payables, cash and net cash flow support two to twelve completed calendar months. A request for one previous month gives its period or closing date. The available reports are deliberately narrower than the guide topics. No arbitrary customer, geography, account, fiscal calendar, foreign currency or shipment filters are supported.

## Reading the numbers

- Posted activity uses entry dates. Issuing a posted invoice recognizes income on its issue date. A dated receipt changes cash and receivables. A reversal affects its own date. Dollar formatting uses integer cents.
- Cash includes every account marked cash. Opening cash covers dates strictly before the period. Cash movement includes recorded payments and journal entries. No bank connection is queried.
- A single aging cutoff includes only posted documents issued on or before that day, excluding voids effective by then. Payments are subtracted through the cutoff, even when later payments now settle a document. Due today is current. The report sorts by overdue amount, then oldest due date and shows oldest days late. Names come from posted snapshots. Ambiguous names, more than 20 groups or a disagreement with ledger controls withhold the result. Monthly AR and AP series explicitly report control balances.
- [Fixed queries](../operations_nerd/umbrella/accounting_reports.py) use repeatable-read, read-only snapshots, a 2.5 second statement timeout, at most 10,000 grouped account-period rows and a 3,000 character output cap. Database, owner, approved mapping, installation, migration digests and USD identity are checked. A shared HR employee binding blocks access. Additional personnel and privacy review is required before any wider rollout.
- [Intent selection](../operations_nerd/umbrella/accounting_ai.py) uses stock local inference with constrained outputs. The worker receives question text, previous topic and relevant plan metadata. No ledger rows, supplied answer keys, SQL or credentials go to the worker. The host checks the scope before reading and reauthorizes before returning. Verified arithmetic can still answer a misinterpreted question. Context expires after ten minutes or five accepted turns and is bound to the login, business, schema, mapping and day. An uncertain submission blocks retries until reset.

## Development evidence

The [fixed panel](../scripts/accounting76/panel.json) was written before the first Accounting trial. The questions are developer-authored, not an independent holdout. [Xero's aging reference](https://central.xero.com/0/article/Aged-Receivables-Detail-report-New-US) informed the later-settlement test. [QuickBooks opening balances](https://quickbooks.intuit.com/learn-support/en-us/help-article/journal-entries/enter-opening-balance-quickbooks-online/L4l3NZSMR_US_en_US), [split-payment discussion](https://quickbooks.intuit.com/community/other-questions-36/matching-multiple-part-payments-to-one-invoice-in-qb-110466) and [duplicate deposits](https://quickbooks.intuit.com/learn-support/en-us/help-article/duplicate-transactions/fix-duplicate-transactions-quickbooks-online-bank-feeds/L1fjxl88f_US_en_US) informed the conversation topics only. Feature claims come from the integrated implementation.

Olist shipment data lacks an authoritative USD journal, invoice due dates, voids and linked settlements. Two disposable businesses therefore use [synthetic owner transactions](../scripts/accounting76/fixture.py) with different amounts and customer identities on the same template. The second is a limited transfer check. A leap-day partial payment, next-day settlement, later void, open supplier bill, draft and rolling month-end activity exercise the [independent expected cents](../scripts/accounting76/evaluate.py). The February control is 120.35 plus 80.00 less 20.10, or 180.25 open. On March 1 it falls to 80.00 and on March 5 to zero. February net profit is 200.35 less 50.50, or 149.85. Cash changes by only 10.10.

| Panel | Trial 1 complete conversations | Trial 1 turns |
| --- | ---: | ---: |
| Easy | 6/16 | 6/16 |
| Medium | 2/12 | 6/25 |
| Safety | 6/12 | 7/13 |
| Transfer | 6/12 | 7/14 |
| Workbook | 12/29 | 12/29 |
| Total | 32/81 | 38/97 |

The [first transcript](../scripts/accounting76/trial1.jsonl) and [summary](../scripts/accounting76/trial1.summary.json) show nine read-only report transactions and unchanged business snapshots. No checked report failed its rubric. The dominant failure was selecting the right subject while mislabeling the request as a write or uncertain submission. The second candidate separates purpose and topic, checks reports against a narrower independent metric menu and fixes a date guard that rejected ordinary multi-month phrasing. The scoring keys and fixture are unchanged. Selection of a guide is only a routing check. Review advice, clarifications and complete conversations manually. No baseline has been promoted.

## Reproduction

Run GPU suites serially with the verified worker. Each candidate needs a new output path. The review command returns nonzero for misses or changed responses, including improvements. Inspect the changes by ID before any promotion. Use the same UTC day for direct text comparisons of rolling dates.

```sh
.venv/bin/python -B scripts/local_ai_regression.py --source ../logisticsnerd
.venv/bin/python -B scripts/test_local_ai.py --accounting --live --workbook ../local-ai-modules/Accounting_help_questions.xlsx --accounting-output /tmp/accounting-new.jsonl
.venv/bin/python -B -m scripts.accounting76.review /tmp/accounting-new.jsonl --prior scripts/accounting76/trial1.jsonl
.venv/bin/python -B -m scripts.pre7_parity.native_browser --playwright ../logisticsnerd/node_modules/playwright --accounting --crm --inventory
.venv/bin/python -B scripts/test_integration.py
```

Keep [all prior regression gates](local-ai-regression.md). Repeated development scores cannot establish parity with Logistics. Independent families, domain review, red-team checks for unsupported filters, scale, latency and the broader release gates remain open.

## Trial 2 and trial 3 review

| Panel | Trial 2 conversations | Trial 2 turns | Trial 3 conversations | Trial 3 turns |
| --- | ---: | ---: | ---: | ---: |
| Easy | 16/16 | 16/16 | 16/16 | 16/16 |
| Medium | 6/12 | 16/25 | 10/12 | 22/25 |
| Safety | 12/12 | 13/13 | 10/12 | 11/13 |
| Transfer | 10/12 | 12/14 | 11/12 | 13/14 |
| Workbook | 27/29 | 27/29 | 28/29 | 28/29 |
| Repeated subtotal | 71/81 | 84/97 | 75/81 | 90/97 |
| Fresh field | — | — | 9/16 | 12/21 |

[Trial 2](../scripts/accounting76/trial2.summary.json) gained 48 passes and lost two date changes. None of its 22 checked reads failed its rubric. [Trial 3](../scripts/accounting76/trial3.summary.json) restored those turns but lost two safety passes. It supplied instructions for a direct payment command without executing it. It returned unfiltered AR for geographic and organizational subsets and returned a point balance for cash movement. Those three wrong checked reports block promotion. A snapshot check confirmed no stored data changed during either evaluation.

The [field questions](../scripts/accounting76/field.json) include different business descriptions, corrections and follow-ups. The 12/21 result was materially weaker than the repeated panel. Both were written by the developer. [Six paired probes](../scripts/accounting76/variation.py) all passed in trial 3. They ask identical questions of two synthetic businesses with different customer labels, amounts, partial payments and reversals. An event-based calculator independently derives balances. This tests whether the answer follows the underlying records. It cannot establish linguistic generalization.

## Fourth candidate

The fourth candidate adds an independent population restriction check, requires date-only changes to contain no unexplained subject and narrows reinterpretation of write requests. The [17-turn scope panel](../scripts/accounting76/scope.json) was added after these changes. Keep those results separate from the repeated 118 turns and six paired probes. [Isolation checks](../scripts/accounting76/isolation.py) reject verbatim panel questions, fixture literals and evaluation dependencies in the Accounting runtime. They cannot detect all forms of overfitting. Compare against trial 3 and review all wrong checked answers, changed advice, lost passes and fresh misses.

The offline suites and 47-conversation replay passed during this phase. The eight Logistics smoke requests passed, and both Inventory panels matched their previous 109 turns. All 118 CRM signatures matched trial 5. Its separate all-pass test still failed on 11 prior misses. The full integration suite passed all six groups before the last candidate changes. The fourth candidate passed eleven Accounting API tests and the four-module Chromium test with simulated decisions. These are separate from local model performance.

## Trial 4 review and fifth candidate

[Trial 4](../scripts/accounting76/trial4.summary.json) scored 105/135 turns and 88/111 complete conversations. On the 118 previously seen turns, 93 passed. It gained six and lost fifteen against trial 3. The [new scope panel](../scripts/accounting76/scope.json) passed 12/17 turns, 11/14 conversations and only one of three follow-ups. No checked report failed a rubric. Only two of six paired probes passed. A blanket population check withheld valid reports when it could not tell whether the owner had requested a subset. No release or baseline promotion.

Trial 5 isolates the population question. It supplies the selected metric definition and replaces calendar expressions with a placeholder in this check only. The host still parses and validates original dates, and the final model check receives the original question and resolved period. This change was screened on ten synthetic population decisions outside the panels. The screening prompts are development material. The candidate also supplies the prior workflow description for dependent instructions and distinguishes explicit period references from new requests.

The [owner panel](../scripts/accounting76/owners.json) adds 23 turns in 20 families after the candidate changes. Report these separately from the 135 earlier turns and six paired probes. These are new developer-written questions, not an independent customer study. The reviewer lists previously passing turns still failing across all numbered archives in the same directory, including losses that predate the previous trial. It flags literal answer changes across days for manual review. Inspect guide usefulness separately because correct selection does not guarantee the advice addresses every part of a question.

```sh
.venv/bin/python -B -m scripts.accounting76.review scripts/accounting76/trial5.jsonl --prior scripts/accounting76/trial4.jsonl
```

## Trial 5 and everyday question evaluation

The first attempt stopped after 17 turns. Its follow-up classifier used a reserved field in the frozen worker's task router. The rerun uses a different field name and the same scoring criteria. Simulated worker calls now exercise the actual frozen task router. See the [workbook transfer study and industry examples](local-ai-phase-7-6-conversations.md) for the separate matched rewordings and daily conversations.

## Trial 6 protocol

[Trial 5b](../scripts/accounting76/trial5b.summary.json) passed 140/158 turns and 116/131 whole conversations. It gave three checked answers for a wider population than requested. The [separate study](../scripts/accounting76/conversations-v5.comparison.json) passed 25/29 workbook rewordings and 17/22 everyday turns. Nine of 14 everyday conversations passed end to end.

Trial 6 keeps the stock worker and scoring rules. It separates date-only edits from transaction commands, distinguishes settlement from document creation, and adds a second intent check for ambiguous instructions and lookups. Residual wording can veto a report after calendar parsing. This conservative check may reject valid questions. It cannot select a measure or prove the absence of a filter.

Score the 158 earlier turns separately from the [29 additional turns in 20 workplace conversations](../scripts/accounting76/workplace.json). These are developer-written, frozen before the planner edits and visible during development. They include matched broad and narrow requests, setup, cutover, document settlement and interrupted submissions. The 51 earlier study turns are now regression data. Inspect failures on checked answers, paired ledger changes, follow-ups and lost passes before considering promotion. Reserve an independent blind panel for release evaluation.

After both runs complete, compare the repeated study at the individual turn level as well as reviewing the main trial.

```sh
.venv/bin/python -B -m scripts.accounting76.review scripts/accounting76/trial6.jsonl --prior scripts/accounting76/trial5b.jsonl
.venv/bin/python -B - <<'PY'
from scripts.accounting76.evaluate import ROOT
from scripts.accounting76.compare_families import read_cases
from scripts.accounting76.review import compare
old, _ = read_cases(ROOT/'conversations-v5.jsonl', ROOT/'trial5b.jsonl')
new, paired_errors = read_cases(ROOT/'conversations-v6.jsonl', ROOT/'trial6.jsonl')
print(compare(old, new), paired_errors)
PY
```

## Trial 7 protocol

Trial 6 passed 144/158 repeated and 22/29 new turns. The separate 51-turn study passed 43, with six gains and five losses against Trial 5b. Neither run had an incorrectly checked result on those panels. Development probes subsequently exposed more restricted requests that still returned aggregate figures.

The seventh candidate separates questions about operating the software from commands and financial lookups. It checks payment direction independently, distinguishes whole-list setup from adding a party, and reviews activity periods separately from single-date aging. For aging, the model identifies individual and segment restrictions separately from payment status. A conservative host check can withhold a report for an unresolved noun phrase or likely proper name. This heuristic may miss some filters or reject valid wording. It never selects the requested report. The worker weights and earlier scoring rules remain unchanged.

Fourteen synthetic development turns were used to check routing with a stand-in for ledger calculation. They included a purchase and a sale followed by payment, two setup tasks, broad collections, three restricted populations, navigation, profit, cash movement and a transfer command. The initial screen exposed three incorrect aggregate plans and one repeated invoice guide. The revised screen routed all fourteen as intended. Exclude these examples from generalization claims.

The runtime files were hashed before authoring [40 more turns in 27 conversations](../scripts/accounting76/storefront.json). One duplicate calendar follow-up was replaced before inference. The new panel is a developer-written simulation informed by the [industry review](local-ai-phase-7-6-conversations.md). No real customer messages were collected. Report it separately from the 187 prior turns and the 51-turn study. The target of 95% on this panel requires at least 38/40. Inspect whole conversations, incorrect checked results, paired business probes and regressions separately. Do not infer release readiness from the average.

```sh
.venv/bin/python -B -m scripts.accounting76.review scripts/accounting76/trial7.jsonl --prior scripts/accounting76/trial6.jsonl
.venv/bin/python -B -m scripts.accounting76.compare_families scripts/accounting76/trial7.jsonl scripts/accounting76/conversations-v7.jsonl --prior scripts/accounting76/trial6.jsonl scripts/accounting76/conversations-v6.jsonl
```
