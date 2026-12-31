export const receiptStages = ['approval', 'portion', 'reference', 'date', 'line', 'location', 'quantity', 'review'] as const;
export type ReceiptStage = typeof receiptStages[number];
export type GuideDepth = 'guided' | 'concise';
export type ReceiptTopic = 'next' | 'splits' | 'reference' | 'recovery';
export const receiptIssues = [
  'portion', 'reference', 'date', 'line', 'location', 'quantity', 'split-format', 'split-mismatch',
  'portion-limit', 'line-limit', 'allocation-limit', 'other',
] as const;
export type ReceiptIssueCode = typeof receiptIssues[number];
export const receiptOutcomes = ['invalid', 'rejected', 'uncertain', 'reference-conflict', 'saved', 'saved-refresh-failed'] as const;
export type ReceiptOutcome = typeof receiptOutcomes[number];
export interface ReceiptHelp {
  workflow: 'receiving';
  stage: ReceiptStage;
  outcome?: ReceiptOutcome;
  issue?: ReceiptIssueCode;
}

export class ReceiptFormError extends Error {
  readonly issue: ReceiptIssueCode;
  constructor(issue: ReceiptIssueCode, message: string) {
    super(message);
    this.issue = issue;
  }
}

export function parseReceiptSplits(value: string) {
  return value.split('\n').filter(row => row.trim()).map(row => {
    const parts = row.split(',').map(part => Number(part.trim()));
    if (parts.length !== 3 || parts.some(part => !Number.isSafeInteger(part) || part <= 0)) {
      throw new ReceiptFormError('split-format', 'Use allocation ID, customer line ID, quantity for each reservation split.');
    }
    const [purchase_allocation_id, demand_line_id, quantity] = parts;
    return { purchase_allocation_id, demand_line_id, quantity };
  });
}

const formNext: Record<ReceiptStage, string> = {
  approval: 'Check **Review and approve** for the purchase. Ask an authorized approver to check the quote, dates, demand, stock and cost. After they approve the purchase, look for its line in **Approved PO line**.',
  portion: 'Select **Add received portion**. A portion is one row for goods that arrived together for the same purchase line and stock location.',
  reference: 'Enter the exact number from the supplier’s delivery document in **Delivery / supplier document reference**.',
  date: 'Enter the day the goods arrived in **Received date**.',
  line: 'Choose the matching **Approved PO line**. A PO line is the row for this item on the supplier purchase.',
  location: 'Choose where the goods are physically stored in **Stock location**. If the list is empty, add or restore a location in **Business setup & records → Locations**. Keep the delivery details handy before leaving the form.',
  quantity: 'Enter the units that actually arrived for this portion in **Physical quantity received**. Compare the total for this purchase line with **Outstanding** in **Purchase progress**.',
  review: 'Decide whether to set these goods aside for a customer order. If yes, verify the allocation and enter it in **Reservation splits**. Ask me where to find the allocation ID. Check the quantities. Select **Record delivery and reservations** to save.',
};

const conciseNext: Record<ReceiptStage, string> = {
  approval: 'Receiving needs an approved purchase line. Have an authorized user verify and approve the purchase in **Review and approve**.',
  portion: 'Select **Add received portion**.',
  reference: 'Enter the supplier’s **Delivery / supplier document reference**.',
  date: 'Enter the actual **Received date**.',
  line: 'Select the matching **Approved PO line**.',
  location: 'Select **Stock location**. If empty, add or restore one under **Business setup & records → Locations**.',
  quantity: 'Enter **Physical quantity received**. Check **Outstanding** in **Purchase progress** for the total cap.',
  review: 'Verify the reference, line, location, quantity and any **Reservation splits** against the delivery document and outstanding amounts.',
};

const fixes: Record<ReceiptIssueCode, string> = {
  portion: 'Select **Add received portion** and enter the goods that arrived.',
  reference: 'Enter the exact number from the supplier’s delivery document in **Delivery / supplier document reference**.',
  date: 'Enter a valid **Received date** for this delivery.',
  line: 'Choose the matching **Approved PO line**. Check the purchase and item against the delivery document.',
  location: 'Choose an active **Stock location** where the goods are stored.',
  quantity: 'Enter a positive whole number in **Physical quantity received**.',
  'split-format': 'In **Reservation splits**, put one split on each line. Use three positive whole numbers in this order: **Allocation ID, Customer line ID, quantity**.',
  'split-mismatch': 'In **Review and approve → Customer allocations**, match the **Purchase line** and **Customer line**. Copy the **Allocation** number from that same row into **Reservation splits**.',
  'portion-limit': 'Add the quantities in **Reservation splits** for this portion. Their sum must be at most the **Physical quantity received** on that row.',
  'line-limit': 'Open **Purchase progress** and select **Read progress**. Check **Outstanding** for the purchase line. The quantities across all portions for that line must fit the amount still due.',
  'allocation-limit': 'Use **Read progress** to check the outstanding customer-line quantity. Check the allocation against that customer line, then check the total reserved across all portions.',
  other: 'Read the error on the Purchasing page. Check the delivery document, the selected purchase line and the entered quantities before changing the form.',
};

const reconcile = 'Keep the original delivery reference and inputs. Ask an authorized operator to check that exact receipt before submitting again. **Read progress** shows totals and cannot identify a specific delivery.';
const recovery: Record<ReceiptOutcome, string> = {
  invalid: 'Fix this before you record the delivery.',
  rejected: 'Purchasing rejected the latest receipt attempt. That attempt saved no stock.',
  uncertain: `The last receipt attempt in this tab is unconfirmed. ${reconcile}`,
  'reference-conflict': `Purchasing reported a conflict with the delivery or its original request. ${reconcile}`,
  saved: 'Purchasing confirmed the last receipt submitted in this tab. Open **Purchase progress** to check what is still due. For goods set aside for an order, check the reservation in **Shipping**.',
  'saved-refresh-failed': 'Purchasing confirmed the last receipt submitted in this tab. The screen failed to refresh. Select **Refresh** in Purchasing and check the quantities.',
};

export function receivingHelp(topic: ReceiptTopic, depth: GuideDepth, form?: ReceiptHelp) {
  if (form?.outcome && (topic === 'next' || topic === 'recovery'
    || form.outcome === 'uncertain' || form.outcome === 'reference-conflict')) {
    const correction = form.issue && (form.outcome === 'invalid' || form.outcome === 'rejected') ? fixes[form.issue] : '';
    return { answer: [recovery[form.outcome], correction].filter(Boolean).join(' '), steps: [] };
  }
  if (topic === 'recovery') return {
    answer: 'A confirmed save followed by a refresh error leaves a stale view. Refresh Purchasing to check that result. If the save is unconfirmed, keep the identical inputs and original reference. Ask an authorized operator to check that exact receipt before submitting again. **Read progress** shows totals without identifying the delivery. A new request key does not guarantee replay.',
    steps: [],
  };
  if (topic === 'reference') return {
    answer: 'Use the reference from the original document for the same physical delivery. For a separate delivery, use its own reference, even if it is for the same purchase.',
    steps: depth === 'guided' ? ['Check the supplier’s document for these goods. Enter that number in **Delivery / supplier document reference**.'] : [],
  };
  if (topic === 'splits') {
    const where = 'In **Review and approve → Customer allocations**, match the **Purchase line** and **Customer line**. Read the **Allocation** number from that same row.';
    const entry = 'In **Reservation splits**, enter **Allocation ID, Customer line ID, quantity** on one line for each split.';
    return depth === 'concise' ? { answer: `${where} ${entry}`, steps: [] } : {
      answer: 'A reservation split sets aside part of this delivery for a customer order.',
      steps: [where, entry, 'Use **Read progress** to check the outstanding caps. It does not show the Allocation ID. For free stock, leave **Reservation splits** empty.'],
    };
  }
  if (depth === 'concise') return {
    answer: form ? conciseNext[form.stage] : 'Receiving needs an approved purchase line, the delivery reference and date, the physical quantity, and a stock location. Add reservation splits for goods you want to set aside for an order.',
    steps: [],
  };
  return { answer: form ? formNext[form.stage] : formNext.reference, steps: [] };
}
