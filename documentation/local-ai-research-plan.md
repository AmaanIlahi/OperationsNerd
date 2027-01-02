# Local AI for the OperationsNerd website

Research plan for discussion with Dennis · December 4, 2026

## Objective and first decision

Give users help with operations that go beyond the tutorials. Demonstrate a balance sheet and a customer order fulfilled from multiple suppliers using multiple carriers. For each, show the steps, explain why they are needed, and offer copyable code where it helps the user check the work. Keep the current browser interface on Mac and Windows. A native desktop port is outside this research.

**First iteration: guidance, justification and copyable examples.** The assistant explains the steps while the user completes the operation in the existing forms. Start with application guides, the approved schema and facts the user provides. Propose permission-checked reads of a selected report or order as the next increment. Treat application action drafts and feasible-route generation as follow-up decisions. Dennis specified a 2024-class Mac with 36 GB RAM and a 1 TB drive or better, and that private information stays on the machine. Public web knowledge is allowed within that privacy boundary. Send the proposal for review before integration. Use fictional data for pre-integration research.

The integrated website already builds context from the selected business's approved schema, module status, mappings and workflow guides. It calls Baseten for replies and can persist reviewable schema proposals. The existing assistant route also stores messages with proposals, so changing the provider alone would leave both the proposal behavior and storage path in place. The Logistics engine already supports reservation-backed split shipments. [Assistant turn](../operations_nerd/agentic/chat.py#L253) · [Workflow context](../operations_nerd/umbrella/support.py#L35) · [Shipment constraints](../operations_nerd/modules/logistics/stock.py#L484)

## 1. Research where inference should run

Draw the data path for login, schema lookup, live records, chat, inference, logs and updates. Recommend on-device inference with the existing website served from the same machine as the local backend and private databases for the pilot. Local inference inside a hosted page alone cannot keep private app records on the machine if its API or database is remote.

| Website option | When it fits | What to verify |
| --- | --- | --- |
| **Existing website served locally, with an app-managed inference process** | First benchmark for an existing local web deployment. The browser uses the current UI while the local Python backend calls the runtime on the same machine. | Reuse the provider interface and server-side schema validation. Test process startup, shutdown, access controls and offline behavior. Identify any app dependency that still needs the network. |
| **In-browser inference with WebLLM/WebGPU** | Compare it on the locally served site. A public hosted demo can use fictional data. | Check model availability, exact output schema support, browser/GPU compatibility, cache persistence and memory pressure. Trace where records, prompts and replies go, including analytics and error reporting. |
| **Hosted website with an installed local inference service** | Deferred deployment comparison. Consider it for private use only if the complete private workflow stays on the device. | Check browser-to-loopback connectivity, permissions, authenticated pairing and origin restrictions. Trace every call from the hosted page. |

Start with the locally served website and an app-managed runtime. Compare browser inference using the same fictional scenarios. [WebLLM](https://github.com/mlc-ai/web-llm) · [Chrome local-network permissions](https://developer.chrome.com/blog/local-network-access)

### Public web knowledge

Bundle the product guides and keep public web lookup optional. For the pilot, prefer curated public references or a separate lookup using predefined generic terms, such as “balance sheet reporting date.” Retrieve public material through a path that has no access to private prompts, records, schemas, client policies or session cookies. Summarize it locally and cite the public source. Avoid putting private details into search queries, URLs, headers, logs, analytics, crash reports or remote backups. Check outbound traffic with synthetic private markers and make both demos work with the network disconnected. Public guidance can explain concepts. Current stock, account balances, rates and carrier commitments still need authoritative data.

## 2. Shortlist runtimes, models and hardware

| Candidate | Research role |
| --- | --- |
| **llama.cpp** | Lead runtime for an app-managed local process. Exercise the existing structured response contract with CPU, Apple Metal, and the Windows GPU backend suitable for the test machines. Verify the exact model template and JSON Schema features used. [Server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) · [Build targets](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md) |
| **Ollama in local-only mode** | Compare setup friction, model imports, structured responses, updates and process ownership. Verify cloud features are disabled and local replies work with internet access blocked. [Structured output](https://docs.ollama.com/capabilities/structured-outputs) · [Local-only options](https://docs.ollama.com/cloud) |
| **WebLLM and MLX LM** | WebLLM is the browser candidate. Compare supported model builds and output constraints with the local process. Use MLX LM as an Apple Silicon benchmark if the cross-platform runtime misses the Mac target. [WebLLM](https://github.com/mlc-ai/web-llm) · [MLX LM](https://github.com/ml-explore/mlx-lm) |

Compare **Qwen3.5-9B** with **gpt-oss-20b** on the reference hardware. Keep **Qwen3.5-4B** as a lighter benchmark for speed and resource use. Use compatible quantized text-only artifacts. Test equivalent browser-supported checkpoints where available and disclose any model differences. Pin model revision, quantization, tokenizer/template, runtime and checksums once shortlisted. The published Qwen3.5-4B Q4_K_M file is 3.03 GB. OpenAI reports that gpt-oss-20b can run with 16 GB of memory, which is a model figure and does not establish an app-plus-database minimum. [Qwen 4B](https://huggingface.co/Qwen/Qwen3.5-4B) · [Qwen 9B](https://huggingface.co/Qwen/Qwen3.5-9B) · [4B package](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/blob/main/Qwen3.5-4B-Q4_K_M.gguf) · [gpt-oss](https://openai.com/index/introducing-gpt-oss/)

- **Mac reference hardware.** Use a 2024-class Apple Silicon Mac with **36 GB RAM and a 1 TB drive**, or better. Benchmark the browser, web server, private databases and model together. Record usable free disk space separately from total drive capacity.
- **Windows pilot.** Keep Windows in the first research pass. Benchmark an x64 machine with comparable capacity and a 1 TB drive. Record RAM, GPU/VRAM, CPU, OS and browser versions, since discrete GPU memory and Apple unified memory do not translate directly into a Windows minimum. Establish that minimum from results.
- **Evidence.** Measure install size, peak RAM/VRAM, cold load, warm first response, full-answer latency, cancellation and one versus two concurrent sessions. Include short and large schemas, with a browser and typical app load active. If a tier misses, compare a smaller model or shorter context against the no-model help baseline. Record minimum and recommended tiers after measurement.

## 3. Compare the two ways to distribute inference

| Option | Research and acceptance evidence |
| --- | --- |
| **Website-managed setup or model download** | Test download size and progress, explicit first-run setup, interrupted downloads, quota/disk space, checksum and version checks, cache eviction, and update/rollback. For in-browser inference, test local caching under the site's origin. For the local web deployment, test the launcher/runtime cache. Show offline inference after provisioning and distinguish any hosted website calls that still require internet. |
| **Prepackaged offline inference bundle** | Test a signed, versioned bundle with the runtime, verified model weights, notices and guides as needed. Test installation and first inference on clean Mac and Windows devices with internet disconnected. For a hosted-site pilot, define how the site connects to the provisioned runtime. A fully offline website test also requires its frontend, authentication/backend and database to be available locally. |

Verify upstream redistribution terms and notices for the exact artifacts, plus platform trust prompts, disk requirements, upgrade/rollback and uninstall. Compare onboarding steps, transfer size, support burden and offline coverage before choosing. An inference bundle can accompany the website without a native desktop port.

## 4. Make application and client context available

| Context | Candidate design and alternatives |
| --- | --- |
| **Application behavior** | Ship versioned guides from enabled modules, screen and action labels, prerequisites, business rules, validation error explanations and fictional examples. Compare direct lookup by screen/operation with local keyword retrieval. Benchmark local semantic retrieval for unfamiliar wording if lookup misses. |
| **Client configuration** | Resolve the authenticated business, latest approved schema, stable field/role bindings, enabled capabilities and current UI screen. For small schemas compare compact direct injection with a scoped schema slice. In large schemas retrieve relevant entities/links by stable key and ask when a mapping is missing or ambiguous. Refresh evidence after schema edits, module changes and business switches. |
| **Live state, subject to approval** | Start with the user-selected order and a narrow read-only, permission-checked snapshot. Include order line IDs, remaining quantity, reservations, quantities already planned in drafts, and status or dates needed for the request. Compare authorized reads with user-supplied facts when records are unavailable. Keep fresh values in code and label snapshot time. |
| **Client-specific growth** | Start with approved client policies, terms and examples in the business's own workspace. Compare structured settings for enforceable rules with versioned local documents for guidance. Add approval, editing, deletion and reindexing; apply client policy only within supported app rules. Consider per-client fine-tuning only for recurring, measured failures that context or examples cannot resolve. |
| **Conversation and evidence** | Compare session-only chat with explicit business-scoped history. Give users a clear indication of which records or guides grounded the answer. Audit the current proposal/history storage path before reuse. Keep secrets out of prompts and use minimal diagnostics by default. |

The assistant should be able to find guidance for every supported operation in an enabled module. The initial quality benchmark covers the Accounting and Logistics examples below. Passing the whole company schema or record store on every turn is unnecessary to achieve that coverage. Test the first release with current UI labels, permissions, current bindings and only the records required for the selected task. Include a conflicting client document, a revoked policy, and a permission change mid-conversation. Source text can inform the response, while the application enforces permissions and business rules.

## 5. Set the guidance boundary and practice both workflows

| Interaction mode | Research decision |
| --- | --- |
| **Explain the workflow** | Pilot default. Give a short ordered procedure, why the checks matter, and optional copyable code for a local calculation or dry run. Ask for the reporting date, order or item details as needed. |
| **Explain with live state** | Proposed follow-up. Ask Dennis to confirm permission-checked access to the selected order, stock, shipments or report. Use a narrow snapshot to explain actual figures and why the application might block a step. |
| **Prepare a preview** | Future option if approved. Research a non-persisted preview with explicit differences, freshness and a handoff to the existing form. Check what would happen against the current validator. |
| **Execute a saved draft or other command** | Future scope decision. A later design would require an approved action list, exact user confirmation, authorization and validation at execution, replay protection and audit attribution. Keep the pilot's guidance path without operational write or schema proposal capabilities. |

### Accounting example: “Please help me create a balance sheet”

1. Confirm the business and the reporting date. Open **Accounting → Overview** to review the current balance sheet totals and trial balance. If the user needs a historical date, explain that this screen calls the current-date report and confirm how they can obtain an authorized report for that date before using figures.
2. Review posted entries through the cutoff and reconcile the trial balance. Draft bills and invoices belong in the posting workflow. Then review assets, liabilities and net assets. This is a point-in-time view, and net assets should equal assets minus liabilities. The report uses the posted ledger as its source. [Accounting overview](../operations_nerd/frontend_app/accounting.js#L118) · [Current report adapter](../operations_nerd/modules/accounting/adapter.py#L204) · [Report computation](../operations_nerd/modules/accounting/ledger.py#L303)

Save this example as `balance_check.py` and run it locally with Python 3. The amounts are sample USD cents. The check compares figures copied from the report with the corresponding trial balance totals.

```python
assets, liabilities, reported_net_assets = 150_000, 40_000, 110_000
trial_debits, trial_credits = 160_000, 160_000

if trial_debits != trial_credits:
    raise SystemExit("Trial balance is out of balance. Review the posted entries.")
if assets - liabilities != reported_net_assets:
    raise SystemExit("The reported net assets do not match assets minus liabilities.")
print(f"Check passed. Net assets: USD {reported_net_assets / 100:,.2f}")
```

### Logistics example: “Please help me create a shipment using multiple suppliers and transport companies”

1. Confirm the customer order, items, destination and promised date. Ask whether suppliers deliver to business stock and whether the customer accepts separate deliveries. The supported flow starts from received and reserved stock. A direct supplier-to-customer shipment or multiple carrier legs on one shipment requires a separate workflow decision.
2. In **Logistics → Purchasing**, add the supplier quotes, create and approve the applicable purchase orders, and allocate the lines to the customer demand. Then record the deliveries as they arrive. Purchasing covers the shortage, and receipts make stock available for fulfillment.
3. In **Logistics → Shipping**, check how many reserved units are available to plan. Create separate shipment drafts for each chosen carrier and add the applicable reservation quantities. Dispatch each draft with its own carrier, date and tracking reference. For example, if 6 units from supplier A are ready now, ship them with carrier A and leave 4 outstanding. After the 4 from supplier B arrive and are reserved, ship them with carrier B. The app validates remaining reservations and records one carrier per dispatch. If only 5 units are available today, explain the one-unit shortfall and check for another eligible reservation. [Purchasing, receiving and shipping forms](../operations_nerd/frontend_app/logistics.js#L265) · [Dispatch validation](../operations_nerd/modules/logistics/stock.py#L484)

Save this example as `shipment_check.py` and run it locally with Python 3. Use the order line's unshipped quantity and its reservations' **available to plan** quantities. The output is a table of quantities to enter in the existing forms after review. Replace the sample carriers with confirmed selections.

```python
outstanding = 10
available_to_plan = {"R-A": 6, "R-B": 4}
plan = [("Carrier A", "R-A", 6), ("Carrier B", "R-B", 4)]

total = 0
for carrier, reservation, quantity in plan:
    remaining = available_to_plan.get(reservation, 0)
    if quantity <= 0 or quantity > remaining:
        raise SystemExit(f"{reservation}: only {remaining} units available to plan.")
    available_to_plan[reservation] -= quantity
    total += quantity

if total > outstanding:
    raise SystemExit("The plan exceeds the outstanding quantity for the order line.")
for carrier, reservation, quantity in plan:
    print(f"{carrier} | reservation {reservation} | {quantity} units")
print(f"{outstanding - total} units remain after the proposed shipments.")
```

Both snippets work on values supplied by the user and make no network calls. The app still verifies posted figures or current reservations when users work through the actual operation. For a demo where the second delivery has yet to arrive, check only the first shipment against current reservations and discuss the second as conditional.

**Use code and math where inputs are known.** Code can compute remaining quantities, validate reservations and dates, and compare known supplier quotes for cost, capacity and deadlines. The standalone demo's hypothetical prices, capacity and dates can come from fixture rules, historical estimates or real quotes where available, with provenance. Exact current supplier terms require a reliable source. The model's role is to interpret requests, ask follow-ups and explain the computed results. If routing is later included, use a defined road/travel-time source and a solver for routes; supplier or carrier facts still need a source. [Existing supplier comparison](../operations_nerd/modules/logistics/purchasing.py#L532) · [OR-Tools routing](https://developers.google.com/optimization/routing/)

## 6. Evaluate, recommend and hand off

1. **Before integration.** Inventory the context and validate the accounting and shipping examples against the code. Compare official model/runtime options with a no-model help baseline. Any pre-approval runtime measurements use isolated tests and fictional data. Send Dennis the short proposal below and record his decision on the proposed read scope and what to demonstrate first.
2. **After scope approval.** Run a reproducible Mac/Windows pilot in the website. Check balance sheet and trial balance figures, reporting-date questions, draft-versus-posted entries and an out-of-balance example. Cover successful splits, insufficient or already-planned stock, multiple order lines/locations, completed or ambiguous orders, stale status, validation messages and denied access. Add the broader project cases of multiple items/suppliers, shared stock across customers, and a new category with a required field. Test renamed/removed or retyped fields, broken mappings, disabled modules, and one account switching between two businesses.
3. **Score the outcomes.** Compare guided completion, exact quantities, correct next step, correct clarification or refusal, source grounding, valid structured responses, install friction and measured latency. Require zero cross-business disclosure, operational writes, external inference calls, private-data egress or invented accounting, stock or deadline claims in the scripted acceptance cases. Test with network capture and confirm guides/forms still work when the model is missing or unavailable. Start with provisional targets of at least 90% correct next steps or clarifying questions and a warm 95th-percentile first response within five seconds on the agreed minimum tier. Review those targets with Dennis before the pilot and record results by hardware, browser, model, runtime and package.
4. **Recommend one supported configuration.** Compare measured quality against the deterministic baseline, device coverage and packaging support. Document what passes, what still needs a stronger machine and what stays manual. If no model clears the bar, keep the website's contextual help available while refining data and model options.

Soma owns the proposal and Logistics example. Proposed review roles are Amaan for website/provider integration and permissions, Daksh for cross-module workflow boundaries, and Dennis for acceptance and the help-versus-action decision.

## Email draft for Dennis

**Subject** · Local AI proposal for the OperationsNerd website

Hi Dennis,

I propose a first pilot in the existing OperationsNerd website on a 2024-class Mac with 36 GB of RAM and a 1 TB drive. I’ll also test on comparable Windows hardware. I’ll compare an app-managed local model with browser inference and evaluate both a managed download and an offline bundle. The private app data and inference stay on the machine. The assistant can use public reference material through a lookup that has no access to private context.

The first demonstration would show the assistant explaining how to create and check a balance sheet, and how to fulfill one order using two suppliers and two transport companies. It would give the steps and the reasons for them, with short copyable checks. Users would complete the operations themselves through the existing forms.

I propose adding read-only access to a selected report, order, stock and shipment status as the next increment. Reviewable action drafts and route generation would be separate follow-ups. Please let me know if you’d prefer either demonstration first or want live read access included in the first pilot.

Best,

Soma
