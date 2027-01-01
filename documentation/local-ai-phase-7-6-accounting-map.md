# Phase 7.6 · Accounting question audit

The external workbook has 19 supported, five workaround and five unavailable labels. Those describe a development set, not the integrated product contract. The owner controls below refer to [Accounting](../operations_nerd/frontend_app/accounting.js), the [shared form builder](../operations_nerd/frontend_app/modules.js), [adapter](../operations_nerd/modules/accounting/adapter.py), [ledger](../operations_nerd/modules/accounting/ledger.py), [banking and budgets](../operations_nerd/modules/accounting/basics.py) and [report routes](../operations_nerd/umbrella/routes.py). The SQLite prototype is out of scope. Each answer is for the owner of an enabled USD business. Local help cannot submit commands.

| ID | Integrated surface | What to explain or check |
| --- | --- | --- |
| Q1 | Accounts | [Installation](../operations_nerd/modules/accounting/migrate.py) creates 13 accounts and General. Review existing codes. Capital designation is permanent. |
| Q2 | CRM and setup | Map existing customer and supplier records with names. Set due dates explicitly. No terms default. |
| Q3 | Invoices | Draft, review and post. Posting recognizes receivables and income on issue. No email or payment. |
| Q4 | Bills | Post expense or asset against AP. Purchase and payment are separate. |
| Q5 | Invoices | Record actual partial receipts with cash account, reference and date. Reject excess and pre-issue payments. |
| Q6 | Bills | Record an external payment. No bank transfer. |
| Q7 | Void workaround | No edit. Any payment blocks voiding. Choose reason and reversal date on or after posting. Linked costs reverse too. Inventory can block a bill void. |
| Q8 | Journal | Reverse an eligible entry once, swapping sides. A reversal can itself be reversed. No direct document or payment reversal. |
| Q9 | Unavailable | No journal deletion. Preserve history. |
| Q10 | Overview and local report | Overview profit is cumulative. Local P&L sums posted income and expense within inclusive dates. No fiscal calendar assumed. |
| Q11 | Overview and local report | Assets less liabilities equals equity plus cumulative profit. No assumed retained-earnings transfer. |
| Q12 | Overview and local report | Compare summed net debit and credit account balances. Equal totals cannot establish completeness. |
| Q13 | Overview and local report | Current aging screen shows invoice-level days. Local report groups by party, shows open and overdue amounts and oldest days, including partial payments. |
| Q14 | Overview and local report | Same for bills. The reminders query alone does not subtract payments or restore subsequent voids. |
| Q15 | Bank | Paste CSV (signed integer cents), OFX, QFX or QIF. Link optional. Duplicate import keys are skipped. Pending lines are not matched to existing payments automatically. No live feed. |
| Q16 | API, browser issue | Compare statement and cash on the end date. Completion with a difference posts to adjustment equity. Review discrepancies first. See form issue below. |
| Q17 | Journal and API | Link a manual inventory credit and COGS debit to an invoice. API can cost goods lines at given or pooled average posted bill cost. Avoid duplicate costs. Shipping proves neither cost nor payment. |
| Q18 | Funds | Track grant by restricted fund, distinguish available capacity from net assets. Temporary release only when allowed. No separate statement of activities control. |
| Q19 | Budgets and API | Create period and JSON lines in cents. API returns budget minus posted net debits. Comparison input has a rendering issue. |
| Q20 | Assets API, browser issue | Supply asset accounts, cost and service date. Post a specified depreciation amount on an explicit date. No calculated schedule. |
| Q21 | Calculation unavailable | Tax summary groups income and expense by category. No invoice taxes, rates, returns or category control in Accounts. |
| Q22 | Unavailable | USD only. No conversion or revaluation. |
| Q23 | Workaround | Whole quantities. Use smaller units only when the price is exact in cents, or one agreed total. |
| Q24 | Unavailable | No credit or refund workflow. A journal cannot clear a document or return funds. No void after partial payment. |
| Q25 | Unavailable | No period lock. Dated postings and reversals can change earlier statements. |
| Q26 | Unavailable | No payroll integration. Only reviewed manual summaries, never personal pay details. |
| Q27 | Local cash series | All cash-role accounts, including inactive balances. Opening, net change, ending and month ends. Six months means six completed calendar months. |
| Q28 | Local AR aging | Compare aggregate overdue amounts with oldest days by party. Keep current balances separate. No arbitrary top-N or named filter. |
| Q29 | Local control series | Reconstruct eight calendar month ends from journal dates. The existing subledger API returns a single control balance, not open invoices. A manual AR entry may change the control independently. |

## Existing browser issues found during review

The shared form builder already converts money fields to integer cents. The transforms for Start reconciliation, Add fixed asset, Record depreciation and Auto-approve pass those cents through the converter again, potentially multiplying amounts by 100. Do not submit those forms until fixed and tested. Budget comparison and Reports use field definitions where DOM inputs are expected. Verify by API before relying on those screens. No change to posting, existing forms or migrations is bundled with this read-only phase.

The [admin policy](../operations_nerd/modules/accounting/admin.py) checks installer-selected account IDs for rule suspension, reinstatement, cash mapping and policy changes. Business ownership alone grants no override. Local help neither tests nor grants administrator status. Domain-owner signoff is still open.
