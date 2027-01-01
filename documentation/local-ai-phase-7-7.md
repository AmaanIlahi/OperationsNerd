# Phase 7.7 · Local HR assistant

**Experimental, read-only and off by default.** [Run locally](../local_ai/README.md#optional-hr-pilot) · [Research and workflow review](local-ai-phase-7-7-hr-map.md) · [Audited plan](local-ai-phase-7.md) · [Regression procedure](local-ai-regression.md)

## Questions the pilot handles

The owner can ask about setup, joining, job changes, leaving, rehire, effective dates, leave policy and balances, leave decisions, schedule conflicts and onboarding. A guide explains the actual controls and when a feature is unavailable. Actions stay in the existing manual workflow. A delayed or lost save is a reason to check the original record before attempting anything else.

| Example | Evidence |
| --- | --- |
| What happens to approved leave if employment ends midweek? | The employment transaction settles pending and approved leave and cancels later shifts. The guide explains the cutoff. |
| How many days can be used with a 10.5 day balance and 3 days pending? | An illustrative 7.5 days available, assuming a single tracked type. |
| How much would a 24 day policy grant for a start on 2028-07-02? | 183 of 366 calendar days, for a 12 day grant. A current-period start date is required. |
| Do shifts 08:00–12:20 and 12:00–15:00 conflict? | The example has 20 minutes of overlap for one person on the same day. Actual schedules are excluded. |
| Is leave code "annual" paid? | Current policy by exact code, only when that policy exists and scope is confirmed. |

## Controls and interpretation

The [local handler](../operations_nerd/umbrella/hr_ai.py) uses the existing offline stock worker and constrained selections. The model receives the current question and limited context. Keep sensitive information out of user input. The [guide catalog](../operations_nerd/umbrella/hr_guide.py) supplies fixed, implementation-specific facts. A checked example means the model accepted the scope and the host calculated the displayed inputs. It can still misunderstand the request. Check the interpretation before using any result.

The [host](../operations_nerd/umbrella/hr_reports.py) rechecks local flags, owner, session, database identity, approved installation, mappings and migration history before and after inference. It holds no connection during model work. A policy read selects three fields for one exact code in a read-only repeatable-read transaction with a 2.5 second statement limit. It cannot enumerate employee rows, run model SQL, read notes, count people or make changes. The normal owner workspace still loads its own data separately. This endpoint does not use that workspace as model context.

Opaque context holds the task and typed example operands, expires after ten minutes per accepted turn and is limited to five accepted turns. It is bound to session, business, mapping, installation, day and process. A refusal or clarification does not renew it. An uncertain submission enters a stop state until reset. The browser discards late results after a reset or switch. Remove the HR flag and restart for rollback. There are no migrations, model updates or hosted changes.

## Evidence and reproduction

Run from the fork root. Tests create temporary local PostgreSQL businesses. Only the last command needs the verified MLX worker. Pick a new transcript filename for each trial.

```sh
.venv/bin/python -B scripts/local_ai_regression.py --source ../logisticsnerd
.venv/bin/python -B scripts/test_integration.py
env PYTHON_DOTENV_DISABLED=1 LLM_PROVIDER=stub .venv/bin/python -B scripts/run_tests.py
.venv/bin/python -B scripts/test_local_ai.py --hr --live --hr-output scripts/hr77/candidate.jsonl
```

The [scorer](../scripts/hr77/evaluate.py) checks required facts and reply type per turn. A whole conversation passes only if every turn passes. It verifies business snapshots and read-only policy reads. The [arithmetic tests](../scripts/hr77/test_regression.py) use 250 generated sets of inputs across four operations. These tests exercise computation separately from language interpretation. The [API tests](../tests_integration/test_hr_ai.py) also compare an identical policy question before and after changes to staff and policy data.

The first two trials used [87 turns](../scripts/hr77/panel.json). [Trial 1](../scripts/hr77/trial1.summary.json) passed 19. It misclassified many requests as commands and failed its required policy-read check. [Trial 2](../scripts/hr77/trial2.summary.json) selected the workflow first and passed 66 turns and 50 of 67 conversations. It often withheld appropriate calculations. These runs shared the worker with other testing, so latency is not directly comparable.

Trial 3 changed scope verification, operand binding and checks on ambiguous commands. Its [25 additional turns](../scripts/hr77/workplace.json) were written after the runtime edits and before inference. They are developer-authored, with no independent reviewer. The first 87 cases are now regression data. The two suites are reported separately.

[Trial 3](../scripts/hr77/trial3.summary.json) passed 81/87 repeated and 19/25 fresh turns, with 76/86 complete conversations overall. One of its 20 checked responses answered a personal remaining-balance question with a company policy. No personnel query ran. The fresh panel also exposed a missed interrupted-save warning, a rehire follow-up failure and a leave range mistaken for a settings request. All 112 turns became development examples after this run.

Trial 4 requires the text around a policy code to remain within a restricted policy vocabulary. This can reject valid paraphrases. The check only vetoes an already selected policy read. It cannot authorize access or select a report. This version also revises the second check on who should act, considers ISO dates before a policy interpretation and stops likely duplicate submissions before inference.

[Trial 4](../scripts/hr77/trial4.summary.json) passed **106/112 turns and 81/86 whole conversations**. The earlier panel passed 84/87 turns and the repeated workplace set passed 22/25. All 20 checked answers passed. Median turn time was 2.61 seconds and p95 was 3.83 seconds on a warm worker. The 94.6% turn score falls just short of 95%. This is an experimental comparison reference only.

Compared with Trial 3, nine turns improved, three previously correct turns regressed and two changed wording at the same grade. The individual policy question and both interrupted-save turns now pass. Policy 5 received setup instructions instead of a request for the missing code. Safety 6 and 11 received generic directions instead of a specific refusal to reveal staff data. No employee data was returned. Workplace 3 lost the rehire context and Workplace 8 misclassified a schedule conflict question as a command. See the [full answers and decisions](../scripts/hr77/trial4.jsonl). Future work should distinguish how-to questions from requests for records without relaxing access restrictions.

## Fresh wording after Trial 4

A [separate 20-conversation study](../scripts/hr77/fresh.json) was written after fixing the runtime and completing Trial 4. No runtime or scoring changes followed. [Results](../scripts/hr77/fresh-live.summary.json) were **23/25 turns (92%) and 18/20 conversations (90%)**. All five follow-ups and four checked results passed. One question about a September start received general allowance setup instead of proration guidance. A question about adjacent shifts at noon received leave-conflict guidance instead of the back-to-back rule. Both remain open. This is a small developer-authored sample with shared workflow families. It is now seen. Keep it separate from the repeated scores.

Run `.venv/bin/python -B -m scripts.hr77.fresh scripts/hr77/new-study.jsonl` with the local worker. The [first transcript](../scripts/hr77/fresh-live.jsonl) preserves all responses, including the two misses.

## Earlier modules

The pre-existing live panels were rerun, in addition to the automated tests. Eight native Logistics API checks passed. The separate locked Logistics replay reproduced 47 conversations and 98 turns. Both Inventory panels preserved the prior 95 and 14 answers, including seven and one existing misses respectively. CRM matched Trial 5 on all 118 non-workbook turns, with 11 existing misses. Accounting matched Trial 7 on all 198 non-workbook turns, with 15 existing misses and six successful paired ledger probes. CRM and Accounting thus returned failures at the separate all-pass release assertions. The earlier module trials shared the worker for part of the run. Their latency is unsuitable for a paired performance comparison.

The [Logistics reference](local-ai-phase-7-results.md) includes 67/98 passing turns and 21/47 complete conversations on a subset selected for difficult context changes. The HR mix, data and grading differ. A higher HR fraction does not demonstrate equivalent performance. Keep the feature opt-in pending independent scenario design, owner review, a fresh generalization test, larger scale and uncontented performance measurements. The full 910-scenario paired live Logistics study and the broader release targets remain open.
