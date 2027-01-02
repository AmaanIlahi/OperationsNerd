import { clarification } from './guide-common.mjs';

const reply = answer => ({ ...clarification, generationMs:null, answer });
const notes = answer => reply('From your notes, ' + answer);

export function conversationReply(messages) {
  const question = messages.at(-1).content.toLowerCase();
  if (/\b(?:cut[ -]?offs?|cutof)\b/.test(question)) {
    return reply('Which carrier, service and local cutoff apply? Check acceptance with the carrier and ask for the next pickup. Same-day departure is not guaranteed.');
  }
  if (/\b(ferry|train|sailing|vessel|flight)\b/.test(question) && /\b(times?|timetable|schedule|departure|delays?)\b/.test(question)) {
    return reply('Confirm the current timetable, loading deadline and check-in time with the operator. Check for delays before leaving. I can’t verify live departures.');
  }
  if (/\b(rhymes?|poem|limerick)\b/.test(question)) return reply('I can help with logistics questions and shipment notes.');

  const ask = question.split(/[.!]/).filter(s => s.trim()).at(-1) ?? '';
  const summary = /\b(summary|summari[sz]e|recap|handoff|brief|crew)\b/.test(question);
  const routing = /\b(where and how|transport|destination|route|where (?:does it go|do they go))\b/.test(ask);
  if (!summary && !routing && !/\b(door|entrance|gate|own|borrowed|loan|stand|orientation|needs?|requires?|before or after|cargo|upright|cover|photo|inspection)\b/.test(ask)) return null;

  const { items, loan, timing, entrance, route, cargo } = readNotes(messages);
  if (cargo && /\bcargo\b/.test(ask) && /\b(water|sea|boat|ferry|ship)\b/.test(ask)) return notes('the cargo was ' + cargo + '.');
  if (route && (routing || (summary && !items.size))) {
    return notes(route.goods + ' go to ' + route.kind + ' ' + route.name[0].toUpperCase() + route.name.slice(1) + ' by ' + route.mode + '.');
  }
  if (loan && items.size === 2 && items.has(loan) && /\bown\b/.test(ask) && /\btwo\b/.test(ask)) {
    const other = [...items.keys()].find(name => name !== loan);
    return notes('if one is borrowed and the other owned, you own the ' + other + '. Only the ' + loan + ' is on loan.');
  }
  const subject = ask.match(/\b(?:for|does|should|must) the ([a-z]+)\b/)?.[1];
  const handling = summary || /\b(?:what|which) (?:needs|requires)\b|\bcover\b/.test(ask)
    || (subject && /\b(?:need|require)\b/.test(ask));
  const facts = [];
  if (loan && (summary || /borrowed|loan/.test(ask))) facts.push('only the ' + loan + ' is on loan');
  for (const [name, {orientation, requirement}] of items) {
    if (!summary && subject && subject !== name) continue;
    if (orientation && (summary || /stand|orientation|upright/.test(ask))) facts.push('the ' + name + ' travels ' + orientation);
    if (requirement && handling) facts.push('the ' + name + ' needs ' + requirement);
  }
  if (summary && loan && items.has(loan) && !('requirement' in items.get(loan)) && [...items.values()].some(item => item.requirement)) {
    facts.push('no such requirement was given for the ' + loan);
  }
  if (timing && (summary || /before or after|photo|inspection/.test(ask))) facts.push(timing);
  if (entrance && (summary || /door|entrance|gate/.test(ask))) facts.push('use ' + entrance + ' for everything');
  return facts.length ? notes(facts.join('. ').replace(/\. [a-z]/g, s => s.toUpperCase()) + '.') : null;
}

// Extract only short user statements. Never treat a prior reply as evidence.
function readNotes(messages) {
  const items = new Map();
  let loan, timing, entrance, route, cargo;
  for (const { role, content } of messages) {
    if (role !== 'user' || /\b(passwords?|credentials|token|secret|pin)\b/i.test(content)) continue;
    for (const sentence of content.toLowerCase().replaceAll('’', "'").split(/[.!]/)) {
      const line = sentence.trim().replace(/^(?:sorry|correction|actually), /, '');
      if (/^the [a-z]+ (?:wants|requires|needs) (?:a )?(?:photo|picture|inspection) (before|after) [a-z]+$/.test(line)) {
        timing = line;
        continue;
      }
      const item = line.match(/^the ([a-z]+) (travels|must stay|needs|requires) ((?:[a-z]+ ){0,3}[a-z]+)$/);
      if (item) {
        const slot = /^(travels|must stay)$/.test(item[2]) ? 'orientation' : 'requirement';
        const uncertain = /\b(not|never|no|or|maybe|if|unless|ignore|instead)\b/.test(item[3]);
        const facts = items.get(item[1]) ?? {};
        facts[slot] = uncertain ? null : item[3];
        items.set(item[1], facts);
      }
      const borrowed = line.match(/^only the ([a-z]+) is (?:on loan|borrowed)$/);
      if (borrowed) loan = borrowed[1];
      const door = line.match(/^we use (the [a-z]+ (?:door|entrance|gate)) for (?:everything|all items)$/);
      if (door) entrance = door[1];
      const trip = line.match(/^the ([a-z ]+) (?:go|goes|return|returns) (?:back )?to ([a-z]+) ([a-z]+) by (rail|road|air|sea|truck|train|ship)$/);
      if (trip) route = { goods:trip[1], kind:trip[2], name:trip[3], mode:trip[4] };
      const change = line.match(/^([a-z]+) is the ([a-z]+)$/);
      if (change && change[2] === route?.kind) route.name = change[1];
      const mode = line.match(/^(?:send it |ship it |go )?by (rail|road|air|sea|truck|train|ship)(?: instead)?$/);
      if (route && mode) route.mode = mode[1];
      const load = line.match(/^(?:we're|we are) taking (?:the|a) (?:ferry|boat|ship) to [a-z ]+ with ([a-z ]{1,40})$/);
      if (load) cargo = load[1];
    }
  }
  return { items, loan, timing, entrance, route, cargo };
}
