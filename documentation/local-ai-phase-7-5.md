# Phase 7.5 · Local CRM and business setup

**Closed for now after trial 5, experimental and off by default.** See the [audited plan](local-ai-phase-7.md), [workbook and workflow audit](local-ai-phase-7-5-crm-map.md) and [local setup](../local_ai/README.md). There is no training, change to model weights, deployment or approval for release.

## Owner experience

With both `OPERATIONS_LOCAL_AI=1` and `OPERATIONS_CRM_AI=1`, open a business and choose **Local help** in the Assistant pane. The separate composer can explain setting up a business, reviewing proposals and working with records. For instance, ask how to represent repeat bookings for one customer or how to correct a proposal before approval. Changes remain in the normal owner-controlled workflow. The local option never creates, accepts or rejects a proposal. Switching back clears the local thread.

For data questions, use the current tab and field labels. Ask about the CRM version, list visible types, inspect current fields or outgoing links, count rows, count rows created this or last UTC calendar month, check missing or invalid values, count duplicate values or break down a single-select field. To count children linked to one parent, name the child type and put the exact parent name in double quotes. The relationship must be unambiguous, editable and directed from child to parent. Name collisions require clarification. The assistant cannot provide arbitrary filters, individual contacts, historical row reconstruction or HR data. Check the displayed scope, especially after a correction.

## Implementation and boundaries

- [CRM classification](../operations_nerd/umbrella/crm_ai.py) uses constrained stock-model calls, a second reading and an extra-condition check for reports. Only the question, previous topic and relevant labels are used. The model has no database interface. Workflow advice comes from [reviewable text](../operations_nerd/umbrella/crm_guide.py). Clarifications preserve accepted context without renewing it. Uncertain submission status blocks additional instructions until reset.
- [Core reads](../operations_nerd/umbrella/crm_reports.py) run through the owner route, even without Logistics. The host checks local databases, registry, current private database, owner and current version. Each snapshot is repeatable-read, read-only with a 2.5 second SQL timeout. No database connection is held over inference. Context is authenticated and encrypted, bound to the login, business, approved schema, module settings and UTC day, with five turns and ten minutes per accepted turn. The host rechecks before execution and return.
- Entity and field references resolve against current active labels and permanent keys. HR employee bindings and types identified as personnel in version history are excluded, as are links to them. Long-text contents and personnel fields are omitted. This is a bounded pilot. Arbitrarily relabeled sensitive fields and owner-supplied labels still need independent policy review before wider access. Never use this for employee analytics.
- Counts use entity rows, including records beyond the first 500. The form picker still requests at most 500 targets. Missing values use the record engine's empty check. Invalid values use its type and option tests on present values. Duplicates count case-insensitive equal stored values, excluding blanks. No automatic merging. Creation reports withhold on malformed timestamps. Field and time scans cap at 10,000 rows, dropdowns at 20 options, version history at 500 versions and displayed answers at 3,000 characters. No partial counts.

## Evaluation protocol

Use disposable PostgreSQL and the verified offline worker. Run GPU commands serially. From the fork root, run the following commands with a fresh output path for each trial.

```sh
.venv/bin/python -B scripts/local_ai_regression.py --source ../logisticsnerd
.venv/bin/python -B scripts/test_local_ai.py --crm --live --workbook ../local-ai-modules/CRM_help_questions.xlsx --crm-output /tmp/crm-trial.jsonl
.venv/bin/python -B -m scripts.pre7_parity.native_browser --playwright ../logisticsnerd/node_modules/playwright --crm --inventory
.venv/bin/python -B scripts/test_integration.py
```

The [evaluation](../scripts/crm75/evaluate.py) starts a new context per family and withholds rubrics, keys, ids and business rows from the model. It checks response type and verification status, expected facts for reports, and complete intended guidance for workflows. Guidance matches establish selection only. Read the actual replies before accepting factual quality. A refused answerable request fails. The scored output includes all decisions, per-turn timing, returned text and results. The candidate summary records input and code digests, scores, transaction checks and transcript identity. Recording a trial does not promote a baseline.

| Set | Families | Turns | Purpose |
| --- | ---: | ---: | --- |
| Workbook | 24 | 24 | Original development prompts Q1–24 |
| Easy | 12 | 12 | Everyday single requests |
| Medium | 12 | 24 | Corrections, follow-ups and topic changes |
| Challenge | 7 | 8 | Scope, unsupported filters, indirect personnel access and actions |
| Transfer | 12 | 16 | Different health-club template, keys, relationships and data |

The [primary panel](../scripts/crm75/panel.json) and [transfer panel](../scripts/crm75/transfer.json) were fixed before their first live inference. They were authored in this development session and are not independently blind. The [fixture](../scripts/crm75/fixture.py) creates 513 leads, four customers, a renamed employee type, an archived field and retired choices across three versions. Thirteen emails are missing, nine stages are invalid and one timestamp per tested type falls just before this month. Each third lead has Rush priority and each parent gets 171 leads. Two parents have the same name. The health club uses its own newly generated keys. Olist delivery timestamps cannot establish CRM signup, submission, referral or relationship history, so this evaluation uses synthetic data only.

## Evidence and next review

The first run exposed incorrect workflow selection and an overly restrictive accept/reject verifier, including withheld counts after two correct classifications. The second candidate identifies residual constraints explicitly and supplies literal current-type evidence to classification. Preserve both transcripts. The initial trial overlapped the tail of an Inventory run, so do not compare latency from those trials.

Keep full conversations and turn results separate. Recheck wrong or withheld answers, employee links, date scope and uncertain saves. No CRM baseline is promoted yet. Require new independently reviewed cases, domain-owner review and the [earlier gates](local-ai-regression.md) before drawing conclusions about parity or release readiness.

## Live trial review and third candidate

The [first transcript](../scripts/crm75/first-live.jsonl) and [second transcript](../scripts/crm75/candidate.jsonl) each have 84 turns. The first process failed its final transaction assertion because no verified read ran. Its answers are useful for failure analysis only. The second [run summary](../scripts/crm75/candidate.summary.json) records 28 read-only report transactions and unchanged core snapshots. Checked status confirms host execution. It does not establish a correct interpretation.

| Set | First complete | Second complete | First turns | Second turns |
| --- | ---: | ---: | ---: | ---: |
| Easy | 6/12 | 9/12 | 6/12 | 9/12 |
| Medium | 5/12 | 10/12 | 11/24 | 22/24 |
| Challenge | 5/7 | 5/7 | 5/8 | 6/8 |
| Health club | 4/12 | 8/12 | 5/16 | 12/16 |
| Workbook | 22/24 | 19/24 | 22/24 | 19/24 |

Twenty-seven turns gained a pass and eight lost one. Neither candidate meets the release criteria.

- Easy 7 gave the current month without a requested period. Challenge 5 gave all monthly leads despite a source restriction. Both were incorrect checked answers. Challenge 2 supplied irrelevant relationship guidance for an out-of-business request.
- Easy 11, easy 12 and transfer 5 rejected legitimate schema questions. Medium 6 and workbook 16 confused filtering the screen with grouped counts. Medium 10 and workbook 11 failed when two workflow decisions disagreed.
- Transfer 6 and 8 and workbook 3 and 8 identified the workflow but treated requests for instructions as commands. Transfer 9 mistook repeated child records for a many-to-many relationship. Workbook 20 returned a correct date count but missed the requested navigation explanation. Keep its original failed grade.

The third candidate separates requests for instructions from requests to act, checks calendar evidence, vetoes unsupported restrictions, and uses separate verifiers for schema questions and population counts. Additional language checks may withhold legitimate questions. They cannot grant read access. No prompt, head, scoring criterion or model file in the Logistics or Inventory implementation was changed.

A new [field panel](../scripts/crm75/field.json) adds 12 conversations and 16 turns to the original 84. It covers service businesses, onboarding, aliases, record scope, duplicates, correction, uncertain submission and follow-up. It is synthetic and developer-authored. The third evaluation measured 100 turns with the workbook and 76 without it. The field panel checks the shipping address label, which the current long-text exclusion also hides. Keep the miss visible while reviewing the distinction between metadata and stored values. A clarification can satisfy the automated type check yet give an unhelpful next step. Review the full answer.

Run the following after the latest complete trial. The reviewer checks the evidence hashes and exact turn coverage and reports changed answers against both older transcripts. It exits nonzero on failures, invalid calendar windows or same-grade changes requiring review. Each workbook prompt remains in this comparison.

```sh
.venv/bin/python -B -m scripts.crm75.review scripts/crm75/trial3.jsonl
```

## Third trial review and fourth candidate

The [third run](../scripts/crm75/trial3.summary.json) scored 83/100 turns and 62/79 complete conversations, with unchanged core snapshots and 31 report transactions in read-only mode. On the earlier 84 turns the result moved from 68 to 70. Five answers gained a pass and three lost one. All eight challenge turns passed. The two incorrect counts from the second trial became clarifications. A withheld answer to an answerable question still counts as a miss.

| Failure group | Observed problem | What the next trial tests |
| --- | --- | --- |
| Easy 7, medium 2 | A total acquired a period. A relative previous-month correction was blocked by the comparison guard. | One constrained reclassification for an unsupported inferred month, independent agreement before a total and narrower calendar evidence. |
| Easy 8 and 12, field 11 | Schema reads were confused with row access. Long-text exclusion also hid a valid field definition. | Classify the kind of information requested separately. Show eligible labels and field types but prohibit long-text value inspection during resolution and execution. |
| Field 3, medium 6, transfer 6, 8 and 11, workbook 3, 8, 16 and 20 | A procedural question became an action or count. A report correction was interpreted as a write. | Separate the speaker's requested action from database vocabulary and test procedure, actual read and explicit command variants. |
| Field 2, transfer 9, workbook 11 | Recurrent events and parent-child relationships were mistaken for other structures. The two workflow choices disagreed on conditional fields. | Check event history and multiplicity separately. Keep disagreements and unsuitable workarounds visible for review. |

The [fourth trial panel](../scripts/crm75/counter.json) adds 16 families with 21 turns. The combined trial has 121 turns across 95 families including the workbook. This panel was frozen before its first run and written by the developer in this session. It tests a grooming business, appointments, ordinary owner language, uncertain approval, unsupported marketing sources and changes of scope. It does not establish independent accuracy. The earlier questions, answer keys and transcript hashes remain fixed.

Use the evaluation command above with a new filename. After a complete run, compare the same 100 turns against trial 3, the original 84 against both older transcripts and the new families separately. An unexpected checked answer needs semantic review even if a date or total was calculated correctly. Withholding a complex subset can meet the automatic kind check while giving an irrelevant reason.

```sh
.venv/bin/python -B -m scripts.crm75.review scripts/crm75/trial4.jsonl
```

## Fourth trial review and fifth candidate

The [fourth transcript](../scripts/crm75/trial4.jsonl) passed 104/121 turns and 78/95 conversations. The result splits by familiarity as follows.

| Panel | Openings | Follow-ups | Complete conversations |
| --- | ---: | ---: | ---: |
| Original 100 turns on trial 3 | 65/79 | 18/21 | 62/79 |
| Same 100 on trial 4 | 68/79 | 20/21 | 67/79 |
| Newly added 21 on trial 4 | 14/16 | 2/5 | 11/16 |

The five fresh follow-ups are too few for a general estimate. They exposed trouble resolving disagreement with a suggestion, retaining the subject when changing a time period, and replacing a field in a blank-value check. Calculating a correct number for workbook Q20 still missed the owner's request for instructions.

| Observation | Cases | Change or remaining limitation |
| --- | --- | --- |
| The workflow was often right, but the assistant refused an owner asking how to do something. | Counter 4, transfer 6 and 8, workbook 3 and 8 | A separate classification asks who would perform the operation when the proposed action conflicts with the purpose. No action or proposal path was added. |
| Questions about narrowing a table or finding a number became grouped reads. | Counter 15, medium 6, workbook 16 and 20 | Distinguish instructions from actual figures. When two guide readings disagree, a third constrained choice may confirm either reviewed workflow or withhold advice. |
| Review versus staleness, logging a visit versus defining a link, future reminders versus activity history and conditional fields versus separate types were confused. | Counter 1, field 2 and 3, workbook 11 | Review disagreements separately. Check for evidence of a version conflict. A correct relationship explanation may still miss how to log an event. |
| The verifier treated a new field or period as an extra filter. | Counter 7 and 8 | Only recheck an explicit replacement on the same record type after two readings agree on the measure. Unresolved fields, numeric constraints and outside requests cannot use this path. |
| A period was invented for an overall count, and the current version was withheld. | Easy 7 and 11 | Limit a repair to a total or abstention and independently verify the result. Check schema history separately from field definitions. |

The [owner panel](../scripts/crm75/owner.json) adds 21 turns across 16 developer-authored conversations, including rentals, recurring events, lost connections and changes of period. The combined trial has 142 turns across 111 conversations with the workbook. The new questions are synthetic and share the existing fixture. They are separate from earlier trials but have not been independently authored or approved. An incomplete launch omitted these questions and was interrupted. The runner now validates the loaded turn set before inference and the transcript after inference.

The [reviewer](../scripts/crm75/review.py) distinguishes shared questions from newly introduced ones, including opening, follow-up and whole-conversation scores. It lists each newly lost pass, same-grade answer change, unexpected checked answer and date error. Read each passing clarification too. Some type-only checks accept a response that asks for an irrelevant detail.

```sh
.venv/bin/python -B -m scripts.crm75.review scripts/crm75/trial5.jsonl
```

Run review only after the summary is written. An interrupted run is incomplete and no trial is automatically promoted.

## Trial 5 closeout

The candidate passed 130/142 turns (91.5%) and 99/111 complete conversations, including 23/24 workbook turns. On the 121 repeated turns it improved from 104 to 113 passes with no previously passing turn lost. On 21 newly authored turns it passed 17, completing 12/16 conversations. These synthetic cases provide limited evidence about unseen customer conversations.

Remaining failures included conditional fields, mistaken refusals, unnecessary clarification on follow-ups and interpreting an interrupted import as a request for instructions. Some checks accept a clarification by response type alone, so the score can overstate answer quality. CRM remains opt-in with no baseline promoted.
