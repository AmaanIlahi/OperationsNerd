import library from '../docs/standalone/local-ai/logistics.1.json' with {type:'json'};

export const topics = library.topics.map(topic => ({...topic, scope:'education'}));

const normalize = value => ' ' + value.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim() + ' ';
// Require independent clues before suggesting a topic on an uncertain match.
// These hints can explain concepts offline. They never identify a live record.
const clues = [
  ['dimensional-weight', /\b(parcel|box|package|freight)\b/, /\b(size|volume|dimensions|space)\b/, /\b(charges?|costs?|prices?|pricing|weighs|kilos|weight)\b/],
  ['serial-number', /\b(code|number|identifier)\b/, /\b(single|unique|one)\b/, /\b(device|item|product|unit)\b/],
  ['cycle-count', /\b(count|counting)\b/, /\b(shelf|section|aisle|bin)\b/, /\b(daily|each|every|regularly|rotate)\b/],
  ['fefo', /\b(expire|expires|expiry|go bad|spoil)\b/, /\b(first|earliest|soonest|closest)\b/],
  ['safety-stock', /\b(cushion|buffer|extra|spare)\b/, /\b(stock|units|inventory)\b/, /\b(shortage|late|delays|surprise|unexpected)\b/],
  ['packing-list', /\b(list|lists|document|paper)\b/, /\b(inside|contents|contains)\b/, /\b(box|carton|parcel|shipment)\b/],
  ['proof-of-delivery', /\b(show|prove|evidence|proof)\b/, /\b(driver|courier|carrier)\b/, /\b(delivered|handed over|dropped off)\b/],
];

export function suggestedLesson(question, concise) {
  const text = normalize(question);
  const matches = clues.filter(([, ...patterns]) => patterns.every(pattern => pattern.test(text)));
  if (matches.length !== 1) return null;
  const topic = topics.find(entry => entry.id === 'learn.' + matches[0][0]);
  return {...lesson([topic], concise), checkedLabel:'Related logistics topic'};
}

export function lesson(matches, concise = false) {
  return {
    answer: matches.map(topic => '**' + topic.title + '** — ' + topic.summary).join('\n\n'),
    steps: concise || matches.length > 1 ? [] : [matches[0].example],
    sources: matches.map(({id,title}) => ({id,title})), workspace:null, checked:true,
    checkedLabel:'Logistics basics', generationMs:null,
  };
}

// Match complete terms. A word inside a record question must not replace
// a missing-field warning, receipt check or other specific request.
const terms = new Map();
for (const topic of topics) {
  for (const alias of [topic.title, ...topic.aliases]) {
    const key = normalize(alias).trim();
    if (!key || (terms.has(key) && terms.get(key) !== topic)) throw new Error('Conflicting knowledge alias: ' + key);
    terms.set(key, topic);
  }
}

function term(value) {
  const key = value.trim();
  return terms.get(key) ?? terms.get(key.replace(/^(?:a|an|the) /, ''));
}

export function lookup(question, previous, concise) {
  const text = normalize(question).trim();
  if (/^(example|give me an example|show me an example|for example|why does that matter)$/.test(text)) {
    const topic = topics.find(t => previous?.startsWith('**' + t.title + '** — ' + t.summary));
    if (topic) return {...lesson([topic]), answer:topic.example, steps:[]};
  }
  if (/\bpacking (?:list|slip)\b/.test(text) && /\b(money|bill|billing|pay|payment|invoice)\b/.test(text)) {
    return lesson([term('packing list'), term('invoice')], concise);
  }
  if (/\b(expiry|expire[sd]?|expiration|use by)\b/.test(text)
    && /\b(pick|rotate|rotation|use|prioritize)\b/.test(text) && /\b(earlier|first|sooner|before|soonest)\b/.test(text)) {
    const reply = lesson([term('fefo')], concise);
    return {...reply, answer:reply.answer + ' This reduces waste, even when the batch arrived more recently.'};
  }
  const target = text.replace(/^(?:(?:can|could) you |please )?(?:what (?:is|are|s|does)|whats|explain|define|tell me about|teach me|meaning of|how do i calculate|how does|compare) /, '')
    .replace(/^(?:the )?difference between /, '')
    .replace(/ (?:mean|stand for|work|please|in simple terms|in logistics|in plain english)$/, '');
  // Purchasing uses these two labels for specific quantities on the same line.
  if (/\breserved\b/.test(target) && /\binbound\b/.test(target)) return null;
  const single = term(text) ?? term(target);
  if (single) return lesson([single], concise);
  for (const separator of [' vs ', ' versus ', ' and ', ' or ']) {
    const parts = target.split(separator);
    if (parts.length !== 2) continue;
    const pair = parts.map(term);
    if (pair.every(Boolean)) return lesson([...new Set(pair)], concise);
  }
  return null;
}
