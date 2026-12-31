import { conversationReply } from './guide-conversation.mjs';
import { basicsReply } from './local-guide-basics.mjs';
import { workspaceReply } from './local-guide-workspaces.mjs';
import { receivingReply } from './local-guide-receiving.mjs';
import { checkedMoneyEntry, clarification } from './guide-common.mjs';
import { lookup } from './logistics-library.mjs';

export function builtInAnswer(page, messages, help, articles, forms, picked) {
  const question = messages.at(-1).content;
  if (!picked && !help?.focus) {
    const learning = lookup(question, messages.at(-2)?.content, help?.depth === 'concise');
    if (learning) return learning;
    const price = checkedMoneyEntry(forms, question);
    if (price) return { ...clarification, ...price, checked: true, checkedLabel: 'Checked price' };
    const conversation = conversationReply(messages);
    if (conversation) return conversation;
    const basic = basicsReply(page, question, help, articles, forms);
    if (basic) return basic;
  }
  if (!help?.focus || help.focus === 'receiving') {
    const receipt = receivingReply(page, question, help, articles, picked);
    if (receipt) return receipt;
  }
  return workspaceReply(page, question, help, articles, picked, forms);
}
