import { randomUUID } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import actions from '../src/domain/local-guide-actions.json' with { type: 'json' };
import { clarification } from './local-guide-grounding.mjs';
import { recordRequirements } from './local-guide-records.mjs';

const reviewLifetime = 2 * 60_000;
const reviewLimit = 32;
const expired = 'This review is no longer current. Review the action and selected records again.';
const checkedSteps = {
  'purchasing.allocate': [
    'In **Allocate to a customer**, select **Save allocation** for the checked lines and quantity.',
    'In **Review and approve → Customer allocations**, verify the saved Purchase line, Customer line and Quantity.',
  ],
  'shipping.create-draft': [
    'Under **Prepare a shipment**, select **Create draft** for the checked customer order.',
    'Open the draft by its unique shipment number and verify that it belongs to the intended order. Creating the draft does not dispatch it or change inventory.',
  ],
  'shipping.dispatch': [
    'When the goods are ready to leave, select **Dispatch shipment** once for the checked shipment.',
    'Verify the resulting shipment status and **Inventory by location**. If the result is uncertain, reconcile the existing shipment before trying again.',
  ],
};

export function guideAction(procedure, page) {
  if (typeof procedure?.action !== 'string' || !Object.hasOwn(actions, procedure.action)
    || Object.keys(procedure).some(key => !['action', 'ticket'].includes(key))
    || ('ticket' in procedure && (typeof procedure.ticket !== 'string' || procedure.ticket.length !== 36))) return null;
  const action = actions[procedure.action];
  return action.page === page ? action : null;
}

function checkActionForm(action, form, records) {
  if (form?.id !== action.form || typeof form.ready !== 'boolean'
    || action.fields.some(name => (form.fields?.[name] !== true && form.fields?.[name] !== false))) {
    return { error: 'Open the matching form before reviewing this action.' };
  }
  const fields = action.fields.filter(name => form.fields[name] === true);
  if (fields.length !== action.fields.length && action.form !== 'dispatch-form') {
    return { error: 'Complete the required fields in the matching form before reviewing this action.' };
  }
  if (action.form === 'dispatch-form') {
    if (!form.fields.carrier || !form.fields.as_of) return { error: 'Enter a valid carrier and dispatch date.' };
    if (!form.fields.tracking_ref && !form.fields.label_ref) return { error: 'Enter a tracking reference or an existing label reference before reviewing dispatch.' };
  }
  if (!form.ready) return { error: 'Resolve the required fields and validation errors on the matching form before continuing.' };
  const snapshot = { fields };
  if (action.form === 'allocation') {
    const { quantity } = form;
    const cap = Math.min(records.facts['Unallocated purchase quantity'], records.facts['Remaining customer shortage']);
    if (!Number.isSafeInteger(cap) || !Number.isSafeInteger(quantity) || quantity < 1 || quantity > cap) {
      return { error: Number.isSafeInteger(cap) && cap > 0
        ? `Enter a whole allocation quantity from 1 to ${cap} for these lines.`
        : 'Refresh and verify the available allocation quantity before continuing.' };
    }
    snapshot.quantity = quantity;
  }
  return { snapshot };
}

export function createActionReviews() {
  const pending = new Map();
  return function reviewAction(procedure, action, selection, records, form, articles) {
    const now = Date.now();
    for (const [ticket, review] of pending) if (review.expires <= now) pending.delete(ticket);
    const reply = { ...clarification, generationMs: null, recordBound: true };
    const previous = pending.get(procedure.ticket);
    if (procedure.ticket) {
      pending.delete(procedure.ticket);
      if (!previous || previous.action !== procedure.action || !isDeepStrictEqual(previous.selection, selection)
        || !isDeepStrictEqual(previous.records, records)) return { ...reply, answer: expired };
    }
    const blocked = recordRequirements(procedure.action, records);
    if (blocked) return { ...reply, answer: blocked };
    if (!selection || selection.kind !== action.kind
      || (procedure.action === 'shipping.dispatch' && !selection.shipment_id)) {
      return { ...reply, answer: 'Select the exact records for this action before reviewing it.' };
    }
    const { error, snapshot } = checkActionForm(action, form, records);
    if (error) return { ...reply, answer: error };
    if (previous && !isDeepStrictEqual(previous.form, snapshot)) return { ...reply, answer: expired };
    const guide = articles.find(item => item.id === procedure.action);
    if (!guide) return reply;
    const verifiedRecords = { ...records.facts };
    if (selection.shipment_id) verifiedRecords['Shipment ID'] = selection.shipment_id;
    if (snapshot.quantity !== undefined) verifiedRecords['Quantity to allocate'] = snapshot.quantity;
    const checked = { ...reply, checked: true, verifiedRecords, sources: [{ id: guide.id, title: guide.title }] };
    if (previous) return { ...checked, checkedLabel: 'Confirmed action',
      answer: `The app checked the selection and form for **${action.label}**. Follow these steps in the workspace.`,
      steps: checkedSteps[procedure.action] };
    if (pending.size === reviewLimit) pending.delete(pending.keys().next().value);
    const ticket = randomUUID();
    pending.set(ticket, { action: procedure.action, selection, records, form: snapshot, expires: now + reviewLifetime });
    return { ...checked, checkedLabel: 'Review action',
      answer: `Check that **${action.label}** and the records below match what you intend to do.`,
      actionReview: { ticket, label: action.label } };
  };
}
