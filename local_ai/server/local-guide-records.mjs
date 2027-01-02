import { isDeepStrictEqual } from 'node:util';

const scopes = {
  allocation: { page: '/purchasing.html', inputs: ['purchase_line_id', 'demand_line_id'],
    needed: 'Choose a draft purchase line and a customer line in Allocate to a customer.' },
  approval: { page: '/purchasing.html', inputs: ['purchase_order_id'],
    needed: 'Choose the purchase in Draft purchase to approve.' },
  saved: { page: '/purchasing.html', inputs: ['receipt_id'],
    needed: 'Enter the receipt number under Purchase progress, then ask again.' },
  receipt: { page: '/purchasing.html', inputs: ['purchase_line_id'],
    needed: 'Choose the Approved PO line on exactly one received portion.' },
  shipping: { page: '/shipments.html', inputs: ['order_ref'], optional: ['shipment_id'],
    needed: 'Choose a customer order in Shipping and, if needed, its shipment.' },
};

const guideRecords = {
  'purchasing.allocate': ['allocation', 'allocate'],
  'purchasing.approve': ['approval', 'approve'],
  'receiving.record-delivery': ['receipt', 'receive'],
  'receiving.reservation-splits': ['receipt', 'reserve-receipt'],
  'shipping.create-draft': ['shipping', 'plan'],
  'shipping.plan-quantity': ['shipping', 'plan'],
  'shipping.split-and-carriers': ['shipping', 'plan'],
  'shipping.dispatch': ['shipping', 'dispatch'],
  'shipping.delivery-events': ['shipping', 'delivery-event'],
};

export const staleRecords = 'The selected records changed while I was checking them. Refresh and select them again.';
const unavailable = 'I couldn’t verify those records in the local workspace. Refresh and check the selected records before continuing.';

export function verifyRecordSelection(selection, page) {
  if (selection == null) return { selection: null };
  const { kind } = selection;
  const scope = typeof kind === 'string' && Object.hasOwn(scopes, kind) ? scopes[kind] : null;
  if (scope?.page !== page) return { error: 'Choose record context from the matching workspace.' };
  const keys = [...scope.inputs, ...(scope.optional ?? [])];
  if (Object.keys(selection).some(key => key !== 'kind' && !keys.includes(key))) return { error: scope.needed };
  const verified = { kind };
  for (const key of keys) {
    const value = selection[key];
    if (value == null && scope.optional?.includes(key)) continue;
    if (key === 'order_ref' ? typeof value !== 'string' || !value.trim() || value.length > 200
      : !Number.isSafeInteger(value) || value <= 0) return { error: scope.needed };
    verified[key] = value;
  }
  return { selection: verified };
}

export async function readGuideRecords(selection, token, signal, request) {
  if (!token?.trim()) return { error: unavailable };
  try {
    const url = new URL('/internal/local-guide-records', 'http://127.0.0.1:8001');
    url.search = new URLSearchParams(selection).toString();
    const response = await request(url.href, {
      headers: { Authorization: `Bearer ${token.trim()}`, Accept: 'application/json' },
      redirect: 'error', cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
    });
    if (response.status === 503 && (await response.json()).detail === 'Verified guidance requires a local PostgreSQL workspace.') {
      return { error: 'Record checks need a database on this computer. Choose General help to continue without verifying records. Check the details in the workspace before saving.' };
    }
    if (response.status === 404 && selection.kind === 'saved') return {error: 'I couldn’t find that receipt. Check the receipt number in the save confirmation.'};
    if (!response.ok) return { error: unavailable };
    const { selection: match, facts, blockers } = await response.json();
    if (!isDeepStrictEqual(match, selection) || !facts || !blockers || Array.isArray(facts) || Array.isArray(blockers)
      || typeof facts !== 'object' || typeof blockers !== 'object' || !Object.keys(facts).length
      || Object.keys(facts).length > 120
      || Object.values(facts).some(value => typeof value === 'string' ? value.length > 450 : !Number.isSafeInteger(value))
      || Object.values(blockers).some(value => typeof value !== 'string' || value.length > 300)) return { error: unavailable };
    return { records: { kind: selection.kind, facts, blockers } };
  } catch { return { error: unavailable }; }
}

export function recordRequirements(guideId, records) {
  const requirement = Object.hasOwn(guideRecords, guideId) ? guideRecords[guideId] : null;
  if (!requirement) return undefined;
  const [kind, operation] = requirement;
  if (records?.kind !== kind) return `${scopes[kind].needed} Then choose that record context in chat to verify the selection before using these steps.`;
  return Object.hasOwn(records.blockers, operation) ? records.blockers[operation] : undefined;
}

export function guideRecordKind(guideId) {
  return Object.hasOwn(guideRecords, guideId) ? guideRecords[guideId][0] : undefined;
}

export function sameGuideRecords(first, second) {
  return isDeepStrictEqual(first, second);
}

// A typed identifier can rule out a match. It never selects or authorizes one.
export function conflictsWithSelection(question, selection, facts) {
  const identifiers = [
    [/\breceipt\s*(?:number\s*)?#?\s*(\d+)\b/gi, selection.receipt_id],
    [/\b(?:demand|customer) line\s*#?\s*(\d+)\b/gi, selection.demand_line_id],
    [/\b(?:purchase|po) line\s*#?\s*(\d+)\b/gi, selection.purchase_line_id],
    [/\b(?:purchase order|po)\s*#?\s*(\d+)\b/gi, facts['Purchase order']],
    [/\bshipment\s*#\s*(\d+)\b/gi, selection.shipment_id],
    [/\blocal:customer_orders:\d+\b/gi, facts['Order reference']],
  ];
  for (const [pattern, expected] of identifiers) {
    for (const match of question.matchAll(pattern)) {
      if ((match[1] ?? match[0]).toLowerCase() !== String(expected).toLowerCase()) return true;
    }
  }
  // Plain numeric customer order numbers are distinct from a purchase order ID.
  for (const [, number] of question.matchAll(/\b(?<!purchase )order\s*(?:number\s*)?#?\s*(\d+)\b/gi)) {
    if (number !== String(facts['Customer order'])) return true;
  }
  const known = [facts['Customer order'], facts.Shipment].filter(Boolean).map(value => String(value).toLowerCase());
  for (const [ref] of question.matchAll(/\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-?\d+\b/gi)) {
    if (!known.includes(ref.toLowerCase())) return true;
  }
  return false;
}
