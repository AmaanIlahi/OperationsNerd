import { parseMoney } from '../src/domain/validate.ts';
export const workspaces = {
  '/business.html': { label: 'Business setup & records', scope: 'persistent-ui' },
  '/purchasing.html': { label: 'Purchasing', scope: 'persistent-ui' },
  '/shipments.html': { label: 'Shipping', scope: 'persistent-ui' },
};

export function formSnapshot(forms) {
  if (!Array.isArray(forms)) return [];
  return forms.slice(0, 8).filter(form => typeof form?.id === 'string' && /^[a-z][a-z0-9-]{0,63}$/.test(form.id)
    && typeof form.submit === 'string' && form.submit.trim() && Array.isArray(form.fields)).map(form => ({
    id: form.id, submit: form.submit.trim().slice(0, 70),
    fields: form.fields.filter(field => typeof field?.name === 'string' && field.name.trim()
      && typeof field.required === 'boolean').slice(0, 16).map(field => ({
      name: field.name.trim().slice(0, 70), required: field.required,
      ...(field.format === 'minor-money' ? { format: field.format } : {}),
      ...(field.required && field.unavailable === true ? { unavailable: true } : {}),
    })),
  })).filter(form => form.fields.length);
}

const wholeDollars = { a: '1', one: '1', two: '2', three: '3', four: '4', five: '5',
  six: '6', seven: '7', eight: '8', nine: '9', ten: '10' };
const usdAmount = /(?:\bUSD\s*|\$\s*)(\d+(?:\.\d{1,2})?)(?![\d,]|\.\d)|(\b\d+(?:\.\d{1,2})?|\b(?:a|one|two|three|four|five|six|seven|eight|nine|ten))\s+dollars?\b/gi;

export function checkedMoneyEntry(forms, question) {
  if (!/\b(price|cost|minor units?|per (?:item|unit)|each)\b/i.test(question)) return null;
  if (/\b(discount|tax|total|markup|shipping fee|CAD|AUD|NZD|GBP|JPY|EUR)\b/i.test(question)) return null;
  const fields = [...new Set(forms.flatMap(form => form.fields)
    .filter(field => field.format === 'minor-money').map(field => field.name))];
  if (!fields.length) return null;
  if (/\bdollars?\b.*\bcents?\b/i.test(question)) {
    return { answer: 'What is the price for one item in USD? Write it as one amount, such as $2.50.', steps: [] };
  }
  const amounts = new Set();
  for (const match of question.matchAll(usdAmount)) {
    if (/[-\d.,]/.test(question[match.index - 1] ?? '')) continue;
    const amount = (match[1] ?? match[2]).toLowerCase();
    try { amounts.add(parseMoney(wholeDollars[amount] ?? amount)); }
    catch { return null; }
  }
  if (!amounts.size) return null;
  const normalized = question.toLowerCase();
  const named = fields.filter(name => normalized.includes(name.toLowerCase().split(/\s+\(|\s+in minor units/i)[0]));
  const unitPrices = fields.filter(name => /unit price/i.test(name));
  const candidates = named.length ? named : unitPrices.length && /\b(price|each|per unit)\b/i.test(question) ? unitPrices : fields;
  if (amounts.size > 1 || candidates.length > 1) {
    return { answer: amounts.size > 1 ? 'Which USD amount should I convert?' : `Which field should use this amount: ${candidates.join(' or ')}?`, steps: [] };
  }
  const [cents] = amounts;
  const formatted = `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`;
  return {
    answer: `USD ${formatted} equals ${cents} cents. Check that the record uses USD.`,
    steps: [`Enter **${cents}** in **${candidates[0]}**.`],
  };
}

export const clarification = {
  answer: 'Are you trying to enter an order, buy or receive goods, or ship to a customer? You can also ask “What next?” for this screen.',
  steps: [], sources: [], workspace: null, checked: false,
};
