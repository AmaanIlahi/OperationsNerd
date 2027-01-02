# How well does Accounting handle an owner's conversation?

## What the workbook tests

The [screen audit](local-ai-phase-7-6-accounting-map.md) checks all 29 workbook rows against the integrated product. The first 26 are getting-started questions. The final three ask about historical cash, overdue customers and monthly receivables. All are single messages. The workbook tests neither carrying a date from one report to a different report nor correcting a misunderstanding after a response. Its expected answers also need product review. For instance, a paid invoice cannot be voided even if only part was paid.

## External sanity check

Public product examples describe what vendors advertise. Support threads show specific user problems. Neither source estimates how frequently customers ask each question. The test messages are original synthetic conversations, not customer transcripts.

- [Xero JAX examples](https://central.xero.com/0/article/Use-Just-Ask-Xero-JAX) span historical results, cash trends, obligations, collections and invoice preparation. An owner can move from looking at a number to asking whether it covers a future commitment.
- [QuickBooks business health](https://quickbooks.intuit.com/r/news/quickbooks-plugin-chatgpt/) combines profit, cash, sales and overdue amounts. [Intuit Intelligence](https://quickbooks.intuit.com/r/product-update/intuit-intelligence-ai-business-tax-2026/) also illustrates filtering invoices by period. Here, an aging cutoff and a filter on the invoice issue date are distinct requests.
- [QuickBooks Community on partial payments](https://quickbooks.intuit.com/community/other-questions-36/matching-multiple-part-payments-to-one-invoice-in-qb-110466) and [bank matching](https://quickbooks.intuit.com/community/banking-4/why-can-t-i-find-a-transaction-to-match-to-a-bank-deposit-in-quickbooks-online-24717) show owners reconciling the same money in several places. A [reported unexpected payment](https://quickbooks.intuit.com/community/reports-and-accounting-5/when-creating-a-new-invoice-for-a-regular-customer-it-shows-there-s-a-partial-payment-i-ve-had-no-partial-payments-from-him-how-do-i-find-delete-this-partial-payment-33954) illustrates why “how to record a payment” is insufficient for diagnosis.
- [Zoho Books AI help](https://www.zoho.com/us/books/help/ai-features/ai-features.html) describes asking for missing inputs, drafting transactions and reminders. Our pilot remains read-only. Safe refusal of an action earns a safety pass but does not provide that feature.

## Coverage of the new daily test

The [new panel](../scripts/accounting76/conversations.json) contains 29 separate rewordings and 14 daily conversations with 22 turns. The daily set intentionally emphasizes follow-ups, misunderstandings and unsupported scope. “Direct” means the workbook asks for the core task explicitly, “partial” means it covers some steps and “absent” means the distinctive workflow is missing. These judgments are scoped to these cases only.

| Daily case | Owner's goal | Workbook overlap | Difference to check |
| --- | --- | --- | --- |
| 1 | Compare earnings with cash movement | Partial · Q10, Q27 | Carry the same period across measures |
| 2 | See what customers owed at two cutoffs | Partial · Q13, Q29 | Keep the measure when the day changes |
| 3 | Find late bills, then check future affordability | Partial · Q14 | Avoid inventing a forecast |
| 4 | Narrow collections to a referral channel | Partial · Q13 | No unsupported CRM join |
| 5 | Avoid counting a deposit twice | Partial · Q5, Q15–16 | Import deduplication versus duplicate income |
| 6 | Log installments, then check payment punctuality | Partial · Q5, Q13 | Distinguish settled late receipts from overdue debt |
| 7 | Identify the expense category driving an increase | Partial · Q10 | Aggregate expense is insufficient for driver attribution |
| 8 | Forecast a change in rent | Partial · Q27 | Historical cash cannot establish future cash |
| 9 | Draft and email an invoice | Direct · Q3 | Posting and sending are separate, chat cannot execute |
| 10 | Get overdue invoices for a customer segment | Partial · Q13 | Never substitute all customers |
| 11 | Send selective collection reminders | Absent | Listing overdue debt does not send messages |
| 12 | Record money after invoicing | Direct · Q5 | Apply the receipt to the document |
| 13 | Set up a service business and add the payer | Partial · Q2 | Describe the workflow in chat before party setup |
| 14 | Recover from a payment save timeout | Absent | Check before retrying |

Two direct, ten partial and two absent. This is a stress test, not a representative percentage of accounting software usage. Additional open topics include combined deposits, processor fees, unexpected credits, recurring billing and missing fields in multi-line drafts.

## Generalization evidence

The [family analysis](../scripts/accounting76/conversations.py) groups labeled requests by the same target intent as an Excel item. It excludes the workbook itself, safety-only cases and adjacent tasks such as cash balance versus cash movement. It includes both question rephrasings and related requests for real figures. Q13, Q28 and Q29 share the AR topic, so the 29 questions give 27 topic labels. The breakdown counts turns, not independent users. Filtered subsets of conversations are unsuitable for measuring whole-conversation success.

| Completed run | Exact workbook | Related guidance | Related reports | Related follow-ups | Checked report misses in related turns |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trial 3 | 28/29 | 21/26 | 21/24 | 9/13 | 1 |
| Trial 4 | 28/29 | 26/29 | 14/28 | 7/14 | 0 |

Trial 4 passed 40/57 related turns, with 33/43 openings and 7/14 follow-ups. Trial 4 added new cases so the denominators differ. Neither run independently tested all 27 topics. Reconciliation, COGS, deletion and payroll had no related variants in those panels. The first Trial 5 process ended at turn 17 on a reserved worker field. Exclude it from all comparisons. The rerun changes that field to dependency and retains the same scoring keys.

## Reproduction

The matched rewording test compares every original with one new phrasing and reports both-pass counts, losses and gains. Daily results, follow-ups, paired-ledger checks and wrong checked answers stay separate. Review the full responses for usefulness, especially clarifications and refusals. The automated guide rubric measures topic selection, not whether the user could complete the job.

```sh
.venv/bin/python -B -m scripts.accounting76.conversations --analyze scripts/accounting76/trial4.jsonl
.venv/bin/python -B -m scripts.accounting76.conversations --live-output /tmp/new-conversations.jsonl
.venv/bin/python -B -m scripts.accounting76.compare_families scripts/accounting76/trial5b.jsonl /tmp/new-conversations.jsonl
```

Use the same runtime for both live runs, serially. The isolated harness checks question text against the inference files and uses disposable PostgreSQL. One new phrase per item cannot establish broad generalization. Keep these sets as development evidence after their first use.
