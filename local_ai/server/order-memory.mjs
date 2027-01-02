// Only user statements update the ledger. Never replay older turns over a restored snapshot.
const small = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(' ');
const quantity = '(?:\\d{1,9}|' + small.join('|') + ')(?![.,]\\d)';
const count = text => small.includes(text.toLowerCase()) ? small.indexOf(text.toLowerCase()) : Number(text);
const label = "[\\p{L}][\\p{L}'-]*(?: [\\p{L}][\\p{L}'-]*){0,3}?";
const pattern = source => new RegExp(source, 'iu');
const outgoing = pattern(`^(?:for my customer |customer )?(${label})(?:,? (?:ordered|wants)|,(?= .+ ordered)) (${quantity}) (${label})(?= ordered| and |[,!.?]|$)`);
const incoming = pattern(`^(?:i|we) (?:ordered|bought|have) (${quantity}) (${label})(?: on order)? from (?:the |a |my )?(?:supplier )?(${label})(?= and |[,!.?]|$)`);
const purchaseLine = pattern(`^po #?(\\d+) line #?(\\d+)[,:]? (?:ordered )?(${quantity}) (${label})(?= and |[,!.?]|$)`);
const sent = pattern(`\\b(?:(?:i |we )?(?:sent|shipped) (${quantity})|(${quantity}) (?:already sent|went out|shipped))\\b`);
const received = pattern(`\\b(?:(?:they delivered|received|got) (${quantity})|(${quantity})(?: more)?(?: ${label})? arrived)\\b`);
const correction = pattern(`\\b(?:actually|make that|it was|i meant|wait no|correction|(?:original|first|last) (?:delivery|shipment) was)[,: ]+(?:it was |(?:i|we) (?:sent|shipped|received) )?(${quantity})\\b`);
const reviseOrder = pattern(`\\b(?:actually|correction|i meant|sorry)[,: ]+(?:(?:i|we|they) )?ordered (${quantity})\\b`);
const proposal = pattern(`\\b(?:what if|suppose|imagine) (?:i|we) (send|ship|sent|shipped|receive|received) (${quantity}) more\\b`);
const speculative = /\b(if|suppose|imagine|would|could|might|will|tomorrow|planning|plan to|going to|should|haven't|didn't|never|not yet|on the way|proposed|did i|did we|have i|have we|has she|has he|can i|can we)\b/i;
const balance = /\b(owe|outstanding|still due|how many (?:are )?(?:left|remain|haven't|still)|what's left|sum up both|summari[sz]e (?:both|my orders)|both balances)\b/i;

function openOrder(text) {
  const line = text.match(purchaseLine);
  if (line) return { direction: 'incoming', po: +line[1], line: +line[2], ordered: count(line[3]), item: line[4] };
  const buy = text.match(incoming);
  if (buy) return { direction: 'incoming', ordered: count(buy[1]), item: buy[2], supplier: buy[3] };
  const sale = text.match(outgoing);
  if (sale && !/^(?:i|we|they|he|she|it|actually|if)$/i.test(sale[1])) {
    return { direction: 'outgoing', customer: sale[1], ordered: count(sale[2]), item: sale[3] };
  }
}

function select(orders, text, active) {
  if (/\b(both|all orders|my orders)\b/i.test(text)) return orders;
  const mention = value => value && pattern(`(?<![\\p{L}\\d])${value}(?![\\p{L}\\d])`).test(text);
  const ref = text.match(/\bpo #?(\d+) line #?(\d+)/i);
  if (ref) return orders.filter(o => o.po === +ref[1] && o.line === +ref[2]);
  const direction = /\b(customer|owe|sent|shipped|went out|send|ship)\b/i.test(text) ? 'outgoing'
    : /\b(supplier|factory|received|arrived|delivery|turned up|receive)\b/i.test(text) ? 'incoming' : null;
  let possible = orders.filter(o => !direction || o.direction === direction);
  const named = possible.filter(o => mention(o.customer ?? o.supplier));
  if (named.length) possible = named;
  else if (/\b(?:to|owe|from|for) (?!her\b|him\b|them\b|the\b|my\b|us\b)[a-z]+/i.test(text)) return [];
  const items = possible.filter(o => mention(o.item));
  if (items.length) return items;
  if (!direction && !named.length && active && /\b(actually|it was|make that|that order|this order|instead)\b/i.test(text)) return [active];
  return possible;
}

function snapshot(order) {
  const { movements, ...facts } = order;
  const done = movements.reduce((sum, n) => sum + n, 0);
  const outgoing = order.direction === 'outgoing';
  if (!movements.length) return { ...facts, evidence: 'user', status: 'unknown', pending: 'verify quantities' };
  const outstanding = order.ordered - done;
  return { ...facts, evidence: 'user', [outgoing ? 'sent' : 'received']: done,
    outstanding: outstanding < 0 ? null : outstanding,
    status: outstanding < 0 ? 'conflict' : !outstanding ? 'complete' : done ? 'partial' : 'open',
    pending: outstanding < 0 ? 'verify quantities' : !outstanding ? null : outgoing ? 'send' : 'receive' };
}

export function orderMemory(questions, ledger = {orders: []}) {
  const { orders } = ledger;
  let active = orders[ledger.active], result;
  for (const raw of questions) {
    const text = raw.trim().replaceAll('’', "'");
    result = null;
    const assertion = text.split(/[.!?] +(?:how|what|which)\b/i)[0];
    const hypothetical = speculative.test(assertion) || (/\?\s*$/.test(assertion) && !balance.test(assertion));
    const revision = assertion.match(reviseOrder);
    const opened = !hypothetical && !revision && openOrder(assertion);
    if (opened && !opened.ordered) continue;
    if (opened) {
      active = { ...opened, movements: [] };
      orders.push(active);
    }
    if (!orders.length) continue;
    const fix = revision ?? assertion.match(correction);
    const shipment = assertion.match(sent);
    const receipt = assertion.match(received);
    const recall = balance.test(text);
    if (!opened && !fix && !shipment && !receipt && !recall && !/\b(?:send|receive|ship|that order|this order|what about|back to)\b/i.test(text)) continue;
    const targets = opened ? [active] : select(orders, text, active);
    if (targets.length !== 1) {
      if (recall && /\b(both|my orders|all orders)\b/i.test(text)) result = { tasks: targets.map(snapshot), recall };
      else if (recall || fix || shipment || receipt) result = { clarify: true };
      continue;
    }
    const task = targets[0];
    const proposed = text.match(proposal);
    if (proposed) {
      const current = snapshot(task);
      const amount = count(proposed[2]);
      result = { tasks: [current], hypothetical: true, proposed: amount };
      continue;
    }
    const event = task.direction === 'outgoing' ? shipment : receipt;
    const moves = task.movements;
    // Do not attach a supplier's dispatch or a different recipient's goods to this task.
    if (shipment && !hypothetical && (/\b(?:factory|supplier) (?:sent|shipped)\b/i.test(text)
      || (opened && /\bto [a-z]+/i.test(text) && !select(orders, text.slice(text.indexOf(shipment[0])), active).includes(task)))) {
      result = { clarify: true };
      continue;
    }
    if (event && !hypothetical && !fix && moves.length && !/\b(more|another|additional|today|also|again|next|then|second)\b/i.test(text)) {
      result = { clarify: true };
      continue;
    }
    if (!hypothetical && revision) {
      task.previousOrdered = task.ordered;
      task.corrected = true;
      task.ordered = count(revision[1]);
    } else if (!hypothetical && fix) {
      const index = /\b(first|original)\b/i.test(text) ? 0 : moves.length - 1;
      if (moves[index] === undefined) {
        result = { clarify: true };
        continue;
      }
      task.previous = moves[index];
      task.corrected = true;
      moves[index] = count(fix[1]);
    } else if (!hypothetical && event) {
      moves.push(count(event[1] ?? event[2]));
    }
    if (!hypothetical && (opened || event || fix || recall)) active = task;
    result = { tasks: [snapshot(task)], recall, hypothetical, updated: Boolean(opened || event || fix) && !hypothetical };
  }
  ledger.active = orders.indexOf(active);
  return result;
}

export function receiptConflict(memory, records) {
  if (records?.kind !== 'receipt') return false;
  const f = records.facts;
  return memory?.tasks?.some(t => t.po != null && t.po === f['Purchase order'] && t.line === f['Purchase line']
    && (t.ordered !== f['Ordered quantity'] || t.received != null && t.received !== f['Received quantity']));
}

// The model needs today's balance, not the movement log or superseded quantities.
export function orderContext(tasks) {
  return tasks.map(task => {
    const supplier = task.supplier ?? `PO #${task.po} line #${task.line}`;
    return {
      sender: task.customer ? 'you' : supplier,
      recipient: task.customer ?? 'you',
      item: task.item,
      outstanding: task.outstanding ?? null,
      status: task.status,
      evidence: task.evidence,
    };
  });
}
