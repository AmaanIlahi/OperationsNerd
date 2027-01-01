"""Integrated Accounting workflows. Only topic descriptions go to the classifier."""
from umbrella.crm_guide import GUIDES as CRM

GUIDES = {
    'business_setup': CRM['business_setup'],
    'proposal_review': CRM['proposal_review'],
    'setup': (
        'set up accounting, connect existing client and vendor lists, map party fields',
        'Start in CRM. Check that you have customer and supplier record types with name fields. '
        'Ask Assistant for missing types or fields and review the proposal yourself. In Accounting, '
        'map the two record types and their names, check optional addresses, then Review Accounting setup. '
        'Only the owner should approve and enable it. Review the starter USD accounts and General fund before posting.'),
    'chart': (
        'chart of accounts, add, rename or deactivate a ledger account',
        'Accounting starts with a USD chart and General fund. In Accounts, check existing codes first. '
        'Use Create account with a unique code, name and type (asset, liability, equity, income or expense). '
        'Choose capital only for a capital asset. Leave Role blank unless a specific system role is required. '
        'Type, code, role and capital designation are permanent. Update account changes the name or active status.'),
    'opening': (
        'starting balances and switching from existing books',
        'Agree on a cutover date and reconcile the old trial balance and bank statements first. '
        'Check Accounts and Journal for balances already recorded. There is no opening balance wizard. '
        'Have your bookkeeper review a balanced USD opening entry per fund and the separate open invoices and bills. '
        'A control account journal alone creates no open documents. Avoid duplicating imported history or open balances.'),
    'party': (
        'create individual customers or vendors, missing party in picker, due dates and terms',
        'Add the customer or supplier in its mapped CRM record type with a nonblank name and all required fields. '
        'Reopen Accounting and select the party in Invoices or Bills. Set the issue and due dates explicitly. '
        'There is no automatic terms calculation. The due date cannot precede issue. Posted names are snapshots.'),
    'invoice': (
        'create, post, send or email sales invoices, accounting effect of posting versus collection',
        'In Invoices, choose the customer, number, issue and due dates, and fund if needed. Add lines with '
        'description, whole quantity, USD unit price and income account. Create draft invoice, review, then Post invoice. '
        'Posting debits receivables and credits income on the issue date. It neither sends an email nor records payment. '
        'Deliver the invoice separately and record actual receipts against it.'),
    'bill': (
        'enter or post a vendor invoice, supplier bill, unpaid purchase on credit',
        'In Bills, select the supplier, number, issue and due dates. Add each line with description, whole quantity, '
        'USD unit price and expense or asset account (Inventory for stock). Create draft bill and review before Post bill. '
        'Posting debits those accounts and credits payables on the issue date. Record any payment separately.'),
    'receipt': (
        'receive money from customers, partial invoice settlement, instalments or overpayment',
        'In Invoices → Record customer payment, select the posted open invoice. Enter only the amount received, '
        'receiving cash account, payment date and reference. Check Paid and Remaining after each receipt. '
        'Partial payments leave it open until fully paid. Payments before issue or above the remaining amount are refused. '
        'This records a receipt only. It does not collect money.'),
    'payment': (
        'paying suppliers, recording a bill payment or settling vendor debt',
        'Once paid outside the app, use Bills → Record supplier payment. Select the posted open bill, amount paid, '
        'cash account used, date and reference. Check Remaining afterward. Do not exceed the open balance or predate issue. '
        'This records payment only. It never initiates a bank transfer.'),
    'shipping': (
        'shipment, delivery, receiving or order status as proof of accounting or payment',
        'Logistics events do not post invoices, bills, costs or payments here. Confirm the source document and '
        'check Accounting first. Only record an actual receipt or payment with independent bank or cash evidence.'),
    'void': (
        'edit, correct or void an invoice or bill, including a paid document',
        'Invoices and bills cannot be edited in place. Any recorded payment, even partial, blocks voiding. '
        'For a paid document stop and ask your bookkeeper. Otherwise check the original, then use Void invoice or '
        'Void bill with a reason and reversal date. A posted entry reverses on that date, no earlier than issue. '
        'Check linked costs and stock before entering a replacement. Voiding a draft has no posting.'),
    'journal': (
        'create a manual journal, debit and credit rules',
        'In Journal, review existing entries, then enter a date, memo and at least two lines. Select accounts and funds. '
        'Use one side per line. USD debits and credits must balance within each fund. '
        'Review before posting. Use the document payment controls for settling invoices and bills.'),
    'reverse': (
        'check or reverse a mistaken manual journal entry or reversal',
        'Check Posted journal in Journal for the original and any reversal, including date and memo. '
        'Confirm the entry ID before Reverse journal entry. Supply a reason and date on or after the original. '
        'It swaps debits and credits once per entry. Correct a reversal by reversing that reversal. '
        'Do not reverse document or payment entries directly.'),
    'delete': (
        'delete or erase documents, accounting history or entries',
        'There is no deletion of ledger history. Review the original first. Void only unpaid invoices or bills '
        'with a reason and date, or reverse an eligible manual journal once. A payment blocks voiding.'),
    'profit': (
        'profit and loss, P&L, earnings after expenses, income statement',
        'Overview shows cumulative Profit through today. For a month, ask local help for profit with YYYY-MM. '
        'Posted income less posted expenses uses inclusive entry dates, including dated reversals. '
        'It differs from cash received less cash paid. There is no monthly P&L picker in Overview.'),
    'income': ('total posted income or revenue',
               'Income uses posted credits less debits to income accounts, including grant revenue. Ask for a calendar month.'),
    'expense': ('posted expense totals, expenses report',
                'Expenses use debits less credits on expense accounts. Bank withdrawals may also pay liabilities or buy assets.'),
    'balance': (
        'balance sheet, assets, liabilities and net assets',
        'Accounting → Overview shows assets, liabilities and net assets through today. '
        'Net assets equal assets less liabilities. Compare with equity plus cumulative profit. '
        'Use local help with an explicit as-of date for earlier totals.'),
    'trial': (
        'trial balance, checking if books balance, equal debits and credits',
        'Open Overview → Trial balance and compare the debit and credit totals below the accounts. '
        'These are net account balances. Equality alone cannot detect missing or misclassified entries.'),
    'ar': (
        'receivables, customer debt, open invoices, overdue collection ranking and aging',
        'Overview → Receivables aging lists open invoice amounts, due dates and days overdue. '
        'Customer payment timing separates late receipts from overdue unpaid amounts. '
        'Compare overdue balances and oldest unpaid due dates separately. The AR subledger API gives a control balance only.'),
    'ap': (
        'payables, outstanding supplier bills and overdue vendor debt',
        'Overview → Payables aging lists remaining amounts and days overdue for open bills. '
        'Check Bills for payments. The AP subledger API gives the control balance only. '
        'Reminders alone do not prove an amount remains unpaid.'),
    'timing': (
        'historical payment punctuality or late receipts already paid',
        'In Overview → Customer payment timing compare the dated amounts received on time and late. '
        'It uses payment date against due date. Unknown dates and overdue unpaid amounts are separate.'),
    'cash': ('combined cash or bank balance at a point in time',
             'Accounts shows ledger balances. Only accounts with the cash role contribute to combined cash. '
             'This is recorded cash, not a live bank balance.'),
    'flow': ('change in cash over a period, net cash flow, monthly cash trend',
             'Cash flow covers all cash-role accounts. Opening cash plus net posted movement equals ending cash. '
             'Ask local help for a period or the last several completed months. No live bank feed is included.'),
    'import_bank': (
        'bank or card link, live feed, upload statement, file formats and duplicate imports',
        'In Bank you can create a bank or card link. For Import bank file select the cash account, import date and '
        'format and paste CSV, OFX, QFX or QIF contents. For CSV use date, amount_cents (signed integer) and description. '
        'Duplicate import keys are skipped. Check Pending import lines against existing entries before posting. '
        'There is no live feed or automatic matching to recorded payments.'),
    'duplicate': (
        'bank deposit or withdrawal already posted as a payment, double counting',
        'Do not post the imported line again as income or expense. Compare the bank date, amount and reference '
        'with the invoice or bill payment and Journal. Import deduplication does not match manual payments. '
        'Leave unresolved lines pending for review.'),
    'reconcile': (
        'reconciling bank statements, differences and adjustments',
        'Bank reconciliation compares one cash account to the statement ending balance on its end date. '
        'Review missing entries, duplicates and timing first. Completion with a difference requires an equity '
        'adjustment account and posts the difference. Stop before submitting. The current Start reconciliation '
        'form can convert the amount to cents twice. Have the amount and reconciliation ID verified outside this form.'),
    'cogs': (
        'cost of goods sold for inventory sales, average cost or linking a cost journal',
        'Check the posted invoice and existing cost entries first. In Journal, use Linked invoice for manual cost of goods, '
        'debit Cost of goods sold and credit Inventory for the reviewed cost. Never record it twice. '
        'The API also supports explicit unit costs or an average across posted non-void inventory bill lines, '
        'not per SKU. Logistics shipments do not post costs automatically.'),
    'fund': (
        'restricted funds, grants, spending capacity, temporary or permanent releases',
        'In Funds create a restricted fund with code, name, restriction and purpose. Record grant receipt against that '
        'fund with cash and income accounts, amount, date and memo. Check Available separately from Net assets. '
        'Release only eligible temporary restrictions when conditions are met. Permanent funds cannot be released.'),
    'budget': (
        'budgets and actual spending, plan variance',
        'Budgets → Create budget period takes a name, dates and Lines JSON with account_id, amount_minor in USD cents '
        'and optional fund_id. Variance is budget minus posted net debits on each line during those dates. '
        'The comparison is available by budget ID via the report API. The current browser comparison input is incomplete.'),
    'depreciation': (
        'equipment, fixed assets and depreciation',
        'Assets supports adding an asset with cost, in-service date, asset, accumulated depreciation and expense accounts. '
        'Record depreciation posts a dated amount you provide. It does not choose a schedule. '
        'Stop before submitting either form. Both can convert amounts to cents twice in this build.'),
    'tax': (
        'tax rates, tax category summary, sales tax, GST, VAT or filing',
        'There is no automatic tax calculation, invoice tax line, rate setup or return filing. '
        'The tax summary API groups posted income and expenses by account tax category. It does not compute tax due. '
        'The Accounts form has no tax category editor.'),
    'currency': ('currency support, exchange, foreign invoicing or revaluation',
                 'Only USD documents and entries are supported. Foreign currency, conversion and revaluation are unavailable.'),
    'units': ('fractional line quantities or hours',
              'Quantities must be positive whole numbers. Use smaller whole units such as minutes with an exact '
              'USD cent price, or one clearly described line at the agreed total. Verify the extended amount.'),
    'credit': ('credit memo, credit note, return, chargeback or refund',
               'There are no credit note or refund documents. A paid or partly paid document cannot be voided. '
               'A journal alone does not settle a document or refund money. Have your bookkeeper review the correction.'),
    'close': ('period lock, financial year close, backdating',
              'There is no period lock or fiscal close. Valid backdated entries can change earlier reports. '
              'Keep a reviewed copy and recheck affected periods. Give explicit dates for a fiscal period.'),
    'payroll': ('payroll integration and wage posting capability',
                'There is no payroll calculation or automatic posting. A reviewed, balanced summary can be entered '
                'manually in Journal. Keep individual pay details out of chat.'),
    'admin': ('cash rules, policy overrides, administrator permissions and auto-approval',
              'Cash rules, cash-to-fund mapping and Auto-approve policy changes require an Accounting administrator. '
              'Ownership alone is insufficient. Review the audit log and resolve posting errors with the administrator. '
              'Auto-record still requires a submission and does not move money. Avoid the current Auto-approve forms '
              'because amounts can be converted to cents twice.'),
}
