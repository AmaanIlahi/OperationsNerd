import { workspaceStages } from '../src/domain/workspace-guide.ts';
import { sendGoods, asksForCheck, customerRequest, asksNext, checkedHelp, guideText, helpForm, mentions } from './local-guide-help.mjs';

const pages = { '/business.html': 'business', '/purchasing.html': 'purchasing', '/shipments.html': 'shipping' };
const business = '/business.html';
const purchasing = '/purchasing.html';

// Each milestone names controls from the audited guide and the corresponding workspace.
const shipping = '/shipments.html';
const shipped = ['shipping.delivery-events', 'The goods have left. Open **Shipping** and match the order number. Record delivery only after the carrier confirms it.', 'Check the carrier update in **Shipping**.', shipping];
const delivered = ['shipping.delivery-events', 'All the listed orders show every item as delivered. You’re done with these orders. Open **Shipping** to review the delivery history.', 'All listed orders show full delivery.', shipping];
const guides = {
  business: {
    shipped, delivered,
    reserved: ['shipping.plan-quantity', 'Stock is set aside for the remaining items. Open **Shipping**. Match the order number and check **Available to plan**.', 'Check the order in **Shipping**.', shipping],
    partial: ['purchasing.read-demand', 'Some items are set aside or have left. Check **Customer demand** in **Purchasing**. Check **Remaining to buy** and **Inbound** before ordering more.', 'Check **Customer demand** for the rest of the order.', purchasing],
    multiple: ['purchasing.read-demand', 'You have several open orders. Find the order number in **Customer orders**. Match it in **Purchasing → Customer demand** before you continue.', 'Match the order number in **Customer demand**.', purchasing],
    settings: ['business.setup', 'You already have a workspace. Use **Save settings** to update it, or **Back to records** to return to your orders.', 'Use **Back to records** to return to orders.'],
    choose: ['business.draft-order', 'You have several draft orders. Open **Customer orders** and find the right order number. In **Customer order lines**, check which items are already listed for that order before adding more.', 'Match the order number in **Customer orders** and **Customer order lines**.'],
    setup: ['business.setup', 'Enter your business name. Choose the currency you use. Select **Create my workspace**.', 'Enter the business name and currency, then select **Create my workspace**.'],
    item: ['business.records', 'Open **Items**. Add the product once, even if the customer wants several.', 'In **Items**, enter **SKU** and **Name**. Quantity belongs on the order line.', null, [
      'Enter a **SKU**. This is your own code for the product, such as MUG-001 for a mug.',
      'Enter the product **Name**. Select **Add record**.',
      'You’ll enter the number of units later, on the customer order line.',
    ]],
    customer: ['business.records', 'Open **Customers**, enter the customer’s **Name**, and select **Add record**. You can then choose that customer when you create an order.', 'In **Customers**, enter **Name** and select **Add record**.'],
    supplier: ['business.records', 'Open **Suppliers**, enter the supplier’s **Name**, and select **Add record**. Purchasing uses this record in its **Supplier** list.', 'In **Suppliers**, enter **Name** and select **Add record**.'],
    location: ['business.records', 'Open **Locations**, enter the name of the place where you keep the goods, and select **Add record**. Choose that place in the receiving form later.', 'In **Locations**, enter **Name** and select **Add record**.'],
    order: ['business.draft-order', 'Open **Customer orders**. Enter **Order number**, **Customer**, **Order date**, and **Currency**, then select **Add record**. Add the goods on a separate order line.', 'In **Customer orders**, enter the order number, customer, date, and currency.'],
    line: ['business.draft-order', 'Open **Customer order lines**. Each line is one product. **Unit price (minor units)** means the price of one unit in cents for USD.', 'In **Customer order lines**, enter the matching order, item, quantity, and unit price in minor units. Add the deadline if one applies.', null, [
      'Choose the **Customer order** and **Item**. Enter the number of units in **Quantity**.',
      'Enter the price for one unit. For example, enter 250 for $2.50 in USD.',
      'If the customer gave you a deadline, enter it in **Required by**. Select **Add record**.',
    ]],
    submit: ['business.submit-order', 'In **Customer orders**, find the exact order number and check its saved lines. Use **Submit to purchasing** on that order and read the confirmation. Submission locks the order and its lines.', 'Verify the order and its active lines, then use **Submit to purchasing** on that order. Submission locks the records.'],
    purchasing: ['business.submit-order', 'Open **Purchasing** and find the submitted line in **Customer demand**. Compare the item and ordered quantity before you buy anything.', 'Open **Purchasing → Customer demand** and verify the submitted line.', purchasing],
  },
  purchasing: {
    shipped, delivered,
    covered: ['purchasing.read-demand', 'No units are left to buy or due from suppliers for the displayed demand. Open **Shipping** to check the reserved, shipped and delivered quantities for your order.', 'Check your order in **Shipping**.', '/shipments.html'],
    choose: ['purchasing.verify-customer-line', 'There are several possible purchases or customer lines. Match the order number and item in **Customer demand** first. Are you recording a quote, adding a line or allocating goods?', 'Match the order and item in **Customer demand** first.'],
    demand: ['purchasing.read-demand', 'Check **Customer demand** for your order and item. If the order is missing, open **Business setup & records** and check that you submitted it to Purchasing.', 'Verify the line in **Customer demand**. Submit the order in Business if it is still a draft.', business],
    supplier: ['purchasing.quote', 'The **Supplier** list needs an active supplier. Open **Business setup & records → Suppliers**, add the supplier’s name, then return to Purchasing and refresh.', 'Add or restore the supplier in **Business setup & records → Suppliers**, then refresh Purchasing.', business],
    item: ['purchasing.quote', 'The **Item** list needs an active item. Open **Business setup & records → Items**, add or restore it, then return to Purchasing and refresh.', 'Add or restore the item in **Business setup & records → Items**, then refresh Purchasing.', business],
    quote: ['purchasing.quote', 'Open **Record a supplier quote**. A quote tells you what the supplier offers and how much it costs. Check **Quote expiry** first.', 'Enter supplier, item, priced quantity, capacity, unit price in minor units, currency, delivery date and expiry in **Record a supplier quote**. Verify the actual terms before saving.', null, [
      'Choose the supplier and item on the quote.',
      'Enter **Priced quantity** (how many the price covers) and **Available quantity** (how many the supplier can send).',
      'For a unit price, enter the price of one item in **Unit price in minor units**. For USD, use cents. Check **Currency**.',
      'Enter **Expected delivery date** and **Quote expiry**. Check the details, then select **Save quote version**.',
    ]],
    draft: ['purchasing.draft-and-line', 'In **Create a purchase draft**, pick the quote’s supplier and currency. Use **Create draft**. The new purchase appears as an option under **Add a purchase line**.', 'Create the purchase draft for the quote’s supplier and currency.'],
    line: ['purchasing.draft-and-line', 'In **Add a purchase line**, choose the **Draft purchase** and the matching **Quote version**. Check **Quantity**. For a unit price, reduce it if you need fewer units. For a fixed total, use the full quoted amount. Then use **Add line**.', 'Match the draft and quote version. Check the unit limit or the fixed quantity in **Add a purchase line**.'],
    allocation: ['purchasing.allocate', 'An allocation links the goods you plan to buy to a customer. In **Allocate to a customer**, match the item and order number. Enter the number of units for that customer. Use **More tools → Review a form action → Save allocation** in chat to verify the exact records before getting save instructions.', 'Match both lines and quantity, then use **More tools → Review a form action → Save allocation** for the verified records.'],
    approval: ['purchasing.approve', 'This is a partial check. Ask an authorized person to check the price, dates and quote expiry. Check stock and how many units the customer still needs. Match each unit to a customer and check the total cost. In **Review and approve**, choose the exact **Draft purchase to approve**. Only an authorized person can select **Approve purchase**. Approval adds no stock.', 'Verify authorization, quote and expiry, dates, usable stock, shortage, allocation and cost. Use the **Review and approve** form for the exact draft.'],
    receiving: ['receiving.record-delivery', 'When the physical goods arrive, open **More tools → Help with receiving**. Have the supplier’s delivery document ready so you can check the original reference.', 'Use **More tools → Help with receiving** when the physical goods and their delivery reference are available.'],
  },
  shipping: {
    delivered: ['shipping.delivery-events', 'The order shows **Delivered** for every item. You’re done. You can check **Delivery history** for the carrier updates.', 'The order shows **Delivered** for every item.'],
    empty: ['business.submit-order', 'No customer orders are listed yet. In **Business setup & records**, check that your order has lines and was submitted to Purchasing. Return here and refresh.', 'Check the submitted order in **Business setup & records**, then refresh Shipping.', business],
    order: ['shipping.plan-quantity', 'In **Choose a customer order**, select the exact **Customer order**. Compare the order number and item before you plan a shipment.', 'Select and verify the exact **Customer order** in Shipping.'],
    stock: ['shipping.plan-quantity', 'There are no units available to plan for the current order selection. Check **Available to plan** in Shipping. If the goods have not arrived yet, open **Purchasing** to check the receipt.', 'Check **Available to plan** for this order. Check the receipt in Purchasing if goods are still due.', purchasing],
    draft: ['shipping.create-draft', 'Check the **Customer order**, then enter a unique **Shipment number** under **Prepare a shipment**. Use **More tools → Review a form action → Create shipment draft** in chat. A draft records the plan and keeps the stock in the warehouse.', 'Enter a unique shipment number, then use **More tools → Review a form action → Create shipment draft** for the exact order.'],
    items: ['shipping.plan-quantity', 'In **Add reserved items**, choose the **Reserved stock** for the intended draft. Enter a **Quantity** at or below **Available to plan**. Check the quantity before you select **Add shipment line**. You cannot edit that line after you save. Check the saved quantity on that shipment.', 'Select matching **Reserved stock**. Stay within **Available to plan** when adding the shipment line.'],
    dispatch: ['shipping.dispatch', 'Check the draft’s saved items. Under **Dispatch this shipment**, enter **Carrier**, **Dispatch date**, and either an existing **Tracking reference** or **Label reference**. Then use **More tools → Review a form action → Dispatch shipment** for the exact shipment.', 'For the verified draft, enter carrier, dispatch date, and a tracking or label reference. Use **More tools → Review a form action → Dispatch shipment**.'],
    delivery: ['shipping.delivery-events', 'After the carrier confirms delivery, verify the shipment. In **Record a carrier update**, choose **Delivered** and enter its actual date and time. **Save carrier update** records the event. The stock already left at dispatch.', 'On the matching shipment, choose **Delivered** and the actual event time in **Record a carrier update**. The update leaves inventory unchanged.'],
    complete: ['shipping.delivery-events', 'The selected shipment shows **Delivered**. Check the order’s **Delivered** quantity. If units remain, plan another shipment when the reserved stock is available.', 'This shipment shows **Delivered**. Check the order’s delivered total and any outstanding units.'],
    split: ['shipping.split-and-carriers', 'Choose the exact order, then open **Plan a split shipment** in chat. Enter the first and second quantities. If stock for the second shipment has yet to arrive, leave its reservation on **Check availability later**. Review and confirm the plan.', 'Use **Plan a split shipment**. Check each reservation cap and plan a separate draft and carrier reference for each shipment.'],
  },
};

const routes = {
  business: [
    ['supplier', ['add a supplier', 'add supplier', 'create a supplier', 'supplier record']],
    ['location', ['add a location', 'add a warehouse', 'stock location']],
    ['item', ['items form', 'add an item', 'add item', 'required item fields']],
    ['customer', ['add a customer', 'add customer', 'customer record']],
    ['submit', ['submit to purchasing', 'already visible in purchasing', 'send the order there', 'send the order to purchasing']],
    ['line', ['open order lines', 'add an order line', 'add the order line', 'which order line fields']],
    ['order', ['make another order', 'another order', 'new customer order', 'make an order', 'create an order', 'start a customer order', 'create a customer order']],
    ['setup', ['create my workspace', 'create my usd workspace', 'set up my business']],
  ],
  purchasing: [
    ['allocation', ['check my allocation', 'save allocation', 'allocate to a customer']],
    ['approval', ['ready for approval', 'approve this purchase', 'review and approve']],
    ['draft', ['create the draft purchase', 'create a purchase draft', 'create a draft purchase']],
    ['line', ['add a purchase line', 'add the purchase line']],
    ['quote', ['supplier dropdown', 'record a supplier quote', 'save a supplier quote', 'quote expiry', 'quote terms']],
  ],
  shipping: [
    ['split', ['ship part', 'in two shipments', 'split shipment', 'different carrier', 'two carriers']],
    ['items', ['add reserved items', 'add reserved units', 'add a shipment line', 'quantity limit']],
    ['delivery', ['record delivered', 'save carrier update', 'record a carrier update', 'carrier confirmed delivery']],
    ['draft', ['create a shipment draft', 'create a draft shipment', 'new shipment draft', 'prepare a shipment']],
    ['dispatch', ['prepare for dispatch', 'existing reference', 'dispatch this shipment', 'dispatch the shipment']],
  ],
};

const corrections = {
  'reservation-limit': 'The quantity exceeds the reservation’s **Available to plan**. Refresh Shipping and enter a quantity within the current limit for that reservation.',
  'dispatch-reference': 'The dispatch form needs a **Tracking reference** or an existing **Label reference**. Check the carrier document and enter one of those references.',
  'check-form': 'Check the highlighted field or the workspace message. If a save might have reached the app, verify the existing record before submitting again.',
};

function nativeCorrection(issue, workflow, forms) {
  if (issue?.workflow !== workflow || !forms.some(form => form.id === issue.form
    && form.fields.some(field => field.name === issue.field))) return null;
  const label = `**${issue.field}**`;
  if (issue.problem === 'required') return `This form needs a value for ${label}.`;
  if (issue.problem === 'outside-range') return `The value in ${label} is outside the allowed range. Check the limits shown on the form.`;
  if (issue.problem === 'format') return `Check the format of ${label}. Use the format or example shown beside the field.`;
  return null;
}

export function workspaceReply(page, question, help, articles, pickedArticle, forms) {
  const text = guideText(question);
  const workflow = pages[page];
  if (!workflow) return null;
  const form = helpForm(help, workflow);
  if (!form || !workspaceStages[workflow].includes(form.stage)) return null;
  const fromQuestion = routes[workflow].find(([, cues]) => mentions(text, cues))?.[0]
    ?? (workflow === 'shipping' && mentions(text, ['add']) && mentions(text, ['reserved']) ? 'items' : undefined);
  const errors = asksForCheck(text);
  const fieldProblem = nativeCorrection(help?.invalidField, workflow, forms);
  if (errors && !fieldProblem && !form.problem) {
    if (help.invalidField) return null;
    return { ...checkedHelp(articles, 'workspace.choose-surface', {
      answer: 'I can’t confirm every detail. Click a field in the form and ask “Which fields are required?” Compare the values with your original document before you save.',
    }), checked: false };
  }
  const firstOrder = workflow === 'business' && (customerRequest(text) || mentions(text, ['first order', 'first sale', 'enter an order', 'got an order', 'place an order', 'new order']));
  const newSale = firstOrder && !mentions(text, ['first order', 'first sale']);
  const next = firstOrder || (workflow === 'shipping' && sendGoods(text)) || help?.focus === workflow || ((help?.active === workflow || !help?.active) && asksNext(text));
  // A topic match cannot establish a milestone. Split planning is available at any stage.
  const source = pickedArticle === guides[workflow][form.stage][0] ? form.stage
    : workflow === 'shipping' && pickedArticle === 'shipping.split-and-carriers' ? 'split' : undefined;
  let stage = fromQuestion ?? (next || errors ? form.stage : source);
  if (stage && workflow === 'business') {
    if (newSale && ['purchasing', 'reserved', 'partial', 'shipped', 'delivered', 'multiple'].includes(form.stage)) stage = 'order';
    if (['setup', 'settings'].includes(form.stage)) stage = form.stage;
    else if (['order', 'line', 'submit'].includes(stage) && ['item', 'customer'].includes(form.stage)) stage = form.stage;
    else if (['line', 'submit'].includes(stage) && form.stage === 'order') stage = 'order';
    else if (stage === 'submit' && form.stage === 'line') stage = 'line';
  }
  // A request to jump ahead cannot replace a missing prerequisite.
  if (workflow === 'purchasing' && stage && !errors) {
    const path = ['quote', 'draft', 'line', 'allocation', 'approval'];
    const target = path.indexOf(stage);
    if (target >= 0 && (['supplier', 'item'].includes(form.stage)
      || (path.includes(form.stage) && target > path.indexOf(form.stage)))) stage = form.stage;
  }
  if (stage === 'quote') {
    const missing = forms.find(candidate => candidate.id === 'quote')?.fields.filter(field => field.unavailable);
    if (missing?.some(field => field.name === 'Supplier')) stage = 'supplier';
    else if (missing?.some(field => field.name === 'Item')) stage = 'item';
    else if (['supplier', 'item'].includes(form.stage)) stage = form.stage;
  }
  if (workflow === 'shipping' && stage) {
    if (form.stage === 'delivered' && stage !== 'split') stage = 'delivered';
    if (stage === 'delivery' && ['complete', 'draft', 'items', 'dispatch', 'stock'].includes(form.stage)) stage = form.stage;
    if (stage === 'items' && form.stage === 'draft') stage = 'draft';
  }
  if (stage && workflow === 'shipping' && ['order', 'empty'].includes(form.stage)) stage = form.stage;
  if (stage === 'dispatch' && ['draft', 'items'].includes(form.stage)) stage = form.stage;
  if (['draft', 'items', 'dispatch'].includes(stage) && workflow === 'shipping' && form.stage === 'stock') stage = 'stock';
  if (!stage) return null;
  const [article, guided, concise, href, instructions] = guides[workflow][stage];
  const currentProblem = Object.hasOwn(corrections, form.problem) ? corrections[form.problem] : null;
  const correction = errors || (next && !fromQuestion)
    ? form.problem === 'check-form' ? fieldProblem ?? currentProblem : currentProblem ?? fieldProblem
    : null;
  const beginner = help?.depth !== 'concise';
  const introduction = beginner && workflow === 'business' && stage === 'setup' && next
    ? 'Let’s take it one step at a time. First, set up your business. Then we’ll add the product and customer. ' : '';
  const splitExample = workflow === 'shipping' && stage === 'split' && form.stage === 'delivered'
    ? 'This order is already delivered. For a future split shipment, use separate drafts. ' : '';
  const recovery = beginner && fromQuestion && fromQuestion !== stage && !['complete', 'delivered'].includes(stage)
    ? 'Before you do that, check this step. ' : '';
  const steps = beginner && !correction ? instructions : undefined;
  return checkedHelp(articles, article, {
    steps: steps || [],
    answer: correction || splitExample + recovery + introduction + (beginner ? guided : concise), href: correction ? undefined : href,
    checkedLabel: 'Workspace guide', helpWorkflow: workflow,
  });
}
