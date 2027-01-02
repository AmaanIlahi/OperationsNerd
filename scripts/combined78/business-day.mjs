// The owner operates the forms, the local assistant stays read-only.
export async function businessDay({page, button, tab, begin, ask, reset, ago, day, base, expected}) {
  const actions = [];
  const section = name => page.getByRole('tab', {name, exact:true}).click();
  async function save(title, operation, values) {
    const submit = button(title);
    const form = page.locator('form').filter({has: submit});
    for (const [label, value] of Object.entries(values)) {
      const field = form.getByLabel(label, {exact:true});
      if (value instanceof RegExp) {
        const choice = field.locator('option').filter({hasText:value}).first();
        await field.selectOption(await choice.getAttribute('value'));
      } else await field.fill(value);
    }
    const path = base + operation;
    expected.push(path);
    const done = page.waitForResponse(r => new URL(r.url()).pathname === path);
    await submit.click();
    const result = await done;
    if (!result.ok()) throw Error(title+' failed: '+result.status());
    await page.getByText(title+' completed.', {exact:true}).waitFor();
    actions.push(title);
  }
  async function logistics() {
    expected.push(base+'logistics/commands/sync_records');
    await button('Logistics').click();
    await tab();
  }

  // Start with the customer master, then review a split order and its remaining stock.
  await button('Local help').click();
  await begin('crm','Local CRM question');
  await ask('How many customer orders are on file?',true,'Customer order','1 record');
  await button('Back to Assistant').click();
  await logistics();
  await begin('logistics','Your question');
  await ask('How many deliveries were completed yesterday?',true,'Delivered shipments','Count · 1',ago(1));
  await button('Inventory').click();
  await begin('inventory','Your question');
  await ask('How much of ROBOT-001 is available at South Depot?',true,'South Depot','Available 0');
  await button('Customer activity').click();
  await begin('combined','Your question');
  const recap = 'By customer, show deliveries yesterday and outstanding receivables.';
  await ask(recap,true,'Toy Customer · Delivered 1 · Open 96.64','Atlas Glass · Delivered 0 · Open 9.97');

  // Record a bank receipt for that party, never infer one from delivery.
  await button('Accounting').click();
  await section('Invoices');
  await save('Record customer payment','accounting/commands/record_invoice_payment',{
    'Open invoice':/N-1 · Toy Customer/, 'Payment amount':'13.21', 'Cash account':/1000/,
    'Payment date':ago(1), 'Payment reference':'Closing deposit'
  });
  await tab();
  await begin('accounting','Local Accounting question');
  await ask('Show receivables as of '+ago(1),true,'Open invoices 93.40','Toy Customer · open 83.43');
  await ask('Shift the reporting date to '+ago(2),true,'Open invoices 110.70',ago(2));

  // Schedule coverage at the depot reviewed above.
  await button('HR').click();
  await section('Shifts');
  await save('Schedule shift','hr/commands/schedule_shift',{
    Employee:/CedarSecret79/, 'Work location':/South Depot/, 'Work date':day
  });
  await tab();
  await begin('hr','Local HR question');
  await ask('Can I approve leave when a shift overlaps?',false,'shift');
  await logistics();
  await button('Customer activity').click();
  await begin('combined','Your question');
  await ask(recap,true,'Toy Customer · Delivered 1 · Open 83.43','Atlas Glass · Delivered 0 · Open 9.97');
  await reset();
  await ask('Which of yesterday’s deliveries have been paid for?',false,'cannot match');
  return actions;
}
