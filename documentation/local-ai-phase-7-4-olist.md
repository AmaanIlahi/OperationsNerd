# Phase 7.4 · São Paulo inventory workload evidence

Use the original order data to size tests of repeated demand and order grouping. **Olist contains no warehouse inventory ledger.** Stock quantities, purchase commitments and fulfillment decisions in OperationsNerd tests must come from a separate synthetic fixture. No business database, model or operational API reads this profile.

## Population

The [aggregate profile](../scripts/inventory74/olist.json) covers orders with at least one seller whose recorded city is exactly `sao paulo` and state is `SP`. It includes all destinations. Each order counts once. Item counts include only matching sellers' rows. Seller city is a proxy for origin. The archive does not establish where a warehouse is located.

- Nationally there are 99,441 orders, 112,650 item rows and 96,478 orders marked delivered. Of the delivered orders, 68,641 have a seller anywhere in São Paulo state, 24,039 have a seller in São Paulo city, 15,045 have a customer in the city, and 4,074 have both. These populations overlap.
- Of 24,588 orders with a city seller, 24,039 are marked delivered. The workload omits 276 shipped, 131 canceled, 78 invoiced and 64 processing. It therefore understates all demand and cannot measure unmet demand. Three delivered orders lack a carrier handoff or arrival timestamp. Another 60 fail the purchase ≤ handoff < arrival check. They remain in purchase-volume counts.
- The 24,039 delivered orders contain 27,357 city item rows from 661 sellers across 7,715 products. A seller-product pair approximates a seller's SKU. Of 7,832 pairs, 3,265 appear in multiple distinct orders, 439 in at least ten, and the most frequent in 425. Repeated rows in one order count once toward recurrence.
- 2,275 orders have multiple city item rows. Of the complete population, 1,776 repeat a city seller-product pair, 562 include multiple city products, and 76 have multiple city sellers. Across the full order, 457 have multiple sellers and 386 also contain non-city rows. These categories overlap. They support tests of line grouping and join duplication. They cannot prove split shipments, package counts or partial receipts.

## Workload choices

These counts use the recorded purchase date, with inclusive boundaries, no time-zone conversion and no reassignment of historical dates. Daily percentiles use nearest ranks across all calendar days. The January windows overlap. The data are historical observations across sellers, so the counts are sizing guides rather than forecasts.

| Purchase window | Orders | City item rows | Seller-product pairs | Pairs in multiple orders | Daily orders p50 / p95 / max |
| --- | ---: | ---: | ---: | ---: | ---: |
| Nov 1–30, 2017 | 1,763 | 2,059 | 1,106 | 300 | 46 / 108 / 282 |
| Jan 1–28, 2018 | 1,774 | 1,962 | 949 | 284 | 60 / 88 / 95 |
| Jan 1–Apr 1, 2018 | 5,344 | 6,004 | 2,210 | 827 | 56 / 82 / 95 |
| Jan 1–Jul 1, 2018 | 10,459 | 11,915 | 3,849 | 1,515 | 56 / 82 / 101 |

Use four weeks for repeated-order checks, 13 weeks for quarter boundaries, and 26 weeks for a larger catalog. Test the November peak independently. The 26-week sample spans 420 active sellers. Per active seller the median was seven orders, the 95th percentile 74 and the maximum 960. Replaying all 10,459 into one tenant is a stress scenario. A seller shared by multiple orders counts once per order, and one order may contribute to multiple sellers.

## What the synthetic tests must establish

Use invented item and location names. Keep line quantities explicit. The source item-row index is a sequence number. Never sum it as quantity. Exercise an item repeated on one order, two distinct products, demand across orders and several suppliers for one item. Separately construct multi-lot and multi-location cases, active and released reservations, expired and held stock, count adjustments and write-offs. Reconcile opening + receipts − dispatches + signed adjustments − write-offs to committed on-hand stock. Check available and usable quantities separately. Combine partial receipts with dated and undated purchase promises, outstanding demand, dispatch and confirmed delivery. Supplier timeliness requires actual purchase and receipt records. Olist customer delivery estimates cannot supply that measure.

The [previous builder](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/scripts/build-parcel-demo.py) retained 6,718 single-item deliveries across six routes from São Paulo and Ibitinga. It grouped products by category and weight band. The [replay SQL](https://github.com/somadisingh/logisticsnerd/blob/a8f65405157dfe63fdddf706381e31f0ce0caa5c/supabase/demo/parcels.sql) used simulated receipts, parties, stock and schedule. That classroom fixture stays separate from these source counts and all host inventory tests.

## Optional synthetic scale test

Run the [scale test](../scripts/inventory74/scale.py) from the fork root with Python 3.12 and `requirements-dev.txt` installed. It creates a disposable local PostgreSQL cluster, ignores application database settings, uses the existing two-location fixture and submits additional orders through the owner API. It needs no Olist files or running app. All model decisions are stubbed.

```bash
.venv/bin/python -B scripts/inventory74/scale.py
```

The 74-order checkpoint uses the 26-week seller p95. The final 282 orders simulate the November citywide daily peak concentrated into one business. The synthetic mix includes 25 orders with a repeated SKU and eight with multiple products, approximating November's proportions. One SKU occurs in 31 orders, the November monthly maximum. Explicit invented quantities produce 315 lines across 25 active items. This combines separate sizing observations into a stress test.

On one arm64 run with Python 3.12.16, all 52 timed owner requests passed the 2.5-second per-request budget. At 74 orders, the popular SKU returned all 20 demand lines. Line 21 and the final 33-line request both produced clarifications without partial totals. The other 24 SKUs returned the expected quantities and totals at both catalog sizes. Median / p95 request times were 36.0 / 42.0 ms for 25 items and 73.8 / 81.8 ms for 500 items. Adding a 501st unsynced CRM item blocked the report while workflow guidance stayed available. These sequential in-process timings exclude model inference and fixture loading.

## Reproduce the source profile offline

Use Python 3.12 from the fork root and a private copy of the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) ZIP. The [profiler](../scripts/inventory74/olist.py) checks SHA-256 `967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784` and the four CSV digests before use. It reads orders, items, sellers and customers directly in memory. It emits aggregate totals only. Omitting `--check` prints the deterministic JSON.

```bash
python3.12 -B scripts/inventory74/olist.py /path/to/olist.zip --check
```

This educational aggregate profile adapts Olist's source under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Preserve attribution, the stated license and the description of the transformations when sharing the profile. Keep the original ZIP, CSVs, row identifiers and derived business records outside version control. Exclude this research material from commercial installation and runtime inputs.
