import { receiptIssues, receiptOutcomes, receiptStages, receivingHelp } from '../src/domain/receiving-guide.ts';
import { incomingGoods, asksForCheck, asksNext, checkedHelp, guideText, helpForm, mentions as contains } from './local-guide-help.mjs';
const topics = [
  ['recovery', 'receiving.retry', ['did it go through', 'try again', 'retry', 'did it save', 'did this save', 'did this receipt save', 'save status', 'submit again', 'timed out', 'timeout', 'duplicate', 'refresh failed']],
  ['reference', 'receiving.record-delivery', ['same reference', 'new reference', 'reuse', 'another reference', 'different reference', 'delivery reference', 'document reference']],
  ['splits', 'receiving.reservation-splits', ['allocation id', 'allocation number', 'reservation splits', 'set aside']],
  ['next', 'receiving.record-delivery', ['package came in', 'arrived today', 'receiving', 'received portion', 'approved po line', 'units arrived', 'delivery arrived', 'goods arrived', 'physical quantity', 'record delivery', 'record this delivery', 'receive delivery', 'record a receipt', 'record a delivery', 'receive a delivery']],
];

function receiptForm(value) {
  if (value?.workflow !== 'receiving' || !receiptStages.includes(value.stage)) return undefined;
  return { workflow: value.workflow, stage: value.stage,
    outcome: receiptOutcomes.includes(value.outcome) ? value.outcome : undefined,
    issue: receiptIssues.includes(value.issue) ? value.issue : undefined };
}

export function receivingReply(page, question, help, articles, pickedArticle) {
  if (page !== '/purchasing.html') return null;
  const form = receiptForm(helpForm(help, 'receiving'));
  const text = guideText(question);
  const arrival = incomingGoods(text);
  const receiving = arrival || contains(text, ['package came in', 'receipt', 'receiving', 'receive', 'delivery', 'received portion', 'approved po line', 'goods arrived', 'units arrived', 'units physically arrived']);
  const active = Boolean(form) && help?.active === 'receiving';
  const match = topics.find(([topic, id, phrases]) =>
    (receiving && (contains(text, phrases) || (topic !== 'reference' && contains(text, articles.find(article => article.id === id)?.aliases ?? []))))
    || (topic === 'recovery' && receiving && contains(text, ['did', 'has', 'was']) && contains(text, ['save', 'saved', 'posted']))
    || (topic === 'splits' && contains(text, phrases))
    || (topic === 'recovery' && active && contains(text, [...phrases, 'what did i do wrong', 'why did it fail']))
  );
  const next = help?.focus === 'receiving' || arrival || (active && (asksNext(text) || asksForCheck(text)));
  const selected = match ?? topics.find(([topic, id]) => topic !== 'reference' && id === pickedArticle)
    ?? (next && form ? topics.at(-1) : null);
  if (!selected) return null;
  const [topic, id] = selected;
  const recovery = form?.outcome === 'uncertain' || form?.outcome === 'reference-conflict'
    || (topic === 'next' && form?.outcome === 'saved-refresh-failed');
  return checkedHelp(articles, recovery ? 'receiving.retry' : id, {
    ...receivingHelp(topic, help?.depth === 'concise' ? 'concise' : 'guided', form),
    href: form?.outcome === 'saved' && topic === 'next' ? '/shipments.html' : undefined,
    recordBound: Boolean(form?.outcome), checkedLabel: 'Receiving guide', helpWorkflow: 'receiving',
  });
}
