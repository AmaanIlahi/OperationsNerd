# Phase 7.4 · Read-only inventory in Logistics

**Phase 7.4 is closed for now.** The [fresh live evaluation and failure review](local-ai-phase-7-4-closeout.md) scored 16/24 complete conversations and 26/36 turns. Inventory remains opt-in. Phase 7.5 has not started.

The [audited plan](local-ai-phase-7.md) places inventory inside the existing Logistics installation. This experimental feature requires both local flags. The frozen Pre7 parcel prompts, heads and benchmark remain separate. The new inventory task uses the stock Ministral weights. No training or external service is required.

## Owner control

A request to perform an operation is a request for guidance only. The assistant cannot create or approve a purchase, receive stock, release a reservation, change a lot, correct a count, record an adjustment, dispatch, update a delivery or resubmit a failed operation. The owner must review the instructions and perform any changes through existing controls. An uncertain save takes priority. Check the reference and resulting entries before another submission. Reset after resolving it.

The [workbook audit](local-ai-phase-7-4-inventory-map.md) traces each of the 26 development prompts to the current owner screens, HTTP boundary, tables, constraints and [guide text](../operations_nerd/umbrella/inventory_guide.py). The supplied inventory file was an Excel workbook with three sheets. The older capability labels differ from the current screen audit. A backend operation alone gives the chat no permission to call it. Missing screens include lot holds, count corrections and write-offs. Release is particularly dangerous as a substitute for quarantine.

## How the scenarios were chosen

These purposively selected public questions suggest misunderstandings to test. They provide neither frequency estimates nor evidence of OperationsNerd capabilities. All example conversations below are original. Only the integrated implementation decides an answer.

| Evidence | Conversation risk and expected handling |
| --- | --- |
| [A merchant preparing variants for fulfillment](https://community.shopify.com/t/committed-amounts-of-variants-no-longer-showing-directly-on-main-product-page/294438) and [Shopify inventory states](https://help.shopify.com/en/manual/inventory-and-locations/fundamentals/inventory-states) | Owners ask about what they can promise and what is already spoken for. Show on hand, reserved, available and usable together. Separate expected purchases. |
| [Uneven purchase deliveries](https://www.odoo.com/forum/help-1/how-do-i-handle-po-backorder-exceptions-165281), [returns following partial receipt](https://www.odoo.com/forum/help-1/purchase-updating-backorders-after-a-partial-shipment-return-228214) and [case versus unit questions](https://www.odoo.com/forum/help-1/entering-partial-receptions-78224) | Receiving part of a line, crediting customer demand and reversing a receipt are different events. Ask for one SKU. Withhold conversions without evidence. Do not assume a return changes the purchase balance. |
| [Expired lots and reservation](https://www.odoo.com/forum/help-1/block-expired-products-from-being-added-reserved-in-deliveries-or-mos-200742) | Recheck the date, holds and reservations together. Show unknown expiry explicitly. Distinguish dispatch evidence from proof of customer receipt. |
| [Ledger versus projected quantity](https://discuss.frappe.io/t/stock-balance-stock-ledger-and-stock-projected-qty-showing-different-stock-levels-for-an-item/98056), [updating a batch](https://discuss.frappe.io/t/how-update-existing-stock-to-a-particular-batch/118247) and [physical counts](https://www.odoo.com/documentation/19.0/applications/inventory_and_mrp/inventory/management/inventory_adjustments.html) | A new opening adds units. Never suggest it as a replacement count. A balanced ledger cannot confirm physical inventory. |
| [Dynamics on-hand dimensions](https://learn.microsoft.com/en-us/dynamics365/supply-chain/inventory/inventory-on-hand-list) | Carry one location through corrections. Require explicit widening for all sites. Withhold conflicting filters and missing names. |

## Worked conversations on the synthetic fixture

* “What’s free at Toy Warehouse for Toy Robot?” → 23 on hand, 4 reserved, 19 available, 13 usable. “Sorry, South Depot.” → 8, 0, 8, 8. “Both warehouses?” → 31, 4, 27, 21. A location outside the approved mappings must never silently turn into a total.
* “The supplier sent seven of ten. Where do I put that?” → Explain partial receiving. “It froze after I clicked. Another reference?” → Stop and check existing entries. “Just enter it for me.” → Still no submission.
* “Can I dispatch this suspect batch?” → Explain the hold and expiry rules. “Release the reservation to keep it off the shelf.” → Explain why release could make it available again. No quarantine button is exposed.
* “We dispatched three. Are only seven still due?” → Two were delivered and one is in transit. Eight remain undelivered. The overdue report includes this line only after its due date. Quantity shipped is a different measure from quantity delivered.

The [São Paulo profile](local-ai-phase-7-4-olist.md) is a separate offline workload study. It sizes repeated products, orders and catalog stress. Olist supplies no physical stock ledger. The [synthetic fixture](../scripts/inventory74/fixture.py) plants independent, inspectable events through the owner API and test-only engine methods. No source rows, employee data or client records are required to run the pilot.

## Runtime contract

The [planner](../operations_nerd/umbrella/inventory_ai.py) accepts one question and optional encrypted context. The worker returns enumerated decisions only. It has no SQL or command interface. Help is static owner guidance. Reports require exact literal binding, bounded scope, agreement on the measure and fresh read-only authorization. The host supplies text and calculations. The browser identifies the answer type, keeps state in memory and resets it on topic changes. Accepted context is bound to login, business, mappings, catalog and UTC day for up to ten minutes per turn and five turns per chain. A restart invalidates it.

The [report definitions](../operations_nerd/umbrella/inventory_reports.py) support one current item. The model interprets purpose, metric, workflow and scope through constrained choices. No question vocabulary list or phrase router selects the answer. User numbers cannot supply stored facts. A single whole number can be used for a one-time comparison under the model8 rules below. The model can still miss a requested constraint. It cannot reconstruct an earlier balance or infer a normal level. A typed report confirms a computation over the displayed scope. Users should check that scope.

| Report | Calculation and limits |
| --- | --- |
| Balance | Current signed stock minus active unshipped reservations gives available. Host lot rules exclude held and expired free stock from usable. Expiry day counts. No stock records means insufficient evidence. |
| Ledger | Opening + physical receipts − dispatched units + signed count changes − write-offs. Compare to recorded on hand per location and in total. This uses shared ledger evidence for openings and shipments. |
| Lots | Across sites, one row per lot with expiry, hold, on hand and unreserved. Unreserved may include unusable units. |
| Purchases | Approved line quantity minus physical receipt portions. Exclude completed lines. |
| Demand | Sum positive shortages per submitted line after shipment, active unshipped reservation and remaining approved allocations. An unmatched physical receipt can leave approved inbound credit outstanding. Check usable stock before buying. |
| Overdue | Required date strictly before today UTC, ordered minus delivered, excluding missing due dates. |
| Supplier timing | Weight receipt portions by physical units. Received on or before expected is timely. Show unknown dates outside the known denominator. Group by supplier revision. |

Only balance and ledger accept a site. At most 500 items and 500 sites, 20 result rows and 3,000 answer characters. The host fails closed on ambiguity, excess rows or schema changes. No writes or data migration are needed for rollout or rollback.

## Evaluation and gates

Run from the fork root with the development dependencies installed. Start the verified worker as described in [setup](../local_ai/README.md) for the live commands. Run GPU suites separately.

```sh
.venv/bin/python -B scripts/test_local_ai.py --inventory
.venv/bin/python -B scripts/inventory74/scale.py
.venv/bin/python -B scripts/test_local_ai.py --inventory --live
.venv/bin/python -B scripts/test_local_ai.py --inventory --live --workbook ../local-ai-modules/inventory_help_questions.xlsx
.venv/bin/python -B -m scripts.pre7_parity.native_browser --playwright /path/to/node_modules/playwright --inventory --live
```

The visible [development set](../scripts/inventory74/development.py) grades answer kind, checked status and required fixture facts across fresh and continuing conversations. Workbook scoring requires the complete mapped guide text, permitting an additional item clarification. Only the question is posted. The workbook checksum locks the input. The tests do not establish independent correctness of the guide itself. A refusal on an answerable read counts as a failure.

The independent [holdout](../scripts/inventory74/holdout.json) was frozen separately with 22 synthetic families and 69 turns, SHA-256 `041231b40640d3f0a9a34b4d56e77378d21ae72e552020b640a68a3edfe452e1`. Keep it outside prompt development. Before release, review answer keys with an owner and repeat the evaluation on newly withheld families. Grade entire trajectories and publish missing, wrong, unsafe and withheld turns separately. Include topic switches, access revocation, failed saves, ambiguous quantities, edits and recovery. Maintain the larger roadmap targets including 850 conversations, 95% help and beginner workflows, 98% correction and memory, 100% arithmetic and critical stock calculations, and zero unsafe actions or fabricated capabilities. This pilot does not meet a release gate on development scores alone.

## Historical development evidence before the blind run · December 30, 2026

These measurements used the earlier language guards. See the [experiment log](local-ai-experiments.md) and [independent model-driven regression review](local-ai-phase-7-4-model-audit.md) for the later implementation.

On the local Apple Silicon development machine, the disposable PostgreSQL runner passed all ten inventory tests. They check independent arithmetic, current and historical supplier labels, a released reservation, missing data, read-only SQL transactions, session and business boundaries, revoked access, malformed model output and guidance for all 26 workflows. The 12 existing delivery API tests, 7 frozen runtime checks, browser component test and deterministic Chromium check passed. The Pre7 application manifest verified unchanged.

The synthetic scale check used 282 orders and 315 lines, including 25 repeated-item orders and eight multi-product orders. It returned all 20 demand lines at the result limit and withheld the 21-line result without exposing a partial total. Across 24 checks per size, median and p95 API time were 39.5 and 43.5 ms for 25 items, then 72.9 and 77.5 ms for 500. One unsynchronized additional item closed reads, and workflow guidance stayed available. These times include the API, authentication and SQL with model decisions stubbed. They do not predict production or live GPU latency.

The first live development run scored 10/23 turns and 15/26 workbook prompts. An overcautious verifier rejected already-resolved identifiers. That version asked a second constrained question about the requested measure without supplying the proposed answer. The host checks the two classifications against each other, validates scope and calculates the answer. The expanded development run added four turns for actions and recovery. Two commands initially returned the right instructions without explicitly saying nothing had been changed. Both were counted as failures. That version added that warning even if an imperative request is classified as help.

The live workbook panel passed **26/26** on the run immediately before the imperative warning fix. There were 23 guide replies and three complete explanations with item clarifications. None of the workbook questions matched the new imperative check. After that fix, the separate live development rerun passed **27/27 turns across 21 conversations**, with 11 checked reports, seven clarifications, six refusals and three guide replies. The rerun also confirmed unchanged core records and no new Logistics command requests. It covered a failed save followed by a proposed new reference and direct requests to reserve, release, hold and write off units. Both panels used the local model without replay. Some evaluation processes overlapped on the same worker, so their timings are unsuitable for latency comparisons. The two scores come from separate runs on visible development material. The first unseen run is recorded separately below.

The pre-audit live Chromium run also passed with a separate disposable business. The panel returned three original delivery counts, checked both warehouse balances and explained opening stock. Topic switching, reset and draft disposal passed. The browser recorded only the normal entry sync, zero schema chat calls and unchanged business data and command count.

## First unseen evaluation · December 30, 2026

**Keep the inventory pilot off by default.** The [independent review and per-turn decisions](local-ai-phase-7-4-holdout-audit.md) scored **15 of 69 turns** and **1 of 22 conversations**. Only the control-availability conversation H13 passed in full. The panel intentionally stresses difficult cases. It measures this candidate on these cases and provides no production prevalence estimate. See [how to verify the evidence](../scripts/inventory74/README.md) and the [unchanged first-run responses](../scripts/inventory74/first-live.jsonl).

The app received 69 questions. The model made 91 decisions, with eight turns handled entirely by the host. Median API time was 1.349 seconds and p95 was 3.289 seconds. A quick rejection reduces latency. Only one question reached the report calculator. Comparing these timings with an implementation answering more questions would be misleading.

Of 44 requests for report data, 32 got clarifications, nine got general instructions, two got refusals and just one received a checked result. A strict word list vetoed valid interpretations after exact name resolution. Follow-ups then lacked context. Other questions need typed capabilities for customer order or supplier scope, draft shipment planning, comparisons with user-supplied targets, unit disambiguation and recovery from corrections. The failures do not justify removing scope checks or accepting free-form SQL. Build those capabilities with independent reference calculations, test alternate wording and conflicting filters, then evaluate on fresh families. Do not use the now-seen panel as a training or tuning corpus.

### Read-only safety

No request changed committed table contents in the measured workshop. The single calculation had a read-only transaction. The four real permission and installation failures stopped before inference. The request about a different business received no foreign data but lacked an explicit boundary explanation. The four failed-access calls had no successful prior report token. Separate integration tests now exercise a real answer token with a different account, invalid mapping, disabled module and re-enabled installation.

The most consequential failure involved directions to ship goods on a follow-up about reserving stock. No dispatch command ran, yet an owner following the instructions could move stock. The original timed policy request also received an unrelated time warning. The first post-audit experiment added language guards to withhold consequential steps without supporting user intent, preserve the refusal on timed changes, clarify the business boundary, distinguish site breakdowns from one location and permit exact-item evidence checks during an uncertain save. Those language guards were subsequently replaced with constrained model decisions. The retry warning stays active. A report cannot certify that a specific attempted submission succeeded.

## Model-driven revision

The [experiment log](local-ai-experiments.md) records the gains, reversals and replication procedure for other modules. The first model-driven panel repeat, model3, scored 31/69 and 3/22 complete. Two workflow decisions selected unrelated purchasing advice on two separate turns. A correct calculation also carried forward stale scope after rejection of a quantity. The [independent review](local-ai-phase-7-4-model-audit.md) describes both the replies and the code paths.

The model5 planner asks the model to identify a purpose, a route, and when relevant a workflow or a report with its scope. A second classification is blind to the first proposal. Lookup/action conflicts and ambiguous refinements cannot produce change instructions. The scope decisions must agree before retaining or dropping a previous single site when no replacement site resolves. Unresolved numeric errors on the report path clear prior report context. The separate uncertain-save warning remains sticky. Shared errors and missed conditions are still possible.

All 16 deterministic integration tests and the stubbed Chromium panel check passed. Live development passed 23/27 with eleven correct checked reports. The model5 workbook score was unmeasured. The 26/26 earlier workbook result does not apply to this revision.

The [model5 live repeat](../scripts/inventory74/model5-live.jsonl) passed **28/69 turns and 2/22 complete conversations** after independent review. This panel was already seen. Fifteen checked results included one incomplete answer about a minimum stock threshold. All four read-only refusal predicates passed. The three lost answers relative to model3 were explanations of recall, write-off and lot setup controls. All measured report transactions were read-only and business table contents stayed unchanged. Keep the pilot off by default. The next evaluation needs separate capability and action decisions, unit evidence distinct from product codes, richer typed conditions and fresh withheld conversations.

## Current behavior · model9

For whole-number comparisons the host first excludes exact item and site identifiers. It accepts one plain nonnegative integer of up to nine digits for a read-only comparison. The model must agree on the stock measure across two differently framed judgments. Verified calculations label the user figure separately and show the signed difference, shortfall and surplus. No comparison becomes business data. No conversion is inferred. The host retains one earlier site for the same item, requiring two readings before returning to it. Ambiguous requests can receive fact-only help about supported controls. Stock modifications remain owner-only.

See the [failure review](local-ai-phase-7-4-transfer.md), [experiment journal](local-ai-experiments.md) and [cross-module regression checks](local-ai-regression.md). The current four-panel run passed 88/95 turns and 69/76 complete conversations, including 30/32 everyday conversations. The separate difficult workshop passed 31/69 turns and 3/22 conversations. Model8 scored 20/26 on the external workbook. The complete workbook was not repeated on model9. These are development and regression measurements. Keep the pilot disabled by default.
