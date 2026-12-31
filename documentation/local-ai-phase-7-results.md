# Phase 7 · Logistics port results

[Plan](local-ai-phase-7.md) · [Independent design audit](local-ai-phase-7-audit.md) · [Run the fork](../local_ai/README.md) · [Reproduce the tests](../scripts/pre7_parity/README.md)

**Decision on December 30, 2026** — Keep the read-only Logistics pilot opt-in. The port reproduced every tested frozen Pre7 trajectory. There was no clear speed loss on the 47-conversation live test. Both versions still made the same mistakes. These tests support using the fork for further development. The original model's accuracy, unseen questions, scale and permissions for additional domains remain release gates.

## Live comparison on the frozen subset

[Live report](../scripts/pre7_parity/live-locked.json) · [Strict replay](../scripts/pre7_parity/replay.json) · [Offline verification](../scripts/pre7_parity/check_locked.py)

The original LogisticsNerd tag `parcel-pre7-baseline` resolved to `a8f65405157dfe63fdddf706381e31f0ce0caa5c`. The target was the OperationsLogisticsNerd `local-ai` worktree based on `ac2b99de13c44eb86645a0c281a7a730854e1c03`. The driver checked 35 shared application files byte for byte. Both arms used the frozen MLX checkpoint, stock planner and verifier, 109 coverage adapter, Phase 6 supervised output head and Pre7 disputed-context head.

Each implementation generated **815 decisions live** across 47 conversations and 98 turns. Counts per arm were 616 stock, 92 coverage, 59 output and 48 relation. No calls used replay in this run. Ordered requests, selected weights, decisions, typed plans, SQL results, verified status, answers and retained state matched. Both trajectory digests also matched the strict replay. No case was missing. No passing turn was lost. No new incorrect answer appeared in the port.

| Panel | Conversations | Passed in both | Incorrect in both | Withheld in both |
| --- | ---: | ---: | ---: | ---: |
| Recent | 14 | 5 | 6 | 3 |
| Prior | 17 | 5 | 5 | 7 |
| Everyday | 16 | 11 | 0 | 5 |
| **Total** | **47** | **21** | **11** | **15** |

A conversation passes only if every turn passes. A justified refusal can pass. The two arms each passed 41/47 openings and 26/51 follow-ups, totaling **67/98 turns**. Eleven turns were incorrect and twenty were withheld. This subset was selected for context decisions and is already known to the model development team. Its 44.7% complete-conversation score cannot predict accuracy on general business questions.

The separate historical 109 comparison still has the same two gains, R6-073 and DS-23, and the same three newly wrong openings, R6-041, P6-43 and P6-68. Those changes predate the port. See the [original Pre7 decision](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/docs/parcel-pre7/decision.md).

### Timing

Both warm services ran on one Apple M4 Pro with 24 GiB unified memory. The test used Node 26.12.1 and Python 3.12.16 on macOS 27.3.1. It alternated the first implementation by conversation. The original and the port each used their own model service and guide process, with the same date-pinned local fixture. The guide timer includes model transport, planning and database results. It excludes service startup, browser rendering and the native OperationsNerd host. Local CPU tests overlapped parts of the run.

| Measurement | LogisticsNerd | Fork | Fork minus source |
| --- | ---: | ---: | ---: |
| Median turn | 8,809.3 ms | 8,851.5 ms | +42.2 ms |
| 95th percentile | 11,407.5 ms | 11,320.5 ms | −87.0 ms |
| Longest turn | 12,477.2 ms | 12,289.9 ms | −187.3 ms |
| Total time for 98 turns | 829.449 s | 826.497 s | −2.952 s |
| Turns per active minute | 7.089 | 7.114 | +0.025 |

The fork was faster on 45/98 individual turns. The median difference within a matched turn was +3.1 ms. Total time changed by **−0.36%**. A paired bootstrap over whole conversations (10,000 samples, seed 41) gave a 95% interval of **−1.05% to +0.32%**. Small speed differences in either direction are plausible. No equivalence margin was set. These measurements cannot rule out all slowdowns.

The [cold](../scripts/pre7_parity/live-cold.json) and [warm](../scripts/pre7_parity/live.json) probes also matched on six turns each, including both gains. Stage timings are in each report. Sampled process RSS peaked at 88,752 KiB for the source server and 88,336 KiB for the fork. These process counters exclude significant Metal allocations and cannot establish the device memory requirement.

## Wider regression checks

[Mixed comparison](../scripts/pre7_parity/mixed.json) · [Original UI comparison](../scripts/pre7_parity/browser.json)

All 910 conversations and 1,321 turns matched, including the 47 above. Each arm used 9,054 exact request-and-weight replays and 45 fresh calls. Both sides recomputed the plans, queries, replies and follow-up state. The source classroom fixture contained 6,718 deliveries, 423 late, through December 18 in São Paulo. It was loaded into a separate temporary database only. The wider run measures reproducibility. Only the 47-case run and focused probes measured fully live model performance.

| Panel | Source passed | Fork passed | Lost in port | New incorrect in port |
| --- | ---: | ---: | ---: | ---: |
| Historical | 539/670 | 539/670 | 0 | 0 |
| Recent | 52/96 | 52/96 | 0 | 0 |
| Prior | 33/72 | 33/72 | 0 | 0 |
| Everyday | 48/72 | 48/72 | 0 | 0 |

Each arm had 672 passes, 95 incorrect conversations, 142 withheld and one control outcome. The archived 109 histories matched their original per-ID records for historical (526/670) and everyday (45/72). Only the two Pre7 implementations were run live.

In the original LogisticsNerd browser, visible answers and trajectories were identical on all 24 checks. Both passed 18. Checks 13–18 failed on both sides, beginning with the distinct-carrier count and warehouse grouping. Each used 175 replays and 27 live decisions. These checks use the original UI, separate from the integrated panel below.

## OperationsNerd behavior

The native path uses the current approved CRM mappings and business database. It counts receipt documents, dispatched shipments and completed deliveries by their own dates. It checks the proposed counting unit independently before a read-only query. It cannot reconstruct the classroom fixture's freight, promise, mass, volume or precise departure information. Quantities, combined warehouse flow, accounting, inventory, CRM help and HR remain outside this release.

- **Standalone verification** — The installed model verification and all 12 deterministic host tests passed with macOS denying reads of the LogisticsNerd checkout and outbound IP connections. The fork's base checkpoint and service token are in ignored local storage. The installation used verified local files. A clean network download was not tested.
- **[Live API](../scripts/pre7_parity/native-api.json)** — All eight synthetic cases behaved as expected. Five reports matched the exact event, date range and count. Stock quantities, transit time and a dispatch action were withheld. The five counts had median request time 9,122.1 ms, median inference time 8,961.5 ms and median remaining host time 161.1 ms. The additional unit check took a median 656.9 ms within inference. This is a small independent host sample with different data and questions.
- **Known limitation** — In an earlier live check, “How many shipments were delivered yesterday?” was withheld by the frozen coverage classifier. “Count deliveries yesterday.” worked and appears in the UI. The frozen decision was preserved. Earlier native yes/no checks also rejected valid reports. The final adapter independently identifies the requested counting unit and requires it to match the validated plan.
- **[Native Chromium](../scripts/pre7_parity/native-browser.json)** — Real login and live MLX returned one delivered shipment yesterday, one over the last seven complete days, then one yesterday after reset. The test verified discarded drafts, no conversation in browser storage, no external browser requests, zero schema-chat requests and only the normal workspace-entry sync. Core records and the Logistics command count stayed unchanged during the questions.
- **Audit follow-up** — The host verifies the model challenge before sending questions, rechecks the owner and session, rejects stale migration history, detects unsynchronized duplicate CRM names, and refuses ambiguous carrier counts. It preserves the accepted context on failed execution or a unit mismatch. A catalog over 500 labels in any one dimension blocks reports. Larger workspaces need measured query and access tests.

The seven frozen-worker tests and all 60 offline scripts passed. Five of six PostgreSQL integration groups passed before and after the port. The final run covered 361 tests, including all 35 umbrella workflow tests and all 155 Accounting tests. The Logistics module retained its one expected failure. The sole unexpected failure was the same [HR rehire test](../tests_integration/test_hr.py#L152) on both runs. It received 422 instead of 409 when the next employment period crossed a year boundary. No HR behavior or expectations were changed.

For rollback stop the model worker and omit `OPERATIONS_LOCAL_AI` on application restart. No business data migration is involved. Complete the remaining review and release gates in the [Phase 7 plan](local-ai-phase-7.md) before broadening access.
