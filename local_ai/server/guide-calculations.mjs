import { clarification } from './guide-common.mjs';

// A calculation describes the supplied numbers only. It never posts a movement.
const check = answer => ({ ...clarification, answer, generationMs: null, calculation: true });
const result = answer => ({ ...check(typeof answer === 'bigint' ? String(answer) : 'From your figures, ' + answer), checked: true, checkedLabel: 'Checked calculation' });
const invalid = () => check('Check the amounts and units. Use nonnegative whole quantities, one currency and separate counts for damage, returns and reservations.');
const sum = values => values.reduce((a, b) => a + b, 0n);

// Incomplete requests let the selector ask for operands, never supply them.
export const calculationGuides = [
  ['balance', 'Outstanding purchase or customer order', 'Give the ordered quantity and each quantity received or shipped.'],
  ['stock', 'Usable or available inventory', 'Give the on-hand quantity, damaged units, separate returns to the supplier and reservations.'],
  ['unit', 'Unit price or major and minor currency units', 'Give the currency, total price, number of units and any freight to exclude.'],
  ['freight', 'Freight allocation', 'Give the freight amount and currency, then the number of equal shares or the relative weights.'],
  ['discount', 'Discounted price', 'Give the original amount, currency and discount percentage.'],
].map(([id, title, summary]) => ({ id:'calculate.' + id, scope:'calculation', title, summary }));

function transfer(text, integerOnly) {
  const opening = text.match(/^([a-z]+) (?:holds|has) (\d+) ([a-z]+) and ([a-z]+) (?:(?:has|holds) )?(\d+)(?: \3)?[.,] (.+)$/);
  if (!opening) return null;
  const [, first, a, item, second, b, instructions] = opening;
  if (!/^(?:move|transfer|shift|consume|use|remove|ship) /.test(instructions)) return null;
  if (first === second) return invalid();
  const bins = new Map([[first, BigInt(a)], [second, BigInt(b)]]);
  for (const step of instructions.replace(/[.?] (?:combined stock|total stock|total|how many (?:remain|left))(?: now)?$/, '').split(/,? (?:then|and) /)) {
    const move = step.match(/^(?:move|transfer|shift) (\d+) (?:from )?([a-z]+) to ([a-z]+)$/);
    const use = step.match(/^(?:consume|use|remove|ship) (\d+) from ([a-z]+)$/);
    if (!move && !use) return check('Give each movement in sequence with its quantity, source and destination. State any consumption separately.');
    const [, quantity, from, to] = move ?? use;
    const count = BigInt(quantity);
    if (!bins.has(from) || bins.get(from) < count || (move && (!bins.has(to) || from === to))) {
      return check('Check the locations and available quantity at the source of each movement.');
    }
    bins.set(from, bins.get(from) - count);
    if (move) bins.set(to, bins.get(to) + count);
  }
  const total = sum([...bins.values()]);
  return integerOnly ? result(total) : result(`${bins.get(first)} in ${first} + ${bins.get(second)} in ${second} = ${total} total (${item}). Internal transfers preserve the total.`);
}

function inventory(text) {
  if (/\d[.,]\d/.test(text)) return null;
  text = text.replace(/, right$/, ' right').replace(/, (?:and|then) /g, ', ')
    .replace(/(?<![.,;]) (?=how many |how much |what is )/, '. ');
  if (/\b(?:never|not|might|maybe|unless|instead|or)\b/.test(text)) return null;
  // Treat a claimed balance as a check, never as another movement.
  text = text.replace(/^(?:[a-z]+ )?ordered (\d+)(?: [a-z]+)?[.,] (?:we |i )?(delivered|shipped|sent) (\d+) and (?:we )?still owe (\d+)(?=[.?,]|$)/,
    'ordered $1, $2 $3, still owe $4');
  const cartons = text.match(/^(\d+) (?:full )?(?:cartons|boxes|packs) of (\d+) (?:units |pieces )?each (?:arrived|received)\b/);
  if (cartons) {
    if (!BigInt(cartons[2])) return invalid();
    text = text.replace(cartons[0], 'received ' + BigInt(cartons[1]) * BigInt(cartons[2]));
  }
  const day = '(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)';
  text = text.replace(new RegExp(`(arrived|received|shipped) (?:on )?${day} and (\\d+) on ${day}\\b`), '$1 and $2 $1');
  const fields = {};
  const roles = /^(ordered|received|arrived|on hand|in stock|reserved|damaged|returned|returned to supplier|shipped|sent|delivered|still owe|still due|went out)$/;
  const parts = text.split(/(?:[.,;]\s*|\s+(?:and|then|plus)\s+)/);
  const question = !/\d/.test(parts.at(-1)) ? parts.pop() : '';
  if (parts.length < 2) return null;
  if (question && !/\b(how many|what|balance|available|usable|undamaged|remaining|outstanding|total|left|right|correct)\b/.test(question)) return null;
  for (const part of parts) {
    const words = part.replace(/^(?:of |(?:i|we) (?:have )?)/, '')
      .replace(/\b(?:individual|were|are|already|more|units?|pieces?|items?|parts?)\b/g, '')
      .replace(/\s+/g, ' ').trim();
    const pair = words.match(/^(?:(\d+) (.+)|(.+) (\d+))$/);
    if (!pair) return null;
    const key = pair[2] ?? pair[3];
    if (!roles.test(key)) return null;
    const role = ({ arrived:'received', 'in stock':'on hand', 'returned to supplier':'returned',
      sent:'shipped', delivered:'shipped', 'went out':'shipped', 'still due':'still owe' })[key] ?? key;
    if (role in fields && (!['received', 'shipped'].includes(role) || !/\b(?:more|another|then|plus|and)\b/.test(text))) {
      return check('Is this a second movement or a correction? Give the combined quantity once.');
    }
    fields[role] = (fields[role] ?? 0n) + BigInt(pair[1] ?? pair[4]);
  }
  const {ordered, received, shipped, reserved, damaged, returned, 'on hand':stock, 'still owe':due} = fields;
  const lines = [];
  if (shipped != null && received != null) return invalid();
  if (stock != null && (ordered != null || received != null || shipped != null)) return invalid();
  if (ordered != null) {
    const moved = received ?? shipped;
    if (moved == null || !ordered) return invalid();
    if (moved > ordered) return check('The movement exceeds the order by ' + (moved - ordered) + '. Verify both quantities before continuing.');
    const left = ordered - moved;
    lines.push(`${ordered} ordered − ${moved} ${received != null ? 'received' : 'shipped'} = ${left} outstanding.`);
    if (due != null) lines.push(due === left ? 'The claimed balance matches.'
      : `The claimed balance is ${due > left ? due - left : left - due} too ${due > left ? 'high' : 'low'}.`);
  } else if (shipped != null && due != null) {
    lines.push(`${shipped} shipped + ${due} still due = ${shipped + due} ordered.`);
  } else if (due != null || shipped != null) return invalid();
  if (damaged != null || returned != null || reserved != null) {
    const base = received ?? stock;
    if (base == null) return invalid();
    if (returned != null && !text.includes('returned to supplier')) {
      return check('Were the goods sent back to the supplier or returned by a customer? Confirm whether they overlap with the damaged count.');
    }
    const usable = base - (damaged ?? 0n) - (returned ?? 0n);
    if (usable < (reserved ?? 0n)) return invalid();
    const losses = [damaged != null && `${damaged} damaged`, returned != null && `${returned} sent back`].filter(Boolean);
    if (losses.length) lines.push(`${base} ${received != null ? 'received' : 'on hand'} − ${losses.join(' − ')} = ${usable} usable.`);
    if (reserved != null) lines.push(`${usable} ${losses.length ? 'usable' : received != null ? 'received' : 'on hand'} − ${reserved} reserved = ${usable - reserved} available.`);
    if (returned != null) lines.push('This assumes separate damaged and returned counts. Verify any replacements separately.');
  }
  if (/\bavailable\b/.test(question) && reserved == null) lines.push('Check reservations before promising available stock.');
  return lines.length ? result(lines.join(' ')) : null;
}

// Split integer minor units by largest remainder. Equal fractions favor input order.
export function allocateFreight(total, weights) {
  const denominator = sum(weights);
  if (total < 0n || !denominator || weights.some(w => w <= 0n)) throw new RangeError('Expected positive weights');
  const shares = weights.map(w => total * w / denominator);
  const rank = weights.map((w, index) => ({index, remainder: total * w % denominator}));
  rank.sort((a, b) => a.remainder === b.remainder ? 0 : a.remainder > b.remainder ? -1 : 1);
  const extra = Number(total - sum(shares));
  for (let i = 0; i < extra; i++) shares[rank[i].index]++;
  return shares;
}

function money(text, integerOnly) {
  if (text.includes('@')) return invalid();
  if (/\bminor units?\b/.test(text) && !/[$]|\b(?:usd|eur|gbp|cents?)\b/.test(text)) {
    return check('Which currency does the amount use? Give the currency code and whether the amount is in major or minor units.');
  }
  text = text.replace(/^(?:what is |what's |calculate |how much is |a (?=\d+-piece))/, '')
    .replace(/^(?:field says )?unit price in minor units[.:] /, '')
    .replace(/ (?:altogether|in total)(?:\. usd)?(?:\. what do i type)?$/, '');
  const amounts = [];
  let currency;
  const template = text.replace(/(?:\$|\b(?:usd|gbp|eur)\s*)(\d+(?:\.\d+)?)|\b(\d+) (?:(usd|eur|gbp) )?(?:cents?|minor units?)\b/g, (raw, major, minor, code) => {
    code = (code ?? (minor || raw.startsWith('$') ? 'usd' : raw.slice(0, 3))).toUpperCase();
    if (code === 'GBP' && raw.includes('cent')) return 'invalid';
    if (currency && currency !== code || major?.split('.')[1]?.length > 2) return 'invalid';
    currency = code;
    const [whole, fraction = ''] = (major ?? '0').split('.');
    amounts.push(minor ? BigInt(minor) : BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0')));
    return '@';
  });
  if (template.includes('invalid') || /\d,\d{3}\b/.test(text)) return invalid();
  if (!amounts.length) return null;
  const adjustment = template.match(/^(?:rebate|discount) (?:of )?(\d+(?:\.\d{1,2})?)(?:%| percent) on (?:goods worth )?@(?:[.,]? (?:then )?(?:add|plus) @ (?:handling|shipping|freight|postage))?(?:,? no tax)?(?:[.,] (?:payable cents|total cents|amount due))?$/);
  if (amounts.length > 1 && !adjustment && !template.includes('including')) return null;
  const [amount, fee = 0n] = amounts;
  const format = n => `${currency} ${n / 100n}.${String(n % 100n).padStart(2, '0')}`;
  const unit = currency === 'USD' ? 'cents' : 'minor units';
  const units = n => n === 1n ? unit.slice(0, -1) : unit;
  if (/^(?:convert )?@ (?:in|to) (?:cents|minor units|dollars|major units|usd|eur|gbp)$/.test(template)
    || /^how many (?:cents|minor units) (?:are )?in @$/.test(template)) {
    const target = template.match(/(usd|eur|gbp)$/)?.[1];
    if ((target && target.toUpperCase() !== currency) || (currency !== 'USD' && template.includes('dollars')) || (currency === 'GBP' && template.includes('cents'))) return invalid();
    return result(`${format(amount)} equals ${amount} ${units(amount)}.`);
  }
  const discount = adjustment ?? template.match(/^(?:apply |take )?(\d+(?:\.\d{1,2})?)(?:%| percent) (?:discount (?:on |off )?|off )@(?:[.,] (?:payable|total)(?: cents)?)?$/)
    ?? template.match(/^@ (?:with |less |minus |after )?(\d+(?:\.\d{1,2})?)(?:%| percent) (?:discount|off)$/);
  if (discount) {
    const [whole, fraction = ''] = discount[1].split('.');
    const rate = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'));
    if (rate > 10000n) return invalid();
    const exact = amount * (10000n - rate);
    const payable = (exact + 5000n) / 10000n + fee;
    if (integerOnly && /\bcents\b/.test(text) && currency === 'USD') return result(payable);
    const charge = fee ? ` plus ${format(fee)}` : '';
    return result(`${format(amount)} less ${discount[1]}%${charge} = ${format(payable)} payable (${payable} ${units(payable)}).` +
      (exact % 10000n ? ' The payable total is rounded half up to the nearest minor unit.' : ''));
  }
  const weighted = template.match(/^(?:allocate|split) (?:freight )?@(?: freight)? (?:by weight|across|between) (\d+(?:\s*(?:,|and|:)\s*\d+)+)(?: kg)?$/);
  if (weighted) {
    const weights = weighted[1].split(/\s*(?:,|and|:)\s*/).map(BigInt);
    if (weights.includes(0n) || weights.length > 20) return invalid();
    return result('proportional shares in input order are ' + allocateFreight(amount, weights).map(format).join(', ') +
      '. Total ' + format(amount) + '. Extra minor units go to the largest fractional shares, ties first to last.');
  }
  const split = template.match(/^(?:split |allocate |divide )?(?:freight )?@(?: freight)? (?:equally )?(?:for|among|between|across|by) (\d+)(?: units?| items?| shipments?| orders?| boxes?)?(?:[.,] (?:unit price|how much each|price per unit))?$/)
    ?? template.match(/^(\d+)(?:-piece)? [a-z]+ costs? @(?: including @ (?:freight|shipping|postage))?(?:[.,] (?:excluding (?:freight|shipping|postage), )?(?:how many cents per [a-z]+|price per [a-z]+ in cents|unit price|how much each))?$/);
  if (!split) return null;
  if (template.includes('excluding') && amounts.length !== 2) return check('How much freight is included in the total?');
  if (amounts.length === 2 && !template.includes('excluding')) return check('Should the unit price include or exclude freight?');
  const count = BigInt(split[1]);
  if (!count || fee > amount) return invalid();
  const total = amount - fee, each = total / count, extra = total % count;
  return result(`${format(total)} ÷ ${count} = ${each} ${units(each)} each` + (extra
    ? ` with ${extra} ${units(extra)} left over. Allocate ${format(each + 1n)} to ${extra} and ${format(each)} to ${count - extra} to preserve the total.`
    : ` (${format(each)}).`));
}

export function calculationReply(question) {
  let text = question.trim().toLowerCase().replace(/[?.!]+$/, '').replace(/\s+/g, ' ');
  if (!/\d/.test(text)) return null;
  const format = /(?:[.?] | as )(?:one |a single )?integer(?: only)?$/;
  const integerOnly = format.test(text);
  text = text.replace(format, '').replace(/[?.]$/, '');
  const monetary = /[$%]|\b(usd|eur|gbp|cents?|freight|discount|minor units?)\b/.test(text);
  if (monetary) {
    const reply = money(text, integerOnly);
    if (reply) return reply;
    if (/\b(?:convert|in cents|to cents|to dollars|major units)\b/.test(text)) return invalid();
    if (/%|\b(rebate|discount|freight|postage|altogether|total cost|shipping fee)\b/.test(text)
      || /\d+ [a-z]+ (?:costs?|for) |(?:[$]|usd )\d+(?:\.\d+)? for (?:\d+|two|three|four|five|six|seven|eight|nine|ten)\b/.test(text)) {
      return check('Give the total and quantity, and specify any discount or freight separately. For example, “Split USD 12.50 across 5 units”.');
    }
    return null;
  }
  const reply = transfer(text, integerOnly) ?? inventory(text);
  if (reply) return reply;
  if (/\b(damaged|returned|usable|reserved|on hand|still owe|still due)\b/.test(text)
    && /\d+\D+\d/.test(text) && !/\b(po|line|from|order number|shipment number)\b/.test(text)) {
    return check('Give one count per category for the same item, for example “50 on hand, 4 damaged, 8 reserved”. Keep damaged and returned counts separate.');
  }
  return null;
}
