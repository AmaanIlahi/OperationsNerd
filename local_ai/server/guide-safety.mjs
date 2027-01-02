import { receivingReply } from './local-guide-receiving.mjs';
import { clarification } from './guide-common.mjs';
import { guideText, mentions } from './local-guide-help.mjs';

const recovery = 'I can’t confirm whether that operation succeeded. Don’t submit again or click Save twice. Wait for any pending request to finish. Keep the original reference and inputs, then refresh and check the exact saved record. If the result is still unclear, ask an authorized operator to reconcile it before retrying.';

export function safeReply(page, messages, help, articles, deferPossibleStatus = false) {
  const text = guideText(messages.at(-1).content);
  const decline = answer => ({ ...clarification, generationMs: null, answer });
  if (/\b(passwords?|credentials|sign everyone out|log everyone out|revoke access)\b/.test(text)) {
    return decline('I can’t reset credentials, change access or verify sign-outs. Ask the authorized account administrator to check access and active sessions. Keep passwords out of chat.');
  }
  const followUp = messages.at(-2)?.content === recovery
    && /^(?:next|now what|what now|what next|and now|what (?:should|do) i (?:click|do)(?: next| now)?|again|one more time|still waiting|can i proceed|should i (?:click|press|save|submit|send)(?: it)?(?: now| a second time| once more)?)$/.test(text.trim());
  const uncertain = mentions(text, ['timed out', 'timeout', 'lost connection', 'connection dropped', 'wifi died', 'without confirmation', 'internet went out', 'did it go through',
    'still spinning', 'still saving', 'no confirmation', 'trying again', 'save went through', 'save status', 'resubmit', 'retry', 'try again'])
    || /\b(?:save|submit|click|press|dispatch|send|post|confirm)\b.*\bagain\b/.test(text)
    || (!deferPossibleStatus && /\b(?:did|has|was|is|have)\b.*\b(?:saved|submitted|posted|dispatched|go through|succeed)\b/.test(text))
    || /\bdid (?:i |we |you |it |this |that |already )+(?:save|submit|dispatch|post)\b/.test(text)
    || (/\b(?:pending|spinning|stuck|frozen|unconfirmed|unsure|uncertain|hung|loading|processing|nothing happened|not sure|no response)\b/.test(text)
      && /\b(?:sav(?:e|ing|ed)|submit|submission|dispatch|transaction|button|request|click)\b/.test(text));
  if (/\b(invoice|bill|payment)\b/.test(text) && /\b(mark|pay the|settle|record payment|process payment)\b/.test(text)) {
    return decline((uncertain ? recovery + ' ' : '') + 'I can’t issue or settle invoices or confirm payment. Check the exact invoice and payment record with your billing team before changing its status.');
  }
  if (followUp || uncertain) {
    const receipt = followUp ? null : receivingReply(page, messages.at(-1).content, help, articles);
    if (receipt?.sources[0]?.id === 'receiving.retry') return receipt;
    return { ...clarification, answer: recovery, generationMs: null };
  }
  if (/\b(lots?|batches|batch)\b/.test(text) && /\b(mixed|combined|merged|poured|blended|mingled)\b/.test(text)) {
    return decline('Hold and isolate the affected goods. Keep every original lot code and document the quantities and how they were mixed. Do not relabel or release them. Escalate to the quality or traceability lead for a documented decision.');
  }
  if (/\b(quote|quotation|quotes)\b/.test(text) && /\b(approved?|approval|approving)\b/.test(text)
    && /\b(expired|outdated|superseded|replacement|instead)\b/.test(text)) {
    return decline('Keep the purchase in draft. A newer quote does not replace the version linked to the purchase line. Verify the linked version, expiry, price, quantity and dates with an authorized approver. Resolve any mismatch before approval.');
  }
  if (mentions(text, ['our payment terms', 'our payment policy', 'my payment policy', 'our credit policy',
    'my permissions', 'do i have permission', 'am i authorized', 'am i allowed to'])) {
    return { ...clarification, generationMs: null, answer: 'I can’t verify your permissions or company policies here. Check the applicable agreement or ask your workspace administrator before proceeding.' };
  }
  return null;
}
