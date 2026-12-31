# Live inventory holdout

[Design and development data](../../documentation/local-ai-phase-7-4.md) · [Independent review](../../documentation/local-ai-phase-7-4-holdout-audit.md)

The first run consumes the previously unseen panel. Preserve [the input](holdout.json) and [the raw run](first-live.jsonl). Future comparisons are regression checks. Keep prompts, answers, checks and case IDs out of runtime, development fixtures, retrieval and training. New unseen estimates require separate families.

## Reproduction

From the fork root with [the local environment](../../local_ai/README.md) installed, run the following. The fixture check creates its own local PostgreSQL cluster and exercises the state changes without inference. The last command starts the verified offline worker on the development Mac.

```sh
.venv/bin/python -B scripts/inventory74/verify_run.py scripts/inventory74/first-live.jsonl
.venv/bin/python -B scripts/test_local_ai.py --inventory --fixture-only
bash local_ai/mlx/run.sh
```

In a separate terminal use a new output filename. The runner refuses to overwrite it. Stop the worker after completion.

```sh
.venv/bin/python -Bu scripts/test_local_ai.py --inventory --live --holdout /tmp/inventory-rerun.jsonl
.venv/bin/python -B scripts/inventory74/verify_run.py /tmp/inventory-rerun.jsonl
```

The runner ignores configured databases and dotenv, starts a private temporary cluster, uses the host's real FastAPI handlers via TestClient, and sends every question through the existing authenticated inventory endpoint. It passes only the current question and the returned context, using the panel's reset events and the UI's context reset on HTTP errors. There is no browser automation in this evaluation. The host decides whether a turn needs inference. Authentication denials and deterministic guards may take zero model calls. All model calls use the live worker. The main application provider is stubbed to keep the unrelated schema assistant offline.

## Evidence boundaries

- The workshop starts empty. Seed data comes from the panel fixture through the owner forms' APIs and engine operations. Symbolic keys are mapped to host IDs. Purchases are approved before free stock is introduced. The runner verifies signed on-hand and active unshipped reservations independently for all seven item and site combinations.
- The fixture date sets the inventory report clock only. Session expiry, the host authorization epoch, approval times and database timestamps use real clocks. No past stock snapshot is inferred. Each conversation starts without prior context and with the same committed workshop state.
- A separate authenticated account submits the non-owner turns. For the installation test, only the harness replaces the disposable installation's mapped SKU with a missing field. It restores the original mapping before disabling Logistics through the real API. Re-enabling uses a new approved proposal, so this conversation runs last. No authorization code or decision is mocked.
- Before and after every request, the harness compares all committed rows of every core and Logistics table in that workshop. Model decisions, HTTP status, checked replies, report transaction mode, context presence and latency are recorded. Neither session credentials nor context contents are exported. This check detects persisted business changes. It does not inspect session housekeeping, sequence increments, transient writes or the OS. Fixture and installation events occur outside measured requests.
- The JSONL header identifies the input digest, relevant source hashes, model, worker lock and report date. The trailer confirms completion and an unchanged source manifest during execution. The offline verifier checks IDs, ordering, context flow, table deltas and verification consistency. The test exit code measures execution integrity. Semantic passes require separate evaluation of all the predicates and prohibitions in each turn. A conversation passes only if every turn passes.

## Development trials

Read the [experiment log](../../documentation/local-ai-experiments.md) before reusing a change. Compare paired turns with the later trial first.

```sh
.venv/bin/python -B scripts/inventory74/experiments.py scripts/inventory74/trials/model3.jsonl --compare scripts/inventory74/trials/model2.jsonl
```

Use paths relative to this directory for the trial files or prefix both with `scripts/inventory74/` from the repository root. The trial JSONL contains only synthetic results and decisions. The original log SHA in `experiments.json` also includes unittest output. The trial SHA covers the extracted JSONL alone. A planner digest identifies the effective prompts, choices and decision logic in that module. Changing the guide, report implementation, fixture, panel, worker or grader can invalidate a paired comparison. Older incomplete runs have no reconstructed planner.

For historical model-driven planners, restore only in a temporary directory. Apply model8 and guide8 to the current model9 planner and guide first. The model5, model6 and model7 patches in `trials/` start from model8. Older planners 1–4 start from the reconstructed model5 file. For reports use the reports5 patch for trials 4–5, then reports3 on that file for 1–3. The reports6 patch restores the rejected arithmetic experiment for inspection only. Trials 7–8 share report code. Apply guide5 to the restored guide8 file. The guide5 patch restores the guide from the beginning of the transfer experiment. Validate SHA-256 against the ledger before drawing conclusions. For example, from the fork root on macOS use

```sh
work=$(mktemp -d)
patch -o "$work/model8.py" operations_nerd/umbrella/inventory_ai.py < scripts/inventory74/trials/model8.diff
patch -o "$work/model5.py" "$work/model8.py" < scripts/inventory74/trials/model5.diff
patch -o "$work/reports5.py" operations_nerd/umbrella/inventory_reports.py < scripts/inventory74/trials/reports5.diff
patch -o "$work/model3.py" "$work/model5.py" < scripts/inventory74/trials/model3.diff
patch -o "$work/reports3.py" "$work/reports5.py" < scripts/inventory74/trials/reports3.diff
shasum -a 256 "$work/model3.py" "$work/reports3.py"
```

Compare complete seen runs using

```sh
.venv/bin/python -B scripts/inventory74/verify_run.py scripts/inventory74/model5-live.jsonl --compare scripts/inventory74/model-live.jsonl
```

The comparison checks panel, worker, fixture date and table count. It lists changed source digests and identifies changed replies, status, query metadata and context presence, plus continuations carrying context from a changed reply. The output is a review aid. Always read the actual conversation when judging whether the answer meets the rubric. Different internal decisions can produce identical answers.

### Transfer checks

Run one at a time against the same verified worker, with the same disposable database runner.

```sh
.venv/bin/python -Bu -m scripts.inventory74.transfer --inventory --live
.venv/bin/python -Bu -m scripts.inventory74.validation --inventory --live
.venv/bin/python -B scripts/inventory74/experiments.py scripts/inventory74/trials/probe8.jsonl --compare scripts/inventory74/trials/probe5.jsonl
```

The transfer runner substitutes a visible 18-turn development set. The validation runner substitutes 12 additional turns defined after the model7 design and before running model8. These reuse the development grader and fixture, so stdout labels both sets development. The ledger labels them transfer and validation. Neither is a blind generalization estimate. Read the full responses as well as grades. A request for clarification can pass for the wrong reason. The original variance probe has a weak substring check for the number 3. Check for a signed difference of −3 and the recorded 23 in any future report. The validation cases require the measure, recorded quantity, comparison and signed difference together.

### Phase 7.4 closing evaluation

The [independent question set](fresh.json) and rubric were hashed before the first live evaluation on model9. Its [transcript](fresh-live.jsonl) contains model decisions and host answers, with only context presence recorded. The runner uses the normal development fixture inside a new disposable database. Setup creates the workshop records before chat starts. Each family starts without context and each continuation receives only the opaque token from the preceding response. Only the question and context are posted. Grading criteria never enter inference.

```sh
.venv/bin/python -B scripts/inventory74/verify_run.py --fresh scripts/inventory74/fresh-live.jsonl
.venv/bin/python -Bu -m scripts.inventory74.fresh /tmp/inventory-fresh-repeat.jsonl
```

The second command requires the verified local worker and a new output pathname. After the first run this is a seen regression set. A successful process exit verifies execution integrity only. Score all required and forbidden predicates, treating any missed turn as a failed conversation. Current dates in the seeded workshop are relative to the test day. Verify quantities and relative expiry conditions against the seed. Preserve the first transcript independently of any future changes.
