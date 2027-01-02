import { clarification, workspaces } from './guide-common.mjs';

import { mentions } from '../src/domain/guide-language.ts';
export { guideText, mentions, asksForCheck } from '../src/domain/guide-language.ts';

export const asksNext = text => /\b(?:finished|done|saved|completed) (?:that|it|this|the last step)\b|\b(?:lost|stuck|confused) (?:here|again|already)\b|\b(?:where|how) (?:can|do|should) (?:i|we) (?:begin|continue|go from here|get started)\b/.test(text) || /^(hi|hey|hello|help|next|done|start|i m lost|i m stuck|what now|what do i do|where to start|and then)$/.test(text.trim()) || mentions(text, [
  'what next', 'what s next', 'what should i do next', 'what do i do now', 'what do i do next',
  'now what', 'next step', 'what should i do first', 'where do i start', 'how do i start',
  'where should i start', 'walk me through my first order', 'i m new', 'first time here',
  'where am i', 'how far along', 'what is left to do', 'what s left to do', 'what have i missed',
  'talk me through', 'i don t understand this', 'i don t know anything about logistics', 'i know nothing about logistics', 'never used this', 'never used anything like this',
  'no idea where to start', 'no clue where to start', 'i have no idea what to do', 'no idea what i m doing', 'i don t know where to start',
  'show me around', 'walk me through this', 'i m a beginner', 'where was i', 'where am i up to',
  'i skipped a step', 'i missed a step', 'what did i miss', 'what comes next', 'what do i click', 'what do i do here', 'what do i do first', 'i just signed up',
]);
export const helpForm = (help, workflow) => Array.isArray(help?.forms)
  ? help.forms.slice(0, 4).find(form => form?.workflow === workflow)
  : undefined;

export function checkedHelp(articles, source, options) {
  const article = articles.find(guide => guide.id === source);
  if (!article) return null;
  const { href, ...content } = options;
  return { ...clarification, ...content, checked: true, generationMs: null,
    workspace: href ? { href, label: workspaces[href].label } : null,
    sources: [{ id: article.id, title: article.title }] };
}

const correction = text => mentions(text, ['cancel', 'mistake', 'wrong', 'return', 'refund', 'missing', 'already shipped', 'didn t', 'never', 'hasn t', 'not yet', 'has not', 'returning', 'wants to cancel', 'wants to return', 'wants a refund', 'wants to change', 'wants to know']);
export const customerRequest = text => !correction(text) && (
  /\b(?:customer|client|buyer|someone|somebody)\b(?: \w+){0,3} (?:wants|ordered|asked for|placed an order|needs)\b/.test(text)
  || mentions(text, [
    'sold my first', 'i just sold', 'placed an order with me',
  ]));
export const incomingGoods = text => !correction(text) && (
  /\b(?:suppliers?|vendors?|truck|driver)\b(?: \w+){0,3} (?:dropped off|brought|delivered|unloaded)\b/.test(text)
  || /\b(?:boxes|goods|delivery|stock|cartons|pallets)\b(?: \w+){0,2} (?:arrived|came in|turned up|showed up)\b/.test(text)
);
export const sendGoods = text => !correction(text) && /\b(?:send|ship|mail) (?:\w+ ){0,5}to (?:my |the |a )?(?:customer|client|buyer)\b/.test(text);
