'use strict';

BusinessModules.register('accounting', {
  roles: {
    customer: {label: 'Customers', names: ['client'], fields: {name: {label: 'Name', type: 'text'}, address: {label: 'Shipping address', type: 'text', optional: true}}},
    supplier: {label: 'Suppliers', names: ['vendor'], fields: {name: {label: 'Name', type: 'text'}, address: {label: 'Address', type: 'text', optional: true}}},
  },
  setupDescription: 'Accounting uses the existing customers and suppliers. Enabling it creates a USD prototype chart of accounts and a General fund. Bills, invoices, payments and journal entries are recorded only when you explicitly submit them. Cash and restricted-fund checks use intraday posting order (entry date, then entry id). Admin overrides use the host session actor_id, not request-body names.',
  renderWorkspace(ctx, w, h) {
    const {el, table, form, action, field, select, money, day, label, input, api} = h;
    function localHelp() {
      let context = null, generation = 0;
      const answer = el('div', {class: 'logistics-answer', role: 'status', 'aria-live': 'polite'});
      const question = el('textarea', {rows: 3, maxlength: 1000, required: true, 'aria-label': 'Local Accounting question',
        onkeydown: event => {
          if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            question.form.requestSubmit();
          }
        }});
      const submit = el('button', {type: 'submit', class: 'primary', text: 'Ask locally'});
      const examples = ['How do I set up the books?', 'Show profit for last month', 'Who owes us money today?']
        .map(text => el('button', {type: 'button', text, onclick: () => {
          question.value = text;
          question.focus();
        }}));
      function busy(value) {
        for (const node of [question, submit, ...examples]) node.disabled = value;
      }
      const reset = el('button', {type: 'button', text: 'Reset', onclick: () => {
        generation++;
        context = null;
        busy(false);
        h.fill(answer);
        question.value = '';
        question.focus();
      }});
      const labels = {report: 'Checked ledger report', guide: 'Accounting guide',
        clarify: 'More detail needed', refused: 'Read-only limit'};
      async function ask(event) {
        event.preventDefault();
        const text = question.value.trim();
        if (!text || submit.disabled || !question.isConnected || !ctx.isCurrent()) return;
        const turn = ++generation;
        const current = () => turn === generation && ctx.isCurrent() && question.isConnected;
        busy(true);
        h.fill(answer, el('p', {class: 'muted', text: 'Checking locally…'}));
        try {
          const result = await api('POST', h.path + '/local-ai', {question: text, context}, 45000);
          if (!current()) return;
          if (!Object.hasOwn(labels, result.kind) || result.checked !== (result.kind === 'report') ||
              typeof result.answer !== 'string' || !result.answer.trim() ||
              (result.context !== null && typeof result.context !== 'string')) throw new Error();
          context = result.context;
          question.value = '';
          h.fill(answer, el('p', {class: 'muted', text}), el('strong', {text: labels[result.kind]}),
            el('p', {text: result.answer}), context ? el('small', {text: 'Ask a follow-up or reset to start over.'}) : null);
        } catch {
          if (!current()) return;
          context = null;
          h.fill(answer, el('p', {class: 'warn', text: 'Local help is unavailable. Context cleared. Ask again with the full question.'}));
        } finally {
          if (current()) busy(false);
        }
      }
      return el('section', {class: 'logistics-card logistics-local-ai', 'aria-label': 'Accounting local help'},
        el('form', {onsubmit: ask, autocomplete: 'off'},
          el('h3', {text: 'Ask about your books'}),
          el('p', {text: 'Get setup help or check a USD report. This chat cannot post entries or move money.'}),
          el('label', {class: 'logistics-field'}, 'Your question', question),
          el('div', {class: 'logistics-actions'}, submit, reset), answer),
        el('aside', null, el('h4', {text: 'Try a question'}), ...examples,
          el('p', {class: 'muted', text: 'Check dates and scope before using a figure. Use YYYY-MM for a month or YYYY-MM-DD for a cutoff. Reset or leave this tab to clear the thread.'})));
    }
    const reportBase = ctx.business ? `/businesses/${ctx.business.id}/accounting/reports` : null;
    const accounts = w.accounts || [], active = accounts.filter(account => account.is_active !== false), funds = w.funds || [];
    const accountOptions = rows => rows.map(account => [account.id, account.code + ' · ' + account.name]);
    const fundOptions = rows => rows.map(fund => [fund.id, fund.code + ' · ' + fund.name]);
    const cash = active.filter(account => account.role === 'cash');
    const text = (name, value, optional) => field(name, 'text', {value, optional});
    const date = name => field(name, 'date', {value: day()});
    const amount = name => field(name, 'money');
    function block(def) {
      const control = input(def);
      return {control, node: el('label', {class: 'logistics-field'}, def.label + (def.optional ? ' (optional)' : ''), control)};
    }
    function documentForm(kind) {
      const invoice = kind === 'invoice', parties = invoice ? w.references?.customers || [] : w.references?.suppliers || [];
      const controls = {
        number: block(text(invoice ? 'Invoice number' : 'Bill number')),
        party_record_id: block(select(invoice ? 'Customer' : 'Supplier', parties.map(party => [party.record_id, party.name]))),
        issue_date: block(date('Issue date')), due_date: block(date('Due date')),
        fund_id: block(select('Fund', fundOptions(funds), true)),
      };
      const lineBox = el('div'), rows = [];
      function addLine() {
        const row = {fields: {
          description: block(text('Description')), quantity: block(field('Quantity', 'integer', {value: 1})),
          unit_price_minor: block(amount('Unit price')),
          account_id: block(select(invoice ? 'Income account' : 'Expense or asset account', accountOptions(active.filter(account => invoice ? account.account_type === 'income' : ['expense', 'asset'].includes(account.account_type))))),
        }};
        row.node = el('fieldset', {class: 'module-line'}, el('legend', {text: 'Line ' + (rows.length + 1)}),
          el('div', {class: 'logistics-form-grid'}, Object.values(row.fields).map(field => field.node)),
          el('button', {type: 'button', text: 'Remove line', onclick: () => { rows.splice(rows.indexOf(row), 1); row.node.remove(); }}));
        rows.push(row); lineBox.append(row.node);
      }
      addLine();
      return action(invoice ? 'Create draft invoice' : 'Create draft bill', 'create_' + kind, () => {
        if (!rows.length) throw new Error('Add at least one document line.');
        const body = {number: controls.number.control.value.trim(), party_record_id: Number(controls.party_record_id.control.value), issue_date: controls.issue_date.control.value,
          due_date: controls.due_date.control.value, currency: 'USD', lines: rows.map(row => ({description: row.fields.description.control.value.trim(), quantity: Number(row.fields.quantity.control.value),
            unit_price_minor: h.minor(row.fields.unit_price_minor.control.value), account_id: Number(row.fields.account_id.control.value)}))};
        if (controls.fund_id.control.value) body.fund_id = Number(controls.fund_id.control.value);
        return body;
      }, el('div', null, el('div', {class: 'logistics-form-grid'}, Object.values(controls).map(field => field.node)), lineBox,
        el('div', {class: 'logistics-actions'}, el('button', {type: 'button', text: 'Add line', onclick: addLine}))),
      'Amounts are in USD. Review and post the draft before recording an explicit payment.');
    }
    function documents(kind) {
      const invoice = kind === 'invoice', rows = invoice ? w.invoices || [] : w.bills || [];
      const options = docs => docs.map(document => [document.id, document.number + ' · ' + (document.party_name || '') + ' · ' + money(document.remaining_minor) + ' USD remaining']);
      return el('div', null,
        table(invoice ? 'Customer invoices' : 'Supplier bills', rows, [['Number', row => row.number], [invoice ? 'Customer' : 'Supplier', row => row.party_name], ['Total (USD)', row => money(row.total_minor)], ['Paid', row => money(row.paid_minor)], ['Remaining', row => money(row.remaining_minor)], ['Due', row => row.due_date], ['Status', row => label(row.status)]]),
        documentForm(kind),
        el('div', {class: 'logistics-grid'},
          form(invoice ? 'Post invoice' : 'Post bill', {document_id: select('Draft document', options(rows.filter(document => document.status === 'draft')))}, 'post_' + kind, null,
            'Posting creates the accounting entry. It does not record a payment.'),
          form(invoice ? 'Record customer payment' : 'Record supplier payment', {
            document_id: select(invoice ? 'Open invoice' : 'Open bill', options(rows.filter(document => document.status !== 'draft' && !['void', 'voided'].includes(document.status) && document.remaining_minor > 0))),
            amount_minor: amount('Payment amount'), cash_account_id: select('Cash account', accountOptions(cash)), payment_date: date('Payment date'), reference: text('Payment reference'),
          }, invoice ? 'record_invoice_payment' : 'record_bill_payment', null, 'Record money already received or paid through your bank or cash account. The journal and remaining document balance update together.'),
          form(invoice ? 'Void invoice' : 'Void bill', {document_id: select('Document', options(rows.filter(document => !['void', 'voided'].includes(document.status) && !document.paid_minor))), entry_date: date('Reversal date'), reason: text('Reason')}, 'void_' + kind)));
    }
    function journalForm() {
      const entryDate = block(date('Entry date')), memo = block(text('Memo')), list = el('div'), rows = [];
      const linked = block(select('Linked invoice (manual cost of goods only)', (w.invoices || []).map(i => [i.id, i.number]), true));
      function addLine() {
        const row = {account: block(select('Account', accountOptions(active))), fund: block(select('Fund', fundOptions(funds), true)),
          debit: block(field('Debit', 'money', {optional: true})), credit: block(field('Credit', 'money', {optional: true}))};
        row.node = el('fieldset', {class: 'module-line'}, el('legend', {text: 'Journal line ' + (rows.length + 1)}),
          el('div', {class: 'logistics-form-grid'}, row.account.node, row.fund.node, row.debit.node, row.credit.node),
          el('button', {type: 'button', text: 'Remove line', onclick: () => { rows.splice(rows.indexOf(row), 1); row.node.remove(); }}));
        rows.push(row); list.append(row.node);
      }
      addLine(); addLine();
      return action('Post journal entry', 'post_journal_entry', () => {
        if (rows.length < 2) throw new Error('A journal entry needs at least two lines.');
        const body = {entry_date: entryDate.control.value, memo: memo.control.value.trim(), currency: 'USD', lines: rows.map(row => {
          const line = {account_id: Number(row.account.control.value), debit_minor: row.debit.control.value ? h.minor(row.debit.control.value) : 0, credit_minor: row.credit.control.value ? h.minor(row.credit.control.value) : 0};
          if (row.fund.control.value) line.fund_id = Number(row.fund.control.value); return line;
        })};
        if (linked.control.value) body.invoice_id = Number(linked.control.value);
        return body;
      }, el('div', null, el('div', {class: 'logistics-form-grid'}, entryDate.node, memo.node, linked.node), list,
        el('div', {class: 'logistics-actions'}, el('button', {type: 'button', text: 'Add journal line', onclick: addLine}))), 'Enter balanced debits and credits. Each fund must balance independently.');
    }
    const journal = () => el('div', null,
      table('Posted journal', w.journal || [], [['Entry', row => row.id], ['Date', row => row.entry_date], ['Memo', row => row.memo], ['Source', row => label(row.source)], ['Amount (USD)', row => money(row.total_minor)], ['Lines', row => row.lines?.length]]),
      journalForm(), form('Reverse journal entry', {entry_id: select('Entry', (w.journal || []).map(entry => [entry.id, '#' + entry.id + ' · ' + entry.memo])), entry_date: date('Reversal date'), reason: text('Reason')}, 'reverse_entry'));
    const fundView = () => el('div', null,
      table('Funds', funds, [['Code', fund => fund.code], ['Fund', fund => fund.name], ['Restriction', fund => label(fund.restriction_type)], ['Available (USD)', fund => fund.available_minor === null ? 'General fund' : money(fund.available_minor)], ['Net assets (USD)', fund => money(fund.net_assets_minor)]]),
      el('div', {class: 'logistics-grid'},
        form('Create restricted fund', {code: text('Fund code'), name: text('Fund name'), restriction_type: select('Restriction', [['temporarily_restricted', 'Temporary restriction'], ['permanently_restricted', 'Permanent restriction']]), purpose: text('Purpose', '', true)}, 'create_fund'),
        form('Record grant receipt', {fund_id: select('Fund', fundOptions(funds.filter(fund => fund.restriction_type !== 'unrestricted'))), amount_minor: amount('Grant amount'),
          cash_account_id: select('Cash account', accountOptions(cash)), revenue_account_id: select('Grant revenue account', accountOptions(active.filter(account => account.account_type === 'income'))), entry_date: date('Receipt date'), memo: text('Memo')}, 'grant_receipt'),
        form('Release restricted funds', {fund_id: select('Temporary fund', fundOptions(funds.filter(fund => fund.restriction_type === 'temporarily_restricted'))), amount_minor: amount('Release amount'), entry_date: date('Release date'), memo: text('Memo')}, 'release_fund', null,
          'Release temporary restrictions when their conditions are satisfied. Permanent funds remain restricted.')));
    const accountView = () => el('div', null,
      table('Chart of accounts', accounts, [['Code', account => account.code], ['Account', account => account.name], ['Type', account => label(account.account_type)], ['Role', account => label(account.role)], ['Capital', account => account.is_capital ? 'Yes' : 'No'], ['Balance (USD)', account => money(account.balance_minor)], ['Active', account => account.is_active ? 'Yes' : 'No']]),
      el('div', {class: 'logistics-grid'},
        form('Create account', {code: text('Account code'), name: text('Account name'), account_type: select('Type', ['asset', 'liability', 'equity', 'income', 'expense'].map(type => [type, label(type)])),
          is_capital: select('Capital asset account', [['true', 'Yes'], ['false', 'No']]), role: text('Account role', '', true)}, 'create_account', payload => ({...payload, is_capital: payload.is_capital === 'true'}),
          'Designate capital accounts before their first posting so restricted-fund spending can be tracked consistently.'),
        form('Update account', {account_id: select('Account', accountOptions(accounts)), name: text('New account name', '', true), is_active: select('Active', [['true', 'Yes'], ['false', 'No']], true)}, 'update_account', payload => {
          if (payload.is_active !== undefined) payload.is_active = payload.is_active === 'true'; return payload;
        })));
    const paymentTiming = () => {
      const timing = w.payment_timeliness;
      if (!timing) return null;
      return el('section', {class: 'logistics-card'}, el('h3', {text: 'Customer payment timing'}),
        el('p', {class: 'muted', text: money(timing.on_time_paid_minor) + ' USD received on time out of ' + money(timing.eligible_paid_minor) + ' USD received with comparable dates. ' + money(timing.late_paid_minor) + ' USD received late; ' + money(timing.unknown_date_paid_minor) + ' USD has unknown dates.'}),
        el('p', {class: 'muted', text: 'Overdue unpaid invoices: ' + money(timing.overdue_unpaid_minor) + ' USD. Unpaid invoices are reported separately from the timing of payments already received.'}),
        table('Recorded customer payments', timing.rows || [], [['Invoice', row => row.number], ['Customer', row => row.party_name], ['Due', row => row.due_date], ['Paid', row => row.payment_date], ['Amount (USD)', row => money(row.amount_minor)], ['Timing', row => row.on_time === true ? 'On time' : row.on_time === false ? 'Late' : 'Unknown']]),
        table('Customer payment summary', timing.customers || [], [['Customer', row => row.party_name], ['Paid (USD)', row => money(row.paid_minor)], ['On time', row => money(row.on_time_paid_minor)], ['Late', row => money(row.late_paid_minor)], ['Known-date paid amount', row => money(row.eligible_paid_minor)], ['Overdue unpaid', row => money(row.overdue_unpaid_minor)]]));
    };
    const overview = () => el('div', null,
      el('div', {class: 'row logistics-actions'}, [['Assets', w.balance_sheet?.assets_minor], ['Liabilities', w.balance_sheet?.liabilities_minor], ['Net assets', w.balance_sheet?.net_assets_minor], ['Profit', w.income_statement?.profit_minor]].map(([name, amount]) =>
        el('div', {class: 'logistics-stat'}, el('strong', {text: money(amount)}), name + ' · USD'))),
      table('Trial balance', w.trial_balance?.accounts || [], [['Account', row => row.code + ' · ' + row.name], ['Debit (USD)', row => money(row.trial_debit_minor ?? Math.max(0, (row.debit_minor || 0) - (row.credit_minor || 0)))], ['Credit (USD)', row => money(row.trial_credit_minor ?? Math.max(0, (row.credit_minor || 0) - (row.debit_minor || 0)))]]),
      el('p', {class: 'muted', text: 'Trial balance totals: ' + money(w.trial_balance?.total_debits_minor) + ' USD debit; ' + money(w.trial_balance?.total_credits_minor) + ' USD credit.'}),
      table('Receivables aging', w.ar_aging?.rows || [], [['Invoice', row => row.number], ['Customer', row => row.party_name], ['Due', row => row.due_date], ['Remaining (USD)', row => money(row.remaining_minor)], ['Days overdue', row => row.days_overdue]]),
      table('Payables aging', w.ap_aging?.rows || [], [['Bill', row => row.number], ['Supplier', row => row.party_name], ['Due', row => row.due_date], ['Remaining (USD)', row => money(row.remaining_minor)], ['Days overdue', row => row.days_overdue]]));
    const rules = () => el('div', null,
      table('Cash rules', w.constraint_rules || [], [['Rule', r => r.name], ['Enforced', r => r.enforced ? 'Yes' : 'Suspended'], ['Description', r => r.description]]),
      table('Constraint audit log', w.constraint_events || [], [['Rule', r => r.rule_name], ['Action', r => label(r.action)], ['Reason', r => r.reason], ['When', r => r.created_at]]),
      el('div', {class: 'logistics-grid'},
        form('Suspend rule (admin)', {rule_name: select('Rule', (w.constraint_rules || []).map(r => [r.name, r.name])), reason: text('Reason')}, 'suspend_constraint'),
        form('Reinstate rule (admin)', {rule_name: select('Rule', (w.constraint_rules || []).map(r => [r.name, r.name])), reason: text('Reason')}, 'reinstate_constraint')),
      form('Map cash account to fund (admin)', {account_id: select('Cash account', accountOptions(cash)), fund_id: select('Fund', fundOptions(funds))}, 'map_cash_account'));
    const pendingImports = w.bank_import_lines || [];
    const bank = () => el('div', null,
      table('Bank/card links', w.bank_links || [], [['Name', r => r.display_name], ['Kind', r => r.link_kind], ['Account', r => r.ledger_account_id]]),
      form('Create bank link', {display_name: text('Display name'), link_kind: select('Kind', [['bank', 'Bank'], ['card', 'Card']]),
        ledger_account_id: select('Ledger account', accountOptions(active)), fund_id: select('Fund', fundOptions(funds), true)}, 'create_bank_link'),
      form('Import bank file', {cash_account_id: select('Cash account', accountOptions(cash)), imported_on: date('Imported on'),
        format: select('Format', [['csv', 'CSV'], ['ofx', 'OFX'], ['qfx', 'QFX'], ['qif', 'QIF']]), file_text: field('File contents', 'textarea')}, 'import_bank_file'),
      table('Pending import lines', pendingImports, [['Line', r => r.id], ['Date', r => r.transaction_date], ['Amount (USD)', r => money(r.amount_minor)], ['Description', r => r.description]]),
      form('Post import line', {line_id: select('Pending line', pendingImports.map(line => [line.id, line.id + ' · ' + line.description])), expense_account_id: select('Offset account', accountOptions(active.filter(a => ['expense', 'income'].includes(a.account_type)))), fund_id: select('Fund', fundOptions(funds), true)}, 'post_bank_import_line'),
      el('div', {class: 'logistics-grid'},
        form('Start reconciliation', {cash_account_id: select('Cash account', accountOptions(cash)), statement_end_date: date('Statement end'),
          statement_ending_balance_minor: amount('Statement ending balance (USD)')}, 'start_bank_reconciliation', body => ({...body, statement_ending_balance_minor: h.minor(body.statement_ending_balance_minor)})),
        form('Complete reconciliation', {reconciliation_id: field('Open reconciliation id', 'integer'), adjustment_equity_account_id: select('Adjustment equity', accountOptions(active.filter(a => a.account_type === 'equity')), true), fund_id: select('Fund', fundOptions(funds), true)}, 'complete_bank_reconciliation')));
    const budgets = () => {
      const versusBox = el('div'), errorBox = el('div', {role: 'alert'});
      const runVs = async budgetId => {
        if (!reportBase || !budgetId) return;
        try {
          const vs = await api('GET', `${reportBase}/budgets/${budgetId}/vs-actual`);
          versusBox.replaceChildren(table('Budget vs actual', vs.lines || [], [['Account', row => row.account_id], ['Budget (USD)', row => money(row.amount_minor)], ['Actual (USD)', row => money(row.actual_minor)], ['Variance (USD)', row => money(row.variance_minor)]]));
        } catch (error) { versusBox.replaceChildren(el('div', {class: 'error', text: error.message})); }
      };
      return el('div', null,
        table('Budget periods', w.budgets || [], [['Name', r => r.name], ['Start', r => r.start_date], ['End', r => r.end_date], ['Id', r => r.id]]),
        form('Create budget period', {name: text('Name'), start_date: date('Start'), end_date: date('End'),
          lines: text('Lines JSON', '[{"account_id":0,"amount_minor":0}]', true)}, 'create_budget', body => {
          const parsed = JSON.parse(body.lines || '[]');
          return {...body, lines: parsed};
        }, 'Provide lines as JSON array with account_id and amount_minor.'),
        el('div', {class: 'logistics-card'}, el('h3', {text: 'Budget vs actual'}),
          el('label', {class: 'logistics-field'}, 'Budget id',
            (() => { const control = field('Budget id', 'integer'); control.onchange = () => runVs(Number(control.value)); return control; })()),
          errorBox, versusBox));
    };
    const policy = w.auto_approve_policy || {bill_payment_threshold_minor: 0, invoice_payment_threshold_minor: 0};
    const autoApprove = () => el('div', null,
      el('p', {class: 'muted', text: 'Bill threshold: ' + money(policy.bill_payment_threshold_minor) + ' USD · Invoice threshold: ' + money(policy.invoice_payment_threshold_minor) + ' USD'}),
      form('Set auto-approve policy (admin)', {bill_payment_threshold_minor: amount('Bill payment threshold'), invoice_payment_threshold_minor: amount('Invoice payment threshold')}, 'set_auto_approve_policy', body => ({
        bill_payment_threshold_minor: h.minor(body.bill_payment_threshold_minor), invoice_payment_threshold_minor: h.minor(body.invoice_payment_threshold_minor)})),
      el('div', {class: 'logistics-grid'},
        form('Auto-record bill payment', {document_id: select('Open bill', (w.bills || []).filter(b => b.remaining_minor > 0).map(b => [b.id, b.number])), amount_minor: amount('Amount'), cash_account_id: select('Cash', accountOptions(cash)), payment_date: date('Payment date'), reference: text('Reference', '', true)}, 'auto_record_bill_payment', body => ({...body, amount_minor: h.minor(body.amount_minor)})),
        form('Auto-record invoice payment', {document_id: select('Open invoice', (w.invoices || []).filter(i => i.remaining_minor > 0).map(i => [i.id, i.number])), amount_minor: amount('Amount'), cash_account_id: select('Cash', accountOptions(cash)), payment_date: date('Payment date'), reference: text('Reference', '', true)}, 'auto_record_invoice_payment', body => ({...body, amount_minor: h.minor(body.amount_minor)}))));
    const assets = () => el('div', null,
      table('Fixed assets', w.fixed_assets || [], [['Name', r => r.name], ['Cost (USD)', r => money(r.cost_minor)], ['In service', r => r.in_service_date]]),
      form('Add fixed asset', {name: text('Name'), asset_account_id: select('Asset account', accountOptions(active)), accumulated_depreciation_account_id: select('Accumulated depreciation', accountOptions(active)),
        depreciation_expense_account_id: select('Depreciation expense', accountOptions(active.filter(a => a.account_type === 'expense'))), cost_minor: amount('Cost'), in_service_date: date('In service'), fund_id: select('Fund', fundOptions(funds), true)}, 'add_fixed_asset', body => ({...body, cost_minor: h.minor(body.cost_minor)})),
      form('Record depreciation', {fixed_asset_id: select('Asset', (w.fixed_assets || []).map(a => [a.id, a.name])), entry_date: date('Entry date'), amount_minor: amount('Amount')}, 'record_depreciation', body => ({...body, amount_minor: h.minor(body.amount_minor)})));
    const reports = () => {
      const box = el('div'), err = el('div', {role: 'alert'});
      const from = field('From', 'date', {value: day().slice(0, 8) + '01'}), to = field('To', 'date', {value: day()}), asOf = field('As of', 'date', {value: day()});
      async function load(kind) {
        if (!reportBase) return;
        try {
          let data;
          if (kind === 'reminders') data = await api('GET', `${reportBase}/payment-reminders?as_of=${encodeURIComponent(asOf.value)}`);
          else if (kind === 'ar') data = await api('GET', `${reportBase}/subledger/ar?as_of=${encodeURIComponent(asOf.value)}`);
          else if (kind === 'ap') data = await api('GET', `${reportBase}/subledger/ap?as_of=${encodeURIComponent(asOf.value)}`);
          else data = await api('GET', `${reportBase}/${kind}?from_date=${encodeURIComponent(from.value)}&to_date=${encodeURIComponent(to.value)}`);
          const render = kind === 'cash-flow' ? () => el('p', {text: 'Net cash ' + money(data.net_cash_minor) + ' USD · Ending cash ' + money(data.ending_cash_minor) + ' USD'})
            : kind === 'expenses' ? () => table('Expenses', data.lines || [], [['Account', r => r.code + ' · ' + r.name], ['Amount (USD)', r => money(r.amount_minor)]])
            : kind === 'tax-summary' ? () => table('Tax summary', data.categories || [], [['Category', r => label(r.tax_category)], ['Amount (USD)', r => money(r.amount_minor)]])
            : kind === 'reminders' ? () => el('div', null, table('Overdue invoices', data.overdue_invoices || [], [['Number', r => r.number], ['Due', r => r.due_date]]), table('Overdue bills', data.overdue_bills || [], [['Number', r => r.number], ['Due', r => r.due_date]]))
            : () => el('p', {text: 'Control balance ' + money(data.control_balance_minor) + ' USD as of ' + data.as_of});
          box.replaceChildren(render());
        } catch (error) { box.replaceChildren(el('div', {class: 'error', text: error.message})); }
      }
      return el('div', null,
        el('div', {class: 'logistics-form-grid'},
          el('label', {class: 'logistics-field'}, 'From', from),
          el('label', {class: 'logistics-field'}, 'To', to),
          el('label', {class: 'logistics-field'}, 'As of (reminders / subledgers)', asOf)),
        el('div', {class: 'logistics-actions'},
          ...[['Cash flow', 'cash-flow'], ['Expenses', 'expenses'], ['Tax summary', 'tax-summary'], ['Reminders', 'reminders'], ['AR subledger', 'ar'], ['AP subledger', 'ap']]
            .map(([name, key]) => el('button', {type: 'button', text: name, onclick: () => load(key)}))),
        err, box);
    };
    return el('div', null, el('p', {class: 'muted', text: 'USD bookkeeping for invoices, bills, journal entries and restricted funds. Payments record completed bank or cash movements.'}),
      h.tabs(['Overview', 'Invoices', 'Bills', 'Journal', 'Funds', 'Accounts', 'Cash rules', 'Bank', 'Budgets', 'Assets', 'Auto-approve', 'Reports', ...(ctx.accountingAI ? ['Local AI'] : [])],
        tab => tab === 'Local AI' ? localHelp() : tab === 'Overview' ? el('div', null, overview(), paymentTiming())
          : tab === 'Invoices' ? documents('invoice') : tab === 'Bills' ? documents('bill')
          : tab === 'Journal' ? journal() : tab === 'Funds' ? fundView() : tab === 'Accounts' ? accountView()
          : tab === 'Cash rules' ? rules() : tab === 'Bank' ? bank() : tab === 'Budgets' ? budgets()
          : tab === 'Assets' ? assets() : tab === 'Auto-approve' ? autoApprove() : reports()),
      w.limitations?.length ? el('details', {class: 'logistics-settings'}, el('summary', {text: 'Accounting coverage'}), el('ul', null, w.limitations.map(text => el('li', {text})))) : null);
  },
});
