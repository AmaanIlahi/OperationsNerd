# Local logistics questions

This is the opt-in Phase 7 pilot for a development Mac. It needs only this fork after installation. The original LogisticsNerd checkout and the Olist fixture are used exclusively in [comparison tests](../scripts/pre7_parity/README.md). See the [plan](../documentation/local-ai-phase-7.md), [independent review](../documentation/local-ai-phase-7-audit.md) and [measured results](../documentation/local-ai-phase-7-results.md) before using it.

## Run from the fork root

Use Apple Silicon with Metal, Python 3.12 and Node with native TypeScript and `RegExp.escape` support. Testing used Node 26.12.1. The worker runs on loopback, one question at a time. No npm install or external AI provider is required.

1. Follow the [host installation](../README.md#operationsnerd--logisticsnerd) to create `.venv` with `requirements-dev.txt`. Follow the [MLX setup](mlx/README.md) once to install the pinned checkpoint and private service token into ignored `.local/pre7/`. Never commit this directory.
2. Start the model in one terminal. Wait for the Pre7 ready message.

   ```sh
   shasum -a 256 -c local_ai/application.sha256
   bash local_ai/mlx/run.sh
   ```

3. In a second terminal, run the local application. This command disables .env loading and hosted chat, and selects the launcher's **persistent** local PostgreSQL cluster under `.local/postgres/`. It can reuse existing local accounts and businesses. For an isolated test without user data, use the commands below instead.

   ```sh
   env -u OPERATIONS_DATABASE_URL -u OPERATIONS_ADMIN_DATABASE_URL \
     PYTHON_DOTENV_DISABLED=1 OPERATIONS_LOCAL_AI=1 LLM_PROVIDER=stub \
     .venv/bin/python scripts/run_integrated.py
   ```

4. Open [the app](http://127.0.0.1:8765/app/) on the same machine. Sign in as the owner and open a business with Logistics enabled. For a new local demo, sign up with the normal `local-demo` invitation, choose Toy store and review and approve the Logistics mappings. Open **Logistics → Local AI**. Try “Count deliveries yesterday.” Check the displayed dates, event and counting unit. Ask a follow-up, or use Reset for a new report.

If the tab is missing, check the local flag, development environment, database addresses and Logistics enablement. If a request is unavailable, check the model terminal, checksums, Node version and port 11448. Stop both processes with Ctrl+C. Omit `OPERATIONS_LOCAL_AI` on restart to disable the feature. The port adds no database migration. The usual workspace entry still synchronizes Logistics references. Asking a question, resetting and changing tabs do not trigger that synchronization.

## Optional CRM and onboarding pilot

Set `OPERATIONS_CRM_AI=1` together with `OPERATIONS_LOCAL_AI=1` in step 3. Select a business, then **CRM → Local help** in the Assistant pane. No Logistics installation is necessary. Ask “How should I describe my business?” or “Which fields are required on Customer?” Use **Reset** to forget this thread or **Back to Assistant** for the existing proposal workflow. Local questions never generate proposals or make changes. The regular Assistant follows its own provider configuration.

See [scope, evaluation and limitations](../documentation/local-ai-phase-7-5.md). Omit the CRM flag on restart to remove this panel.

## Optional inventory pilot

Add `OPERATIONS_INVENTORY_AI=1` alongside `OPERATIONS_LOCAL_AI=1` in step 3. Open **Logistics → Local AI → Inventory**. Try “How do I record opening stock?” or select a balance example using your own SKU. Switch topics or reset to clear the conversation. Remove the inventory flag and restart to return to counts only.

The [inventory pilot](../documentation/local-ai-phase-7-4.md) uses the same local worker and a separate read-only endpoint at `/api/businesses/{business_id}/logistics/inventory/local-ai`. The host shows guide text and current single-item calculations. The model has no command interface. Perform any changes yourself through the normal controls. If a save is uncertain, check existing entries before doing anything else.

To compare a balance, give a single item, location, measure and whole number in the recorded unit. The displayed difference is the recorded quantity minus your figure. A shortfall or surplus is a one-time calculation. It never sets a stock policy or changes a record. Include the exact site again if the scope is unclear. Check the displayed unit because the assistant can miss a unit request. See the [transfer review](../documentation/local-ai-phase-7-4-transfer.md) for limitations.

## What a count means

| Result | Population |
| --- | --- |
| Delivered shipments | Distinct shipment IDs with a delivered tracking event in the interval. Other events do not multiply the count. |
| Dispatched shipments | Distinct shipment IDs on their dispatch date, including shipments still in transit. |
| Receipt documents | Distinct receipt IDs on the header's received date. Split lots and multiple lines on a receipt count once. |

- The supported window is 182 complete UTC days through yesterday. Last week means seven complete days. Last month means the previous calendar month. The answer shows inclusive dates. Dispatch and receipt business dates are used as recorded.
- All three counts can use warehouse filters and grouping. One document can span warehouses, so row totals may exceed the overall count. Deliveries also support customer and recorded carrier labels, including distinct counts. Carrier names are manually entered. They do not establish legal carrier identity. Ambiguous values can prevent a result. Top and bottom groups include ties.
- Delivery counts cannot verify goods quantities, paired inventory flows, promised arrival, lateness, transit duration, freight, parcel dimensions, routes or sender identity. A PO deadline or quote cannot stand in for missing parcel facts. HR and Accounting remain outside local help.
- A verified count means that the planner and checks agreed and the server calculated a result with the displayed scope. The model can still misunderstand a question or withhold a valid answer. Check the scope before using the count.

## Data and execution boundaries

The browser sends a question of up to 1,000 characters and optional opaque context to `POST /api/businesses/{business_id}/logistics/local-ai`. The host checks same-origin loopback access, the session, private business identity, owner, current schema, enabled module and reviewed mappings. Only local PostgreSQL is accepted. No schema chat, command, external model, browser storage or stored conversation is used by this path.

[The host](../operations_nerd/umbrella/local_ai.py) starts a fresh [Node bridge](operations.mjs) with an empty environment. It uses the frozen decision engine and protected memory. The MLX service receives constrained prompts, questions, retained context and applicable literals. The host checks the local worker identity before each request. Database credentials, cookies, the full CRM catalog and query rows stay outside the model. The browser holds only the current panel state. Accepted context lasts up to ten minutes per accepted turn, with five turns per chain, bound to one login, business, mapping and reporting day. A server restart invalidates it.

The [native report adapter](../operations_nerd/umbrella/local_reports.py) restricts the typed proposal before SQL. After the frozen verifier accepts it, an independent stock-model check identifies the requested counting unit without seeing the proposed plan. The host compares the unit, preview and final request and checks access again. Fixed queries use short, read-only repeatable-read snapshots. There is no open business connection during inference. The statement timeout for report reads is 2.5 seconds. The planner has 35 seconds and the host applies a 40-second overall timeout. Above 500 entries in **any** name catalog the pilot withholds all reports. More than 20 result groups require a narrower question.

## Check the installation without using a business

Run these commands at the fork root. The API and browser tests create temporary PostgreSQL instances and use synthetic CRM, purchase, receipt and shipment records. The first three commands work without the model server. The UI test needs Node.

```sh
.venv/bin/python -B -m unittest local_ai.mlx.test_frozen
.venv/bin/python -B operations_nerd/tests/test_logistics_local_ai.py
.venv/bin/python -B scripts/test_local_ai.py
# With the verified worker running
.venv/bin/python -B scripts/test_local_ai.py --live
# Optional Chromium check using a test-only Playwright install
.venv/bin/python -B -m scripts.pre7_parity.native_browser --playwright /path/to/node_modules/playwright --live
```

For the wider host suite use `.venv/bin/python scripts/test_integration.py`. The [comparison harness](../scripts/pre7_parity/README.md) has separate prerequisites. Run the GPU tests one at a time.

## Source identity

The source is [LogisticsNerd at parcel-pre7-baseline](https://github.com/somadisingh/logisticsnerd/tree/a8f65405157dfe63fdddf706381e31f0ce0caa5c). Files under `server/`, `src/` and `docs/` preserve the original guide and its comparison dependencies. The typed planner and demo formatter live in the host Logistics module. The [application manifest](application.sha256) pins these files and the new Node bridge. The business route calls only the integrated entry point. It never launches the original web gateway, queries the classroom tables or uses benchmark replays. The [MLX notes](mlx/README.md) describe the separately pinned model runtime and learned weights.

## Optional Accounting pilot

Set `OPERATIONS_ACCOUNTING_AI=1` alongside `OPERATIONS_LOCAL_AI=1` in the local launch above. As owner, open an enabled **Accounting → Local AI** tab. Ask about a setup task, a payment workflow, or a single posted USD report. Try “What was our profit last month?” or “Show outstanding receivables as of 2024-02-29.” Check the scope in the answer. The model may misunderstand the request. Reset or leave the tab to clear local context.

This feature cannot submit a proposal, email an invoice or move money. Keep it off in production. Remove the Accounting flag and restart to disable it. See [Phase 7.6](../documentation/local-ai-phase-7-6.md) for evaluation and known issues in the existing owner forms.

## Optional HR pilot

Set both `OPERATIONS_HR_AI=1` and `OPERATIONS_LOCAL_AI=1` in the development launcher above. Sign in as the owner of a business with HR enabled and open **HR → Local AI**. Remove the HR flag and restart to disable it.

Ask how to rehire a former employee, why leave approval conflicts with a shift, or how to complete an onboarding task. For a current policy, give its exact lowercase code from Allowances in quotes. For a calculation use invented figures in days, ISO dates or 24-hour times. Check the displayed inputs. Examples use no staff records. The only business result is the current leave policy for a single code.

Keep names, IDs, notes, health and pay information out of chat. Never resubmit an uncertain save based on a chat reply. Check the original record with the owner. Reset or leave the tab to clear the conversation. See [Phase 7.7](../documentation/local-ai-phase-7-7.md) for tests and limitations.

## Optional customer activity pilot

Set `OPERATIONS_COMBINED_AI=1`, `OPERATIONS_LOCAL_AI=1`, `OPERATIONS_CRM_AI=1` and `OPERATIONS_ACCOUNTING_AI=1` for a local development launch. Enable Logistics and Accounting in one business. Both must use the same approved CRM customer type and name field. Open **Logistics → Local AI → Customer activity**. Inventory and HR have separate opt-ins.

Ask “By customer, show deliveries yesterday and outstanding receivables.” The result shows delivered shipment counts and open posted USD invoice amounts, including customers with either activity. A balance may relate to an entirely different sale. Use the dates and scope shown in the reply. A date correction can recalculate both measures. A specific invoice cannot be linked to a shipment here. Switch topics or reset to clear the conversation. Remove the combined flag and restart to disable it.

See the [Phase 7.8 walkthrough and measurement notes](../documentation/local-ai-phase-7-8.md) for the real-app test, supported limits and misses.
