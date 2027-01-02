// One temporary browser context and the integrated app. Only the inference
// selector differs between fixture and live mode, controlled in Python.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const { chromium } = await import(process.argv[2]);
const { origin, credentials, bid, yesterday, start, inventory, crm, accounting } = JSON.parse(readFileSync(0, 'utf8'));
const path = '/api/businesses/' + bid + '/logistics';
const local = path + '/local-ai';
const question = 'Count deliveries yesterday.';
const follow = 'Use last week instead';
const draft = 'Unsubmitted question for another report';
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  const writes = [], external = [], counts = [], secrets = [question, follow, draft];
  await page.route('**/*', route => {
    const req = route.request();
    const url = new URL(req.url());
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
  const picker = page.getByLabel('Business', { exact: true });
  if (await picker.inputValue() !== String(bid)) await picker.selectOption(String(bid));
  const crmWrites = [];
  const help = page.getByRole('button', {name:'Local help', exact:true});
  if (crm) {
    const endpoint = '/api/businesses/' + bid + '/crm/local-ai';
    await help.click();
    const composer = page.getByLabel('Local CRM question');
    let context = null;
    for (const text of ['How many customers do we have?', 'How many items do we have?']) {
      const pending = page.waitForResponse(r => new URL(r.url()).pathname === endpoint, {timeout:45000});
      await composer.fill(text);
      await composer.press('Enter');
      const response = await pending;
      assert.deepEqual(response.request().postDataJSON(), {question:text, context});
      const value = await response.json();
      assert.equal(value.checked, true, value.answer);
      assert.ok(value.answer.endsWith('· 1 record'));
      await page.getByRole('log').getByText(value.answer, {exact:true}).waitFor();
      context = value.context;
      secrets.push(text, context);
      crmWrites.push(endpoint);
    }
    await page.getByRole('button', {name:'Reset', exact:true}).click();
    assert.equal(await page.getByRole('log').textContent(), '');
    await composer.fill(draft);
    await page.getByRole('button', {name:'Back to Assistant'}).click();
    assert.equal(await page.locator('#chat-form textarea').inputValue(), '');
    await help.click();
    assert.equal(await composer.inputValue(), '');
    await page.setViewportSize({width:390, height:844});
    assert.ok(await page.locator('#crm-help').evaluate(el => el.scrollWidth <= el.clientWidth));
    await composer.fill(draft);
    const other = await picker.locator('option').evaluateAll((options, id) =>
        options.find(o => o.value !== String(id)).value, bid);
    await picker.selectOption(other);
    await help.waitFor();
    assert.equal(await composer.count(), 0);
    await picker.selectOption(String(bid));
    await help.click();
    assert.equal(await composer.inputValue(), '');
    await page.setViewportSize({width:1280, height:800});
  }
  await page.getByRole('button', { name: 'Logistics', exact: true }).click();
  const tab = name => page.getByRole('tab', { name, exact: true });
  await tab('Local AI').click();
  const panel = page.getByRole('region', { name: 'Local AI' });
  const input = panel.getByLabel('Your question');
  const answer = panel.getByRole('status');
  const example = panel.getByRole('button', { name: question, exact: true });

  async function ask(text, context, from) {
    const pending = page.waitForResponse(res => new URL(res.url()).pathname === local, { timeout: 55000 });
    if (text === question) {
      await example.click();
      assert.equal(await input.inputValue(), text);
      await panel.getByRole('button', { name: 'Ask locally' }).click();
    } else {
      await input.fill(text);
      await input.press('Enter');
    }
    const res = await pending;
    assert.equal(res.status(), 200);
    const body = res.request().postDataJSON();
    assert.equal(body.question, text);
    assert.ok(body.context === context, 'Wrong conversation scope');
    const value = await res.json();
    assert.equal(value.checked, true, value.answer);
    assert.ok(value.context && value.context !== context, 'Missing or stale context');
    secrets.push(value.context);
    await answer.getByText('Verified count', { exact: true }).waitFor();
    assert.deepEqual(await answer.locator('p').allTextContents(), [text, value.answer]);
    assert.ok(value.answer.includes('Delivered shipments') && value.answer.includes('Count · 1')
      && value.answer.includes(from + ' – ' + yesterday + ' UTC'), value.answer);
    counts.push(value.answer);
    return value.context;
  }
  const token = await ask(question, null, yesterday);
  await ask(follow, token, start);
  await panel.getByRole('button', { name: 'Reset' }).click();
  assert.equal(await answer.textContent(), '');
  assert.equal(await input.inputValue(), '');
  await ask(question, null, yesterday);
  const expectedWrites = ['/api/auth/login', ...crmWrites, path + '/commands/sync_records', local, local, local];
  const topics = page.getByRole('group', { name: 'Local AI topic' });
  const inventoryChecks = {};
  if (inventory) {
    const endpoint = path + '/inventory/local-ai';
    const switchTo = async name => {
      const button = topics.getByRole('button', { name, exact: true });
      await button.press('Space');
      assert.equal(await button.getAttribute('aria-pressed'), 'true');
      assert.equal(await answer.textContent(), '');
      assert.equal(await input.inputValue(), '');
    };
    const inventoryExample = async (text, kind, label) => {
      secrets.push(text);
      await panel.getByRole('button', { name: text, exact: true }).click();
      assert.equal(await input.inputValue(), text);
      const pending = page.waitForResponse(res => new URL(res.url()).pathname === endpoint, { timeout: 55000 });
      await input.press('Enter');
      expectedWrites.push(endpoint);
      const res = await pending;
      assert.equal(res.status(), 200);
      const body = res.request().postDataJSON();
      assert.equal(body.question, text);
      assert.ok(body.context === null, 'Wrong inventory conversation scope');
      const value = await res.json();
      assert.equal(value.kind, kind, value.answer);
      assert.equal(value.checked, kind === 'report');
      if (value.context) secrets.push(value.context);
      await answer.getByText(label, { exact: true }).waitFor();
      assert.deepEqual(await answer.locator('p').allTextContents(), [text, value.answer]);
      return value.answer;
    };
    await page.setViewportSize({width: 390, height: 844});
    await input.fill(draft);
    await switchTo('Inventory');
    const balance = await inventoryExample('How much of ROBOT-001 is available?', 'report', 'Verified inventory report');
    for (const location of ['Toy Warehouse', 'South Depot']) {
      assert.ok(balance.includes(location + ' · On hand 0 · Reserved 0 · Available 0 · Usable 0'), balance);
    }
    assert.ok(await panel.evaluate(node => node.scrollWidth <= node.clientWidth), 'Inventory panel overflow');
    await panel.getByRole('button', { name: 'Reset' }).click();
    const guide = await inventoryExample('How do I record opening stock?', 'guide', 'Inventory guide');
    assert.ok(guide.includes('Record opening stock') && guide.includes('Count sheet reference'), guide);
    await input.fill(draft);
    await switchTo('Delivery counts');
    await example.waitFor();
    inventoryChecks.inventory = { balance, guide, switched: true };
  } else {
    assert.equal(await topics.count(), 0);
  }
  await input.fill(draft);
  await tab('Stock').click();
  await tab('Local AI').click();
  assert.equal(await answer.textContent(), '');
  assert.equal(await input.inputValue(), '');
  if (accounting) {
    await page.setViewportSize({width: 390, height: 844});
    await page.getByRole('button', {name: 'Accounting', exact: true}).click();
    await tab('Local AI').click();
    const area = page.getByRole('region', {name: 'Accounting local help'});
    const composer = area.getByLabel('Local Accounting question');
    const endpoint = '/api/businesses/' + bid + '/accounting/local-ai';
    let context = null;
    for (const [text, balance] of [['Show receivables as of 2024-02-29', '180.25'], ['And on 2024-03-01?', '80.00']]) {
      const pending = page.waitForResponse(r => new URL(r.url()).pathname === endpoint, {timeout: 45000});
      await composer.fill(text);
      await composer.press('Enter');
      const res = await pending;
      assert.deepEqual(res.request().postDataJSON(), {question: text, context});
      const value = await res.json();
      assert.equal(value.checked, true, value.answer);
      assert.ok(value.answer.includes('Open invoices ' + balance));
      await area.getByText(text, {exact: true}).waitFor();
      context = value.context;
      secrets.push(text, context);
      expectedWrites.push(endpoint);
    }
    assert.ok(await area.evaluate(node => node.scrollWidth <= node.clientWidth));
    await area.getByRole('button', {name: 'Reset', exact: true}).click();
    assert.equal(await area.getByRole('status').textContent(), '');
    await composer.fill(draft);
    await tab('Overview').click();
    await tab('Local AI').click();
    assert.equal(await composer.inputValue(), '');
  }
  const saved = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  assert.ok(!secrets.some(value => saved.includes(value)), 'Conversation persisted');
  assert.deepEqual(external, []);
  assert.deepEqual(writes, expectedWrites);
  console.log(JSON.stringify({ crmRequests: crmWrites.length, counts, ...inventoryChecks, reset: true, discardedDraft: true, syncRequests: 1, chatRequests: 0 }));
} finally {
  await browser.close();
}
