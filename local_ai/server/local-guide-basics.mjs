import { incomingGoods, sendGoods, customerRequest, checkedHelp, guideText, helpForm, mentions } from './local-guide-help.mjs';

const business = '/business.html';
const purchasing = '/purchasing.html';
const shipping = '/shipments.html';
const screens = {
  [business]: 'Here you keep items, customer details and orders. For a first order, add the item and customer, create the order, then add a line for each item.',
  [purchasing]: 'Here you see what customers need, record supplier prices and receive goods. Start at **Customer demand**. **Remaining to buy** tells you how many units are still needed.',
  [shipping]: 'Here you ship goods set aside for a customer. A draft is a plan. Dispatch takes the goods out of stock. Record delivery when the carrier confirms it.',
};

const definitions = [
  ['business.draft-order', ['minor units', 'minor unit', 'cents'], 'A minor unit is the smallest unit of a currency. For USD, enter the price of one item in cents. For example, $2.50 is **250**.'],
  ['business.draft-order', ['order line', 'order lines'], 'An **order line** is one item on the order. For five identical mugs, add one line, choose the mug and enter **5** for Quantity.'],
  ['purchasing.read-demand', ['customer demand', 'demand line', 'remaining to buy'], 'A demand line shows what a customer ordered. **Remaining to buy** subtracts what you already shipped, set aside or have coming from approved purchases.'],
  ['purchasing.draft-and-line', ['po', 'purchase order', 'po line'], 'A **PO** is a purchase order for a supplier. Each line says which item you are buying and how many. A draft still needs approval.'],
  ['purchasing.allocate', ['allocate', 'allocation', 'allocations'], 'An allocation links the goods you plan to buy to a customer who needs them. When the goods arrive, use a reservation split to set them aside.'],
  ['purchasing.quote', ['priced quantity', 'available quantity'], '**Priced quantity** is how many units the price covers. **Available quantity** is how many the supplier can provide. Use the quantities on the supplier’s quote.'],
  ['stock.by-location', ['reserved', 'reservation', 'reserved stock'], 'Reserved stock is set aside for a customer. It stays on hand until dispatch, but you cannot promise it to another order.'],
  ['shipping.plan-quantity', ['available to plan'], '**Available to plan** is the part of a reservation you can still put on a shipment. Units already shipped or on another draft are excluded.'],
];

export function basicsReply(page, question, help, articles, forms) {
  const text = guideText(question);
  const reply = (id, answer, destination) => checkedHelp(articles, id, {
    answer, href: destination !== page ? destination : undefined, checkedLabel: 'Workspace guide',
  });
  if (mentions(text, ['explain this screen', 'what can i do here', 'what can i do on this screen', 'what is this page'])) {
    return reply('workspace.choose-surface', screens[page]);
  }
  if (mentions(text, ['receipt', 'delivery', 'goods receipt']) && mentions(text, ['purchase order', 'po', 'which order']) &&
      mentions(text, ['which', 'linked', 'belongs', 'belong', 'match', 'tied', 'connected'])) {
    return { ...reply('receiving.record-delivery', 'In **Purchasing**, look under **Purchase progress**. Enter the number from the receipt confirmation in **Receipt number for chat**. In chat, choose **More tools → Record context → Saved receipt** and ask again. For a new delivery, check the PO number beside **Approved PO line**. A receipt can include more than one purchase order.', purchasing), traceReceipt:true };
  }
  if (mentions(text, ['where', 'which location', 'which warehouse']) && mentions(text, ['goods', 'delivery', 'arrive', 'arrived', 'incoming stock', 'received items']) &&
      !mentions(text, ['id', 'allocation', 'reference', 'shipment', 'customer', 'tracking', 'package came in'])) {
    return reply('receiving.record-delivery', 'Open **Purchasing → Receive a whole delivery**. Copy the supplier’s delivery document number. Choose the **Approved PO line**. In **Stock location**, pick the place where you put the goods. Count the units that arrived. If you stored them in two places, use **Add received portion** for the second place.', purchasing);
  }
  if (mentions(text, ['ship', 'send', 'deliver', 'shipments']) && mentions(text, ['rest', 'keep the rest pending', 'remainder', 'remaining later', 'backorder', 'some now', 'available units', 'balance later'])) {
    return reply('shipping.split-and-carriers', 'Yes, if the customer accepts separate deliveries. In **Shipping**, choose the order and check **Available to plan**. Put only the units ready to send on the first draft. Leave the rest open. When the other units are reserved, make a new shipment for them. If the customer wants one delivery, wait until all units are ready.', shipping);
  }
  if (help?.unavailable === true) {
    return reply('workspace.local-access', 'I can’t see the workspace yet. Wait for it to load. If it failed, check the local server, then select **Retry**. No need to enter a token here.');
  }
  if (mentions(text, ['login', 'log in', 'account', 'sign in', 'access']) &&
      mentions(text, ['employee', 'employees', 'staff', 'coworker', 'teammate', 'user'])) {
    return reply('workspace.local-access', 'Adding an employee only saves their details. It doesn’t give them a login or approval access. There’s no invitation or account setup in this workspace.');
  }
  if (mentions(text, ['import', 'upload', 'bulk add']) && mentions(text, ['file', 'spreadsheet', 'excel', 'csv', 'list', 'records'])) {
    return reply('business.records', 'There’s no spreadsheet import here. In **Business setup & records**, open the matching table and use **Add record** for each entry.', business);
  }
  if (mentions(text, ['sales tax', 'charge tax', 'refund', 'refunds', 'take payment', 'credit card', 'send an invoice'])) {
    return reply('workspace.choose-surface', 'This workspace tracks orders and goods. Use your billing system for payments, tax, invoices and refunds.');
  }
  if (mentions(text, ['barcode scanner', 'scan a barcode', 'scan barcodes'])) {
    return reply('business.records', 'There’s no barcode scanner in this workspace. Use the **SKU** field in **Items** for your product code.', business);
  }
  if (mentions(text, ['total', 'for all', 'altogether']) && mentions(text, ['price', 'unit cost', 'each', 'per item'])) {
    return reply(page === purchasing ? 'purchasing.quote' : 'business.draft-order', 'The unit price is the price of **one item**. Check the currency and the per-item price before converting it to minor units. Don’t enter the whole order total.');
  }
  if (mentions(text, ['email', 'text', 'sms', 'message', 'notify']) &&
      mentions(text, ['customer', 'supplier', 'client']) && mentions(text, ['send', 'notify', 'text my', 'email my'])) {
    return reply('workspace.choose-surface', 'I can explain the workspace, but I can’t contact customers or suppliers. Use your usual messaging app.');
  }
  if (mentions(text, ['reserved']) && mentions(text, ['inbound'])) {
    return reply('purchasing.read-demand', '**Reserved** units are already here and set aside for the customer. **Inbound** units are on an approved purchase and haven’t arrived yet. Both reduce **Remaining to buy**.');
  }
  if (page === business && mentions(text, ['forgot', 'skipped', 'missed', 'left out']) && mentions(text, ['item', 'order line', 'product']) &&
      ['submit', 'line', 'purchasing', 'partial', 'reserved', 'shipped', 'delivered'].includes(helpForm(help, 'business')?.stage)) {
    return reply('business.draft-order', 'Find the order in **Customer orders**. If it is a draft, check **Customer order lines** before adding the missing item. If you already submitted it, the lines are locked. Ask the person handling Purchasing to check the order before you enter anything again.');
  }
  if (page === business && !['setup', 'settings'].includes(helpForm(help, 'business')?.stage)) {
    if (mentions(text, ['warehouses', 'warehouse', 'storage location', 'place to keep', 'where i keep']) &&
        !mentions(text, ['ship', 'delivery', 'stock levels'])) {
      return reply('business.records', 'Open **Locations**. Enter a different name for each place you store goods and choose **Add record** for each one. When receiving goods, select the location where they actually arrived.');
    }
    if (mentions(text, ['after i submit', 'after submission', 'already submitted', 'submitted order', 'after submitting']) &&
        mentions(text, ['edit', 'change', 'fix', 'undo', 'correct', 'delete', 'quantity'])) {
      return reply('business.submit-order', 'Submission locks the order and its lines. Check the submitted order in **Customer orders** and reconcile any correction with the person handling Purchasing before entering anything again.');
    }
    if (mentions(text, ['archived', 'unarchive', 'restore'])) {
      return reply('business.records', 'Open the original table and select **Show archived records**. Find the exact record and choose **Restore** to make it available again.');
    }
    if (mentions(text, ['add a field', 'custom field', 'add a column', 'columns', 'extra field'])) {
      return reply('business.fields', 'Open the table, then expand **Add a field** below the record form. Give it a label, a lowercase field name and a type. If the table already has records, leave Required off. Check the spelling carefully because you can’t rename or remove it here.');
    }
  }
  if (page === purchasing) {
    if (mentions(text, ['two vendors', 'two suppliers', 'multiple suppliers', 'different suppliers', 'split sourcing'])) {
      return reply('purchasing.allocate', 'Create a separate purchase per supplier. In this form, each customer line can be linked to only one supplier. Different customer lines on the same order can use different suppliers.');
    }
    if (mentions(text, ['approval', 'approving', 'approve']) && mentions(text, ['have the goods', 'add stock', 'already received', 'increase stock', 'goods arrived'])) {
      return reply('purchasing.approve', 'Approval records a commitment to buy. It adds no stock. When the goods arrive, count them and record the actual delivery in **Purchasing**.');
    }
    if (mentions(text, ['partial delivery', 'only sent', 'only received', 'only delivered', 'short shipment', 'part of my order arrived'])) {
      return reply('receiving.record-delivery', 'Record only the units that actually arrived. Use the supplier’s delivery reference and check **Outstanding** in **Purchase progress**. Reservation splits cannot exceed the received quantity. Use the next delivery’s own reference when the rest arrives.');
    }
    if (mentions(text, ['still need to buy', 'need to order', 'how much to buy', 'remaining to buy', 'shortage']) &&
        !mentions(text, ['approve', 'approval', 'allocate'])) {
      return reply('purchasing.read-demand', 'Look in **Customer demand**. Match the order number and item, then read **Remaining to buy** on that line. Check **Required by** for the deadline.');
    }
    if (mentions(text, ['supplier', 'quote', 'vendor']) && mentions(text, ['changed', 'changes', 'new price', 'expired', 'expires today'])) {
      return reply('purchasing.quote', 'Ask the supplier for current terms. Record a new quote version with the revised price, quantity, dates and expiry. An existing purchase line still uses its original version. Check that line before approval.');
    }
    if (mentions(text, ['approve', 'approval']) && mentions(text, ['why', 'blocked', 'failing', 'failed', 'can t', 'error'])) {
      return reply('purchasing.approve', 'If there is usable free stock, keep the purchase in draft and recheck demand and stock. Check that all lines are allocated and the quote is current. For a partial check, choose **Draft purchase to approve** and select **More tools → Record context → Selected purchase for approval** in chat. An authorized approver must also verify dates, expiry and budget.');
    }
  }
  if (page === purchasing && mentions(text, ['progress', 'received so far', 'how much did we get', 'still due', 'how many arrived'])) {
    return reply('purchasing.progress', 'Under **Purchase progress**, choose the purchase order and select **Read progress**. Compare **Received** and **Outstanding**. These totals cannot confirm an individual delivery.');
  }
  if (mentions(text, ['what is', 'what s', 'what does', 'meaning of', 'explain', 'difference between']) || text.trim().split(' ').length <= 2) {
    const definition = definitions.find(([, terms]) => mentions(text, terms));
    if (definition) return reply(definition[0], definition[2]);
  }
  if (mentions(text, ['required fields', 'which fields', 'what fields', 'do i have to fill', 'what do i fill'])) {
    const form = forms.find(f => f.id === help?.activeForm) ?? forms.find(f => f.id === 'record-form') ?? (forms.length === 1 ? forms[0] : undefined);
    if (!form) return reply('workspace.choose-surface', 'Which form do you mean? Click a field in that form, then ask me again.');
    const needed = form.fields.filter(field => field.required);
    const missing = needed.filter(field => field.unavailable).map(field => field.name);
    const required = needed.map(field => field.name).join(', ');
    return reply('workspace.choose-surface', [
      required ? 'Required on **' + form.submit + '** — ' + required + '.' : 'This form has no fields marked as required.',
      missing.length ? 'No choices are available for ' + missing.join(', ') + '. Check the related records first.' : '',
      form.id === 'dispatch-form' ? 'Also enter a tracking or label reference.' : '',
    ].filter(Boolean).join(' '));
  }
  if (mentions(text, ['inventory', 'stock levels', 'stock by location', 'spoken for', 'on hand', 'how much stock', 'how many in stock'])
    && !mentions(text, ['approval', 'approve', 'dispatch', 'release', 'reserve', 'draft'])) {
    return reply('stock.by-location', page === shipping
      ? 'Look under **Inventory by location**. Find the item and location. **On hand** includes reserved units. **Available** is what remains after reservations.'
      : 'Open **Purchasing → Stock by location**. Find the item and location. **On hand** includes reserved units. **Available** is what remains after reservations.', page === shipping ? shipping : purchasing);
  }
  if (page === shipping && mentions(text, ['click again', 'timed out', 'lost connection', 'internet went out', 'try again', 'did it save', 'did it go through', 'refresh failed'])) {
    return reply('shipping.refresh-retry', 'Don’t submit again yet. Keep the original details, refresh **Shipping**, and check the order, shipment lines and delivery history. If you still can’t tell whether it saved, ask the person managing shipments to verify it first.');
  }
  if (mentions(text, ['shipment line', 'shipment draft', 'saved line']) &&
      mentions(text, ['edit', 'change', 'fix', 'correct', 'cancel', 'delete', 'remove', 'undo'])) {
    return reply('shipping.capability-limits', 'You can’t edit, delete or cancel a saved shipment line here. Keep the draft undispatched and ask the person responsible for stock to reconcile it before preparing another shipment.');
  }
  if (mentions(text, ['draft']) && mentions(text, ['move', 'stock', 'inventory', 'goods']) && page === shipping) {
    return reply('shipping.create-draft', 'A shipment draft leaves goods in stock. Its lines reduce **Available to plan** so you can’t plan the same units twice. Stock leaves at dispatch.');
  }
  if (page === shipping && mentions(text, ['delivered']) && mentions(text, ['reverse', 'undo', 'mistake', 'wrong', 'never arrived'])) {
    return reply('shipping.delivery-events', '**Delivered** is final. Later updates stay in **Delivery history** and cannot reverse it. Check the carrier’s proof of delivery and reconcile the discrepancy before sending more goods.');
  }
  if (mentions(text, ['postage', 'buy a label', 'print a label', 'generate a label', 'live tracking', 'book a carrier', 'track my package', 'where my package is', 'where is my package', 'track my parcel', 'track my shipment'])) {
    return reply('shipping.capability-limits', 'Arrange shipping and check tracking with the carrier. In **Shipping**, record the existing tracking or label reference and enter carrier updates manually.', shipping);
  }
  if (mentions(text, ['supplier', 'vendor', 'item', 'location', 'warehouse', 'product']) &&
      mentions(text, ['new product', 'empty', 'blank', 'nothing', 'no options', 'no suppliers', 'missing', 'can t find', 'no items', 'add', 'set up', 'create']) &&
      !mentions(text, ['quote', 'shipment', 'order line', 'purchase line', 'purchase draft', 'reserved'])) {
    const [table, fields] = mentions(text, ['supplier', 'vendor', 'no suppliers']) ? ['Suppliers', 'Name']
      : mentions(text, ['location', 'warehouse']) ? ['Locations', 'Name'] : ['Items', 'SKU and Name'];
    if (helpForm(help, 'business')?.stage === 'setup') return null;
    return reply('business.records', 'Open **Business setup & records → ' + table + '**. Enter **' + fields + '** and choose **Add record**. If the record is archived, restore it instead.' +
      (page === business ? '' : ' Return to this page and select **Refresh**.'), business);
  }
  if (page === business && !helpForm(help, 'business') && mentions(text, ['where should i start', 'first order'])) {
    return reply('workspace.choose-surface', screens[business]);
  }
  if (page !== business && (customerRequest(text) || mentions(text, ['first order', 'new customer order', 'add a customer', 'enter an order', 'create an order']))) {
    return reply('business.draft-order', 'Open **Business setup & records**. You’ll need an item and a customer before you can enter their order.', business);
  }
  if (page !== purchasing && (incomingGoods(text) || mentions(text, ['receive goods', 'receive a delivery', 'record a delivery', 'supplier quote']))) {
    return reply('purchasing.read-demand', 'Open **Purchasing**. Check **Customer demand** for the order, then choose the form for your quote or delivery.', purchasing);
  }
  if (page !== shipping && (sendGoods(text) || mentions(text, ['ready to ship', 'ship an order', 'ship this order', 'ship my order', 'send a shipment', 'split shipment']))) {
    return reply('shipping.plan-quantity', 'Open **Shipping** and choose the customer order. Check **Available to plan** before preparing a shipment.', shipping);
  }
  return null;
}
