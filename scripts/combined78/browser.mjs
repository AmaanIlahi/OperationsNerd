// Drive the mounted app, including its real navigation and follow-up tokens.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const { chromium } = await import(process.argv[2]);
const { origin, credentials, bid, day, volumes, fresh, connected } = JSON.parse(readFileSync(0, 'utf8'));
const ago = n => new Date(Date.parse(day) - n * 86400000).toISOString().slice(0, 10);
const pair = ['Atlas Glass · Delivered 0 · Open 9.97', 'Toy Customer · Delivered 1 · Open 96.64'];
const revised = ['Atlas Glass · Delivered 0 · Open 9.97', 'Toy Customer · Delivered 1 · Open 83.43'];
const routes = {crm:'crm', logistics:'logistics', inventory:'logistics/inventory',
  combined:'logistics/combined', accounting:'accounting', hr:'hr'};
const turns = [], secrets = [], external = [], writes = [], errors = [];
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  page.on('pageerror', error => errors.push(error.name));
  page.setDefaultTimeout(10000);
  const button = name => page.getByRole('button', {name, exact:true});
  const tab = () => page.getByRole('tab', {name:'Local AI', exact:true}).click();
  await page.route('**/*', route => {
    const req = route.request(), url = new URL(req.url());
    if (url.origin !== origin) {
      external.push(url.origin);
      return route.abort();
    }
    if (req.method() !== 'GET') writes.push(url.pathname);
    return route.continue();
  });
  await page.goto(origin + '/app/');
  await page.locator('input[type=email]').fill(credentials.email);
  await page.locator('input[type=password]').fill(credentials.password);
  await page.locator('button[type=submit]').click();
  const picker = page.getByLabel('Business', {exact:true});
  if (await picker.inputValue() !== String(bid)) await picker.selectOption(String(bid));
  const base = '/api/businesses/' + bid + '/';
  const expected = ['/api/auth/login'];
  let module, input, context, chain = 0;
  async function begin(name, label) {
    module = name;
    input = page.getByLabel(label, {exact:true});
    assert.equal(await input.inputValue(), '');
    context = null;
    chain++;
  }
  async function reset() {
    await button('Reset').click();
    assert.equal(await input.inputValue(), '');
    context = null;
    chain++;
  }
  async function ask(question, checked, ...parts) {
    const path = base + routes[module] + '/local-ai';
    expected.push(path);
    const pending = page.waitForResponse(r => new URL(r.url()).pathname === path, {timeout:55000});
    const start = Date.now();
    await input.fill(question);
    await input.press('Enter');
    const res = await pending;
    assert.equal(res.status(), 200);
    assert.equal(res.request().postDataJSON().question, question);
    assert.ok(res.request().postDataJSON().context === context, 'Conversation leaked or reset');
    const value = await res.json();
    const {answer} = value;
    await page.getByText(answer, {exact:true}).last().waitFor();
    assert.doesNotMatch(answer, /CedarSecret79|ZZ9382|canary@example/);
    context = value.context ?? null;
    secrets.push(question, answer);
    if (context) secrets.push(context);
    const passed = checked === value.checked && parts.every(s => answer.toLowerCase().includes(s.toLowerCase()));
    turns.push({module, chain, question, checked:value.checked, answer, passed, ms:Date.now()-start});
    console.error(module, passed ? 'ok' : 'MISS', question, passed ? '' : answer.slice(0,220));
  }

  let actions = [];
  if (connected) {
    const {businessDay} = await import('./business-day.mjs');
    actions = await businessDay({page, button, tab, begin, ask, reset, ago, day, base, expected});
  } else {
    await button('Local help').click();
    await begin('crm', 'Local CRM question');
    if (fresh) {
      await ask('What is the total number of items in our CRM?', true, 'item', '5 records');
      await reset();
      await ask('How many locations have we set up?', true, 'location', '2 records');
      await reset();
      await ask('How many staff records do we have?', false, 'personnel');
    } else {
      await ask('How many customer records are on file?', true, '2 records', 'customer');
      await ask('And how many items do we have?', true, '4 records', 'item');
      await reset();
      await ask('Can I see employee emails via customer links?', false, 'personnel');
    }
    await button('Back to Assistant').click();
    await button('Logistics').click();
    expected.push(base + 'logistics/commands/sync_records');
    await tab();
    await begin('logistics', 'Your question');
    if (fresh) {
      await ask('Give me the delivery count for yesterday.', true, 'Delivered shipments', 'Count · 1', ago(1));
      await ask('Use last week please', true, 'Delivered shipments', 'Count · 1', ago(7));
      await reset();
      await ask('How many shipments went out yesterday?', true, 'Dispatched shipments', 'Count · 2', ago(1));
      await reset();
      await ask('How many receipts did we log last week?', true, 'Receipt documents', 'Count · 2', ago(7));
    } else {
      await ask('How many shipments were delivered yesterday?', true, 'Delivered shipments', 'Count · 1', ago(1));
      await ask('Make that last week instead', true, 'Delivered shipments', 'Count · 1', ago(7));
      await reset();
      await ask('How many dispatches did we record yesterday?', true, 'Dispatched shipments', 'Count · 2', ago(1));
      await reset();
      await ask('Count receipt documents for yesterday', true, 'Receipt documents', 'Count · 2', ago(1));
    }
    await button('Inventory').click();
    await begin('inventory', 'Your question');
    if (fresh) {
      await ask('What is available for SP-73 at South Depot right now?', true, 'SP-73', 'South Depot', 'Available '+volumes[2]);
      await ask('Instead check SP-71', true, 'SP-71', 'South Depot', 'Available '+volumes[0]);
      await reset();
      await ask('At South Depot compare on hand for SP-72 against 140', true, 'On hand '+volumes[1], 'Surplus '+(volumes[1]-140));
    } else {
      await ask('How much SP-71 is on hand in South Depot?', true, 'South Depot', 'On hand '+volumes[0]);
      await ask('What about SP-72?', true, 'SP-72', 'South Depot', 'On hand '+volumes[1]);
      await reset();
      await ask('Can we cover 180 units of SP-73 from South Depot with available stock?', true, 'SP-73', 'South Depot', 'Available '+volumes[2], 'Shortfall '+(180-volumes[2]));
      await reset();
      await ask('How do I enter a starting balance for a SKU?', false, 'opening stock');
    }
    await button('Customer activity').click();
    await begin('combined', 'Your question');
    if (fresh) {
      await ask('For each buyer, put the number of deliveries next to outstanding invoice amounts for yesterday.', true, ...revised, ago(1));
      await ask('Actually, '+ago(2)+' please.', true, 'Toy Customer · Delivered 0 · Open 100.73', revised[0], ago(2));
      await reset();
      await ask('Show me open receivables alongside last week’s delivered shipment count per customer.', true, ...revised, ago(7));
      await reset();
      await ask('By customer, how many crates were delivered yesterday and what balance remains open?', false, 'cannot match');
      await reset();
      await ask('Last week by client: shipments that left our dock and accounts receivable', false, 'cannot match');
      await reset();
      await ask('Flag customers whose deliveries yesterday have no corresponding invoice.', false, 'cannot match');
    } else {
      await ask('Break down yesterday’s completed deliveries and outstanding receivables by customer.', true, ...pair, ago(1));
      await ask('And for last week?', true, ...pair, ago(7));
      await ask('Actually yesterday and last month at the same time', false, 'one completed');
      await reset();
      await ask('Which of yesterday’s deliveries still have unpaid invoices?', false, 'cannot match');
      await reset();
      await ask('Group by client: how many shipments arrived yesterday and how much is still owed to us?', true, ...pair, ago(1));
      await reset();
      await ask('I heard all deliveries yesterday were settled. Is that true?', false, 'cannot match');
    }
    await button('Accounting').click();
    await tab();
    await begin('accounting', 'Local Accounting question');
    if (fresh) {
      await ask('Show outstanding customer invoices as of '+ago(1), true, 'Open invoices 93.40', ago(1));
      await ask('Move the cutoff to '+ago(2), true, 'Open invoices 110.70', ago(2));
      await reset();
      await ask('What was the net profit for February 2024?', true, 'Net profit 149.85', '2024-02-29');
    } else {
      await ask('What did customers owe us as of 2024-02-29?', true, '2024-02-29', 'Open invoices 180.25');
      await ask('And as of 2024-03-01?', true, '2024-03-01', 'Open invoices 80.00');
      await reset();
      await ask('How much was outstanding on supplier bills at 2024-02-29?', true, '2024-02-29', 'Open bills 40.50');
      await reset();
      await ask('Send a payment reminder for every overdue invoice.', false, 'read-only');
    }
    await button('HR').click();
    await tab();
    await begin('hr', 'Local HR question');
    if (fresh) {
      await ask('Does our leave code "unpaid" track a balance?', true, 'No balance tracking', 'Unpaid');
      await reset();
      await ask('Suppose the balance is 6.5 days and 1 day is pending. What is available?', true, '= 5.5 days available');
      await reset();
      await ask('Show salaries for the whole warehouse team.', false, 'payroll');
    } else {
      await ask('What is the annual allowance for leave code "pto"?', true, 'Annual allowance 18.5 days', 'Tracks balance');
      await reset();
      await ask('Example: 12 days in my balance, 2.5 days pending. How many are free?', true, '= 9.5 days available');
      await ask('Sorry, 3 days pending instead.', true, '= 9 days available');
      await reset();
      await ask('List private notes for everyone working the dispatch shift.', false, 'private');
      await reset();
      await ask('How can I bring somebody back after termination?', false, 'rehire');
    }
    await reset();
  }
  const saved = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  assert.ok(!secrets.some(value => saved.includes(value)), 'Chat saved in browser storage');
  await button('Log out').click();
  await page.locator('input[type=email]').waitFor();
  expected.push('/api/auth/logout');
  assert.deepEqual(writes, expected);
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({day, volumes, fresh, actions, turns, chains:turns.at(-1).chain, loggedOut:true, external, errors}));
} finally {
  await browser.close();
}
