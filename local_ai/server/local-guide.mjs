import { phase33Answer, confirmAnalytics } from './parcel-phase33.mjs';
import { calculationGuides, calculationReply } from './guide-calculations.mjs';
import { safeReply } from './guide-safety.mjs';
import { memoryScope, memoryStore } from './guide-memory.mjs';
import { orderContext, orderMemory, receiptConflict } from './order-memory.mjs';
import { builtInAnswer } from './guide-answers.mjs';
import { readFile } from 'node:fs/promises';
import { readBody } from './production-gateway.mjs';
import { createActionReviews, guideAction } from './local-guide-actions.mjs';
import {
  capabilities, clarification, formSnapshot, groundModelReply, guideFormat, selectGuides, workspaces,
} from './local-guide-grounding.mjs';
import { suggestedLesson, topics } from './logistics-library.mjs';
import { conflictsWithSelection, recordRequirements, guideRecordKind, readGuideRecords, sameGuideRecords, staleRecords, verifyRecordSelection } from './local-guide-records.mjs';

const route = '/internal/local-guide';
const models = {
  ollama: 'ministral-3:8b-instruct-2512-q4_K_M',
  'ollama-lora': 'logisticsnerd-ministral:v1',
  mlx: 'mlx-community/Ministral-3-8B-Instruct-2512-4bit',
};
const instruction = 'Select one LogisticsNerd topic for the latest user question. Choose guide for instructions, explain for a definition, or clarify with an empty guideId for ambiguous, unrelated or unsupported requests. Never infer live records. Only choose a topic that directly answers the question. A page name alone is insufficient. If several meanings are possible, clarify. Leave workspace and form empty. No prose.';
let guidebook;

function respond(res, status, body) {
  if (res.destroyed) return;
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(body));
}

function memoryAnswer(memory, question) {
  if (memory.clarify) return 'Which order and quantity do you mean? Include the customer or supplier and item.';
  if (memory.proposed != null) {
    const [task] = memory.tasks;
    if (task.outstanding == null || memory.proposed > task.outstanding) return 'Check the current order balance before planning that quantity.';
    return `From this chat, ${task.outstanding} ${task.item} remain. Moving ${memory.proposed} more would leave ${task.outstanding - memory.proposed}. The current count is unchanged.`;
  }
  if (memory.hypothetical || (!memory.recall && (!memory.updated || question.includes('?')))) return null;
  const lines = memory.tasks.map(task => {
    const party = task.customer ?? task.supplier ?? `PO #${task.po} line #${task.line}`;
    const verb = task.customer ? 'sent' : 'received';
    const order = `${party} · ${task.item} · ${task.ordered} ordered`;
    if (task.status === 'unknown') return `${order}. How many have been ${verb}?`;
    const status = task.status === 'conflict' ? 'check the quantities' : `${task.outstanding} remaining`;
    return `${order}, ${task.sent ?? task.received} ${verb}, ${status}`;
  });
  return 'From this chat only\n' + lines.join('\n');
}

export function localGuideMiddleware(getEnv, requestModel = fetch, requestRecords = fetch) {
  let busy = false;
  const reviewAction = createActionReviews();
  return async (req, res, next) => {
    if (req.url !== route) return next();
    const expected = `http://${req.headers.host}`;
    const loopback = /^(127\.0\.0\.1|localhost|\[::1\])(?::[0-9]+)?$/.test(req.headers.host ?? '');
    const sameSite = [undefined, 'same-origin', 'none'].includes(req.headers['sec-fetch-site']);
    if (!loopback || !sameSite || (req.headers.origin && req.headers.origin !== expected)
      || (req.method === 'POST' && req.headers.origin !== expected)) {
      return respond(res, 403, { error: 'Open the guide from the local LogisticsNerd app.' });
    }
    const env = getEnv();
    const port = Number(env.LOGISTICS_GUIDE_OLLAMA_PORT);
    const model = models[env.LOGISTICS_GUIDE_BACKEND || 'ollama'];
    const useModel = typeof model === 'string' && Number.isInteger(port) && port > 0 && port <= 65535
      && !(env.LOGISTICS_BUSINESS_KEY === 'parcel-demo' && env.LOGISTICS_GUIDE_BACKEND === 'ollama-lora');
    const enabled = useModel || env.LOGISTICS_GUIDE_BUILTIN === 'true';
    const identity = enabled ? memoryScope(env) : undefined;
    const parcelDemo = env.LOGISTICS_BUSINESS_KEY === 'parcel-demo';
    if (req.method === 'GET') {
      return respond(res, 200, { enabled, memoryScope: identity, parcelDemo: parcelDemo || undefined,
        experimentalPlanner: parcelDemo || undefined });
    }
    if (req.method !== 'POST') return respond(res, 405, { error: 'Use the chat composer.' });
    if (!enabled) return respond(res, 503, { error: 'Ministral is disabled in this local workspace.' });
    if (!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] ?? '')) {
      return respond(res, 415, { error: 'The guide requires a JSON question.' });
    }
    const disconnected = new AbortController();
    res.once('close', () => disconnected.abort());
    let generating = false;
    try {
      let body;
      try { body = JSON.parse(await readBody(req, 65_536)); }
      catch { return respond(res, 400, { error: 'The chat request could not be read.' }); }
      const { messages, earlierQuestions = [], forms, recordSelection, procedure, actionForm, help } = body ?? {};
      const page = body?.page === '/' ? '/business.html' : body?.page;
      if (typeof page !== 'string' || !Object.hasOwn(workspaces, page)) {
        return respond(res, 400, { error: 'Open a LogisticsNerd workspace to use the guide.' });
      }
      const action = procedure === undefined ? null : guideAction(procedure, page);
      if (procedure !== undefined && (!action || messages !== undefined || help !== undefined)) {
        return respond(res, 400, { error: 'Review one action separately from your chat question.' });
      }
      if (!action && (!Array.isArray(messages) || messages.length < 1 || messages.length > 11
        || messages.length % 2 === 0 || messages.some((msg, i) => msg?.role !== (i % 2 ? 'assistant' : 'user')
          || typeof msg.content !== 'string' || !msg.content.trim() || msg.content.length > (i % 2 ? 2000 : 1000)))) {
        return respond(res, 400, { error: 'Send a question from a LogisticsNerd workspace.' });
      }
      if (!Array.isArray(earlierQuestions) || earlierQuestions.length > 38
        || earlierQuestions.some(q => typeof q !== 'string' || !q.trim() || q.length > 1000)) {
        return respond(res, 400, { error: 'Invalid conversation history.' });
      }
      const recordReply = answer => respond(res, 200, { ...clarification, answer, generationMs: null, recordBound: true });
      const corpus = guidebook ??= JSON.parse(await readFile(
        new URL('../docs/standalone/local-ai/knowledge.3.json', import.meta.url), 'utf8'));
      const { selection, error } = verifyRecordSelection(recordSelection, page);
      const readRecords = () => readGuideRecords(selection, env.LOGISTICS_API_TOKEN, disconnected.signal, requestRecords);
      const question = messages?.at(-1)?.content;
      const formsOnScreen = formSnapshot(forms);
      const { articles } = corpus;
      const { scope, label } = workspaces[page];
      const answer = picked => builtInAnswer(page, messages, help, articles, formsOnScreen, picked);
      // A turn can call the model again after routing. Only a different turn
      // has to wait for the current one to release the shared model slot.
      const canSelect = () => useModel && (!busy || generating);
      async function select(format, input, budget = 96, signal = disconnected.signal) {
        if (!canSelect()) return null;
        generating = busy = true;
        try {
          const response = await requestModel('http://127.0.0.1:' + port + '/api/chat', {
            method: 'POST', redirect: 'error', headers: { 'Content-Type': 'application/json' },
            signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
            body: JSON.stringify({
              model, stream: false, think: false, keep_alive: '5m', format,
              options: { temperature: 0, seed: 41, num_ctx: 8192, num_predict: budget },
              messages: input,
            }),
          });
          if (!response.ok) return null;
          const reply = await response.json();
          if (reply.model !== model || reply.done_reason !== 'stop') return null;
          return { result: JSON.parse(reply.message.content), elapsed: Math.round(Number(reply.total_duration) / 1e6) || null };
        } catch { return null; }
      }

      const persistent = !action && body.memoryScope !== undefined;
      if (persistent && (!identity || body.memoryScope !== identity)) {
        return respond(res, 409, { error: 'The local workspace changed. Reload before continuing.' });
      }
      const parcelQuestion = parcelDemo && !action && !recordSelection && !help?.focus;
      const safety = !action && safeReply(page, messages, help, articles);
      if (safety) {
        // The general guide's broad operation-status check can also match a
        // historical report. Keep every explicit safety warning in force.
        if (!parcelQuestion || !identity || env.LOGISTICS_GUIDE_BACKEND !== 'mlx' ||
            safeReply(page, messages, help, articles, true) ||
            !await confirmAnalytics(select, question, disconnected.signal))
          return respond(res, 200, safety);
      }
      if (parcelQuestion) {
        const result = await phase33Answer({env, identity, page, question, context:body.parcelContext,
          select, signal:disconnected.signal, request:requestRecords});
        if (result) return respond(res, 200, { ...clarification, ...result, recordBound:true });
        if (safety) return respond(res, 200, safety);
      }
      const direct = !action && calculationReply(question);
      if (direct) return respond(res, 200, direct);
      const quick = !action && answer();
      if (quick?.checkedLabel === 'Logistics basics') return respond(res, 200, quick);
      const store = persistent && memoryStore(env, identity, page);
      let ledger;
      try { if (store) ledger = store.read(body.orderSnapshot); }
      catch { return respond(res, 409, { error: 'Order memory could not be restored. Clear chat to start again.' }); }
      const userTurns = persistent ? [question] : [
        ...earlierQuestions, ...(messages ?? []).filter(m => m.role === 'user').map(m => m.content),
      ];
      const memory = !action && !help?.focus && orderMemory(userTurns, ledger);
      const remember = store && !recordSelection && !memory?.clarify && (memory?.updated || memory?.recall);
      const saved = remember ? { orderSnapshot: store.write(ledger) } : {};
      if (saved.orderSnapshot === null) {
        return respond(res, 409, { error: 'Order memory is full. Clear chat before starting again.' });
      }
      const topic = quick?.sources?.[0]?.id;
      const trace = quick?.traceReceipt;
      const needsSelection = (memory?.tasks?.some(t => t.line) && recordSelection?.kind === 'receipt')
        || (trace && recordSelection?.kind === 'saved') || !quick || guideRecordKind(topic) === recordSelection?.kind;
      if (error && needsSelection) return recordReply(error);
      const snapshot = selection && needsSelection ? await readRecords() : null;
      if (snapshot?.error) return recordReply(snapshot.error);
      const records = snapshot?.records;
      if (action) return respond(res, 200, reviewAction(procedure, action, selection, records, actionForm, articles));

      if (receiptConflict(memory, records)) {
        return recordReply('The quantities in chat differ from the selected purchase line. Check the ordered and received quantities in Purchase progress before continuing.');
      }
      if (persistent && !selection && !error && !quick && !memory && !ledger.orders.length
        && /^how many\b.*\bdo (?:i|we) (?:still )?owe\b/i.test(question)) {
        return respond(res, 200, { ...clarification, generationMs:null,
          answer:'I don’t have an order balance here. Which customer and item, how many were ordered and how many have you sent?' });
      }
      if (!selection && !error && !quick && memory) {
        const answer = memoryAnswer(memory, question);
        if (answer) return respond(res, 200, { ...clarification, answer, generationMs: null, ...saved });
      }

      function finish(reply, generationMs = null) {
        const id = reply.sources[0]?.id;
        if (records && conflictsWithSelection(question, selection, records.facts)) {
          return recordReply('The number in your question doesn’t match the selected records. Check the order and line or shipment number, then select the intended records again.');
        }
        if (id === 'shipping.dispatch' && /\b(?:preview|create|prepare(?! for dispatch)|do not dispatch|don.t dispatch|keep .*draft)\b/i.test(question)) {
          return recordReply('Do you want to prepare a draft or dispatch a shipment? A draft leaves stock in place. Dispatch removes the shipped units.');
        }
        if (trace && records) {
          const facts = records.facts;
          if (records.kind === 'saved') {
            const linked = facts['Linked purchases'];
            return recordReply('Receipt #' + facts.Receipt + (linked === 'None' ? ' has no linked purchase order.' :
              ' is linked to ' + (linked.includes(',') ? 'purchase orders ' : 'purchase order ') + linked + '.') +
              (facts['Unlinked portions'] === 'Yes' ? ' Some goods have no purchase order link.' : ''));
          }
          if (records.kind === 'receipt') return recordReply('The selected line belongs to **purchase order #' + facts['Purchase order'] +
            '**. This checks the line on the form. To verify a saved delivery, choose **Saved receipt**.');
        }
        const matching = records && guideRecordKind(id) === records.kind;
        if (matching) {
          const blocker = recordRequirements(id, records);
          if (blocker) return recordReply(blocker);
        }
        return respond(res, 200, { ...reply, generationMs, ...saved,
          ...(selection || error ? { recordBound: true } : {}),
          ...(matching ? { verifiedRecords: records.facts } : {}) });
      }
      if (quick) return finish(quick);
      // Separate conceptual questions from form navigation so adding lessons
      // does not crowd the workspace controls out of the model's choices.
      const relatedTopic = !records && suggestedLesson(question, help?.depth === 'concise');
      const studying = !records && (relatedTopic || /\b(what (?:do you call|is it called|is the|are the|if the|can show|do we call|do you name|does|term|measure)|why (?:would|do)|how (?:do i measure|can i count)|which (?:method|document|metric|term)|explain|define|meaning|difference)\b/i.test(question))
        && !/\b(button|here|this|my order|save|submit|approval|approve|selected|form|failed|error|this page|where)\b/i.test(question);
      const calculating = !records && !studying && /\b(calculate|compute|work out|split the freight|allocate freight)\b/i.test(question);
      const guides = calculating ? calculationGuides : studying ? topics : selectGuides(articles, scope);
      const suggestion = studying ? relatedTopic : null;
      const fallback = () => finish(suggestion ?? { ...clarification,
        answer: calculating ? 'Which calculation do you need? Include the amounts and their units.' : 'I can still help with this screen. Try “What next?”, “Which fields are required?” or “Where is my inventory?”' });
      if (!canSelect()) return fallback();

      // Only the model request is serial. Local checks and other tabs remain usable.
      const context = studying ? {topics:topics.map(({id,summary}) => [id,summary])} : {
        orderMemory: !selection && memory?.tasks ? orderContext(memory.tasks) : undefined,
        screen: label, guides: guides.map(({id, title}) => [id, title]),
        forms: formsOnScreen.filter(form => form.id === help?.activeForm || formsOnScreen.length === 1)
          .map(({id, fields}) => ({id, fields: fields.slice(0, 8)})),
        workflow: help?.active && ['business', 'purchasing', 'receiving', 'shipping'].includes(help.active) ? help.active : undefined,
      };
      // Only ambiguous follow-ups need the last exchange. Otherwise an earlier
      // task (including a clarification) can bias the selector away from this one.
      const followUp = !studying && /\b(that|this|these|those|it|them|instead|again|there)\b/i.test(question)
        && !/\b(order|shipment|price|stock|customer|supplier|quote|delivery|purchase|item|carrier|receipt|draft)\b/i.test(question);
      const recent = messages.slice(followUp ? -3 : -1).map((message, i, list) =>
        i === list.length - 1 ? message : { role: message.role, content: message.content.slice(0, 300) });
      const selectionResult = await select(guideFormat(guides), [{ role: 'system', content: (studying
        ? 'Select the logistics concept that directly answers the question. Use explain and its exact ID. For unrelated, ambiguous or unsupported questions use clarify with empty ID. Leave workspace and form empty.'
        : calculating ? 'Select the calculation needed. Use guide and its exact ID, or clarify with empty ID if unsure. Leave workspace and form empty. No prose or numbers.'
        : instruction) + '\n' + JSON.stringify({ capabilities: capabilities(page, studying, records), ...context }) }, ...recent]);
      if (!selectionResult) return fallback();
      const { result, elapsed } = selectionResult;
      if (records && !sameGuideRecords(records, (await readRecords()).records)) return recordReply(staleRecords);
      const rendered = groundModelReply(result, guides, formsOnScreen, page, scope, records, question);
      // Split planning is available at every shipping stage, including after delivery.
      const planSplit = rendered.sources[0]?.id === 'shipping.split-and-carriers' && /\bhow (?:do|can|should) (?:i|we)\b/i.test(question);
      const contextual = rendered.checked && (result.mode === 'guide' || planSplit) && !rendered.workspace
        ? answer(rendered.sources[0]?.id) : null;
      const related = result?.mode === 'clarify' ? suggestion : null;
      return finish(related ?? contextual ?? rendered, elapsed);
    } catch {
      return respond(res, 503, { error: 'The local guide could not finish. Refresh the workspace and try again.' });
    } finally {
      if (generating) busy = false;
    }
  };
}
