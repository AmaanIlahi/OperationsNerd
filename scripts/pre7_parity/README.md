# Frozen Pre7 comparison

Use this test harness to check whether the fork reproduces the tagged LogisticsNerd parcel pipeline on the **same Olist fixture**. The [Phase 7 plan](../../documentation/local-ai-phase-7.md) describes separate acceptance tests for the integrated business reports. See the [results and limitations](../../documentation/local-ai-phase-7-results.md).

The fixture is the source project's educational adaptation of the Brazilian E-Commerce Public Dataset by Olist. Keep it in the isolated test database. [Source attribution and CC BY-NC-SA 4.0 terms](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/docs/parcel-demo.md#data-and-validation) apply.

## Prerequisites

Run the commands from the OperationsLogisticsNerd root with the project's Python 3.12 virtual environment, [development dependencies](../../requirements-dev.txt) and Node with native TypeScript support. The recorded run used Node 26.12.1. PostgreSQL starts in a temporary directory. The harness never needs the application database or its credentials.

Set `SOURCE` to a trusted LogisticsNerd checkout at tag `parcel-pre7-baseline` (commit `a8f65405157dfe63fdddf706381e31f0ce0caa5c`) with no tracked changes. The comparison imports code from that checkout. Only the test harness needs that path.

```sh
SOURCE=../logisticsnerd
```

Replay and mixed mode also need the original local `calls.jsonl` files under the source checkout's `.local-planning/local-ai/`. These files are outside Git. Replay uses `parcel-pre7/evaluation/{fresh,prior,everyday}-extension/`. Mixed adds `parcel-phase6-recovery/evaluation/{fresh,prior,everyday,regression}-supervised/`. The driver checks each file against the receipt in the tagged report. Live mode can run without these logs.

## Run a comparison

| Mode | Cases per implementation by default | What happens at each inference call |
| --- | --- | --- |
| `replay` | 47 conversations, 98 turns | Require a recorded structured decision with the same raw request SHA-256 and weight identity. An unknown pair stops the run. No MLX process is needed. |
| `mixed` | 910 conversations, 1,321 turns | Reuse an exact match from either verified archive. Each implementation calls its own live MLX server for every unmatched request, including changed branches. |
| `live` | 910 conversations, 1,321 turns | Call the two live MLX servers independently for every decision. This can take hours. |

Run the locked comparison first.

```sh
.venv/bin/python -B -m scripts.pre7_parity --source "$SOURCE" --mode replay
```

For mixed or live runs, provision both MLX installations before starting. Use separate terminals for the source and fork servers. In the source terminal, set `SOURCE` as above and start the [tagged launcher](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/models/parcel-pre7/README.md) explicitly. Check its startup message for `pre7` and the `output` and `relation` heads. The regular demo defaults to the 109 control, and the source model name alone cannot distinguish the two variants.

```sh
cd "$SOURCE"
.venv/bin/python scripts/parcel_pre7_frozen.py
LOGISTICS_GUIDE_BACKEND=mlx LOGISTICS_PARCEL_VARIANT=pre7 LOGISTICS_GUIDE_OLLAMA_PORT=11449 bash scripts/run-local-guide.sh
```

In the fork terminal, start the [fork launcher](../../local_ai/mlx/run.sh). The driver reads the private token created by [model setup](../../local_ai/mlx/prepare.py) from `.local/pre7/token` and sends it only to the fork's loopback endpoint.

```sh
bash local_ai/mlx/run.sh
```

Run one comparison at a time in the original terminal. The source and target ports default to 11449 and 11448. Use `--locked` to run the original 47 conversations with no replay in live mode. Use `--ids` for a smaller selection. The three below cover both previously recorded gains and a withheld follow-up that preserves state.

```sh
.venv/bin/python -B -m scripts.pre7_parity --source "$SOURCE" --mode live --locked
.venv/bin/python -B -m scripts.pre7_parity --source "$SOURCE" --mode live --ids R6-009 R6-073 DS-23
.venv/bin/python -B -m scripts.pre7_parity --source "$SOURCE" --mode mixed
.venv/bin/python -B -m scripts.pre7_parity --source "$SOURCE" --mode live
```

Progress goes to stderr and the JSON report goes to stdout. Redirect stdout to a new file for each run. Stop the two model servers separately with Ctrl+C when finished. The driver closes the guide workers and temporary database.

## Read the results

The [driver](__main__.py) fixes the source replay date to December 19, 2026. It checks that the demo contains 6,718 distinct delivered shipments, 423 late, through December 18 in São Paulo time. Both implementations use the same read-only fixture. Separate [Node workers](guide.mjs) invoke each checkout's guide middleware with a new conversation for each case. The driver alternates which implementation goes first. Each side runs its own typed planner and SQL, including during replay. Only questions and test controls go to the guide. Scoring keys stay in Python.

- `differences` lists case IDs where the implementations disagree. The trajectory digest covers ordered model and planner calls, selected weights, results, proposals, validation, execution, checked status, answer, retention and decoded conversation state. Random tokens, expiry timestamps and elapsed time are excluded.
- `locked_mismatches` lists cases where either side disagrees with an archived Pre7 reply after removing timing. The 47 locked cases are included in the larger panels. Count them once. A missing trace in replay, incomplete run, paired difference or locked mismatch causes a nonzero exit.
- `panels` reports whole-conversation grades from the source scorer. `control109` and changes versus 109 use the archived control outcomes by ID. The two active arms are Pre7. `targeted_turns` counts the fork's individual turn grades only for the selected locked cases.
- `calls` separates live and recorded decisions by routed head. Only live mode reports latency. Stage timings include the model HTTP round trip. Turn timings measure the guide request including inference and planning. They exclude model startup, browser rendering and the integrated business API. For a cold comparison restart both servers, then repeat the same cases on both warmed servers under comparable load.

[The full live subset](live-locked.json) matched the [strict replay](replay.json) on 47 conversations, 98 turns and 815 decisions per arm. Each entry in `paired_ms` contains the source turn times followed by the target turn times, regardless of execution order. `grade_mismatches` identifies changes against archived step or conversation grades. The smaller [cold](live-cold.json) and [warm](live.json) checks exercised 51 live model calls per arm per run. The [mixed comparison](mixed.json) includes all 910 conversations and cannot support a live speed claim. Identical trajectories can include identical wrong answers.

To check the two saved reports and reproduce the timing analysis offline, run the following from the fork root. Only the Python standard library is needed.

```sh
.venv/bin/python -B -m scripts.pre7_parity.check_locked
```

Use `--live path/to/live.json --replay path/to/replay.json` to check a repeat. This checks the run type, grades, digest, call totals and paired timing data. The percentage interval uses 10,000 paired bootstrap samples of whole conversations so each opening stays with its follow-ups. A successful check means the saved data match. It cannot establish accuracy on new questions or guarantee equal speed.

## Legacy browser controls

With both MLX servers running, leave port 5187 free. The source needs Vite, Playwright and Chromium installed, plus the mixed-mode archives and `.local-planning/local-ai/parcel-phase6-recovery/evaluation/browser-supervised/calls.jsonl`.

```sh
.venv/bin/python -B -m scripts.pre7_parity.browser --source "$SOURCE"
```

The [browser driver](browser.py) runs the [original Playwright script](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/scripts/test-parcel-chat.mjs) unchanged on the tagged UI. Each implementation gets a separate Chromium session, an in-memory Vite build served on loopback and a fresh guide identity. The [test server](browser.mjs) uses the same date-pinned fixture and routes the guide through the corresponding middleware, planner and model selector. The 24 ordered checks include both typed prompts and the five example selections. Checks 3 and 8 ask the same warehouse question. Keep this denominator separate from the conversation panels.

The [browser report](browser.json) compares exact displayed text, response status, checked state, labels, answers and ordered call digests. It reports the original script's failed controls by one-based index. The comparison exits successfully when both sides match, even when both miss the same controls. Calls use mixed replay. The original script's optional nonzero inference-time check is disabled because replay can take zero milliseconds.

## Integrated OperationsNerd browser and API

The [native browser driver](native_browser.py) uses fresh local PostgreSQL, a temporary Uvicorn port, real login and synthetic CRM records. Supply a test-only Playwright package with Chromium installed. The fork needs only its own model worker for these live tests. Omit `--live` to substitute deterministic model decisions. No source checkout is required.

```sh
.venv/bin/python -B scripts/test_local_ai.py --live
.venv/bin/python -B -m scripts.pre7_parity.native_browser --playwright /path/to/node_modules/playwright --live
```

The [native API results](native-api.json) measure the full local test request. Model time includes identity challenges and transport. The independent unit check is included in model time. Host time is the remainder. The [Chromium results](native-browser.json) include the initial count, changed time window and fresh question after reset. The browser driver rejects external requests, extra synchronizations, schema chat and persisted conversation data.

## Coverage limits

These comparisons inject test transports into the frozen guide. Exercise the fork's [native worker](../../local_ai/operations.mjs), actual OperationsNerd UI, business authentication, approved bindings and host data semantics separately.

Treat the known panels as regression evidence. Mixed and replay runs cannot measure end-to-end live inference speed. A clean comparison leaves the original model's remaining errors and independent evaluation on unseen questions open.
