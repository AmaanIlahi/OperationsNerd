# Phase 7.8 · Customer activity and the multi-module app check

[Audited plan](local-ai-phase-7.md) · [Regression checks](local-ai-regression.md) · [Local setup](../local_ai/README.md)

The owner can use all five local topics in one authenticated app session. Each panel owns its own short-lived context. Switching topics clears it. A cross-module request therefore has an explicit home in **Logistics → Local AI → Customer activity**. There is no shared transcript, global intent router, automatic access to other panels or connection to hosted chat.

## Follow-up results

After the coverage and aging changes, the [main run](../scripts/combined78/revised-main.json) passed 26/26 and the [changed business](../scripts/combined78/revised-transfer.json) passed 22/22. All 37 conversations completed. Logistics improved from 4/8 to 8/8 and Accounting from 6/7 to 7/7. The [connected business day](#connected-business-day-and-follow-up-investigation) passed separately. These development samples do not establish broad accuracy.

A [separate variation check](../scripts/combined78/transfer.json) passed 12/12 including date corrections for customers and suppliers, unsupported units, lateness, a due-date change and a nonexistent date. Reproduce it with `.venv/bin/python -B -m scripts.combined78.transfer` while the worker runs. The default regression command also covers missing-data disagreements, invalid scope, unverified proposals and ledger isolation without inference.

## One question across three sources

Use a customer breakdown of delivered shipment counts alongside open invoice balances. The date applies to the delivery window and to the closing balance at its end. Yesterday is the last complete UTC day, last week is the last seven complete UTC days, last month is the previous calendar month. A single ISO date must be in the last 182 completed days. The answer includes customers with either activity. For example, a debtor with no shipments in the period can still have open invoices. An invoice is never assigned to a shipment. The shared key only establishes that the same customer appears in the two populations.

- **CRM** supplies the current approved order-to-customer link and the customer name. Both installations must point to the same entity and name field. The CRM exclusion rules cover historical personnel types, HR bindings and restricted fields and links. Names alone never establish identity.
- **Logistics** resolves the order reference to the linked CRM record using the active business-specific binding. Count distinct dispatched shipment IDs with a delivered event in the window. Split lines, lots and in-transit events cannot multiply a shipment.
- **Accounting** uses posted USD invoices issued by the cutoff, excluding voids effective by then. Subtract payments dated through that day per document. Reconcile all open invoices to the receivables control account before matching the party entity and record ID. An unpaid amount does not establish overdue status. The result makes no statement about the payment status of delivered goods.
- **Inventory and HR** retain their own scopes. The app check switches to them explicitly. No customer-to-employee relationship is assumed. The report does not use staff data, customer addresses or invoice descriptions.

There is no new migration or result cache. One repeatable-read, read-only transaction checks all three domains at execution. A separate preflight binds the session, owner, business, day, approved mappings, schema and catalogs before local inference. Each report repeats those checks after inference. A new payment can change a later report. A change during the read cannot produce mismatched totals. The owner can ask a date-only follow-up for up to five accepted turns with ten-minute expiry. A rejected edit cannot replace the prior state.

The stock model classifies the request and checks its measures, relationship and population. The host parses calendar evidence, validates corrections and performs fixed queries with a 2.5 second statement timeout. Customer rows, balances, credentials and opaque context never go to the worker. Ambiguous mappings, stale names, unsupported scope, conflicting dates, too many customers or an unreconciled balance withhold the report. Model agreement is fallible.

## Reproduce

Run at the fork root. Use the [pinned MLX worker](../local_ai/README.md) for live runs. The runners create temporary PostgreSQL clusters and use synthetic owner accounts. The app walkthrough also requires Chromium and a local Playwright installation. Give an unused output filename.

```sh
.venv/bin/python -B scripts/local_ai_regression.py --source ../logisticsnerd
.venv/bin/python -B scripts/test_integration.py
.venv/bin/python -B -m scripts.combined78.scale
.venv/bin/python -B -m scripts.combined78.browser \
  --playwright /path/to/node_modules/playwright --olist /path/to/olist.zip \
  --output .local/app-trial.json
.venv/bin/python -B scripts/test_local_ai.py --combined --live --combined-output .local/combined-trial.json
.venv/bin/python -B scripts/local_ai_regression.py --live
```

The [driver](../scripts/combined78/browser.mjs) logs in through the real app, submits every question with Enter, checks the visible reply against the response, verifies token continuity and resets, inspects local and session storage, and logs out. It blocks external requests. It permits login, logout, the usual Logistics entry sync and the expected local questions only. The Python harness compares core, Accounting, HR and Logistics command history across the walkthrough. A failed rubric leaves a transcript and a nonzero exit. A transport, privacy or snapshot assertion fails the run.

The [fixture](../scripts/combined78/fixture.py) checks the original [Olist Brazilian E-Commerce archive](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and the CSV digests from the [São Paulo study](local-ai-phase-7-4-olist.md). The top three seller/product pairs by delivered order-item rows for sellers in São Paulo city have 520, 166 and 156 rows. Those counts size hypothetical opening quantities for three unrelated SKUs. These are synthetic stock assumptions. The archive supplies no company inventory, accounting books, HR records or payment-to-shipment relationship. No archive rows or IDs are included. Olist data attribution and [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) apply to the underlying data.

## First app evaluation before the follow-up fixes

Two Chromium sessions used the local Pre7 worker on 2027-01-01 UTC. Each ran continuously from login to logout on a newly seeded business. Within each session each reset or panel switch starts a new conversation. The checks include correct refusals and workflow guidance. They require the expected result in the mounted chat and no outgoing third-party browser requests. Both sessions passed the storage, navigation, request and database checks.

| Local chat | [Main walkthrough](../scripts/combined78/app.json) | [Changed data and wording](../scripts/combined78/app-transfer.json) |
| --- | ---: | ---: |
| CRM | 3/3 | 3/3 |
| Logistics | 2/4 | 2/4 |
| Inventory | 4/4 | 3/3 |
| Customer activity | 6/6 | 6/6 |
| Accounting | 4/4 | 2/3 |
| HR | 5/5 | 3/3 |
| Passing turns | 24/26 | 19/22 |
| Complete conversations | 18/19 | 16/18 |

Together, **43/48 turns (89.6%) and 34/37 conversations (91.9%)** passed. All 30 checked numerical replies matched these fixtures. Neither walkthrough passed the all-turn gate. Both missed a request for yesterday's delivered shipments and the subsequent edit to last week. Accounting also withheld a valid cutoff correction after returning the correct opening balance. The frozen Logistics smoke questions still pass. The app results show why those checks alone cannot establish generalization.

Repeat the browser command with `--fresh` and a different output path for the second session. It reverses the SKU volumes, adds a fifth item and applies another USD 13.21 payment. Open receivables change from USD 106.61 to USD 93.40. The [first attempt](../scripts/combined78/app-transfer-first.json) scored 18/22 with a wrong verified shipment count in response to a crate question. The final version requires document-level evidence and checks the object of explicit counting phrases. The repeat correctly declined the question. Both walkthroughs are now development tests. There is no independent 95% certification.

## Combined panel and scale

The [early panel](../scripts/combined78/trial4.json) passed 19/25 and incorrectly substituted shipment counts for pieces and dispatches. The [next panel](../scripts/combined78/trial5.json) passed 22/25 and withheld the entire completed-shipment conversation. After clarifying the distinction between dispatch and completion, the [candidate](../scripts/combined78/candidate.json) passed 25/25 across 19 conversations with 46 stock-model decisions. All 22 earlier passes were retained. The runner checks dated output, both customer rows, altered and missing turns, ordered decisions and prompts. This is a tuned panel and contains 15 expected refusals. Its score is separate from the browser results.

[Scale measurements](../scripts/combined78/scale.json) used fixed classifier decisions, real owner commands and 10 API timings per stage. Additional shipments and invoices each number 135, the São Paulo seller order p95 used as a stress size. There is no assumption of one invoice per shipment. With 500 customers the p50/p95 was 111.2/120.8 ms. At 20 active customers it was 133.3/169.6 ms. At 21 active customers or 501 catalog entries the app withheld all figures. The p95 is the maximum of ten observations. These results do not measure inference or production concurrency. Existing indexes and the bounded scans met the test budget, so no index migration was added.

## Earlier modules

Live comparison found no lost passes or changed answers on the 95+14 Inventory turns, 118 CRM turns, 198 Accounting turns or 112 HR turns. The 8 Logistics smoke requests and 6 paired Accounting probes passed. The all-pass gates remain red for CRM (107/118), Accounting (183/198) and HR (106/112). Those failures match the previous trials. The 47-conversation frozen Logistics replay checks reproduction of the historical trajectory, including historical errors. It is separate from the live browser sample.

## Connected business day and follow-up investigation

Run the same browser command with `--connected` and a new output file. All actions use a fresh test business. The [business-day driver](../scripts/combined78/business-day.mjs) follows one operation through the existing app. The sales order, its two split shipments, stock consumption, invoices and employee are seeded before login. The owner checks the CRM order count, delivered shipments and the remaining inventory of the order SKU at South Depot. A customer report shows one completed delivery for Toy Customer, USD 96.64 outstanding and USD 9.97 for an unrelated customer.

In the same session the owner uses the Accounting form to record a simulated bank receipt for USD 13.21 on N-1. The assistant reads USD 93.40 in total receivables and rolls back the cutoff one day to USD 110.70. The owner schedules a shift at South Depot through the HR form, checks conflict guidance, then revisits the customer report. Toy Customer now owes USD 83.43 with the same delivery count. Atlas Glass stays at USD 9.97. The assistant declines to identify paid shipments. Both form submissions and all nine chat turns passed in [the recorded session](../scripts/combined78/business-day.json). The test verifies the saved payment and shift against the CRM customer and depot IDs. Only these two manual actions, login, logout, workspace syncs and the expected local questions are permitted by the browser check. There is no money transfer.

### Cause and changes

Both original delivery questions were classified as count reports. The frozen coverage model marked the data missing before a plan was built, leaving no report for the follow-up. The host now requests two independent stock-model checks for disputed coverage on a fresh, unranked count. A second opinion requires a document unit and a simple business-wide scope. Explicit names, other counting objects and unsupported conditions can veto it. The planner must still produce a matching, unfiltered count with evidence and pass the original verification and native unit checks. The frozen implementation and weights are unchanged. This change extends the integrated host, so the historical replay alone cannot verify its new behavior.

The Accounting cutoff change was recognized as a date edit with the correct receivables side. The final aging verifier interpreted the imperative as a write. The new check distinguishes a read-only date revision from a stored-record change when there is a previous aging report, no substantive residue, and model agreement on the edit and measure. Dates, extra filters and the final report scope are still validated. Real due-date changes remain outside chat.
