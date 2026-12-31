export const workspaceStages = {
  business: ['setup', 'settings', 'choose', 'item', 'customer', 'supplier', 'location', 'order', 'line', 'submit', 'purchasing', 'reserved', 'shipped', 'delivered', 'partial', 'multiple'],
  purchasing: ['demand', 'covered', 'shipped', 'delivered', 'choose', 'supplier', 'item', 'quote', 'draft', 'line', 'allocation', 'approval', 'receiving'],
  shipping: ['empty', 'order', 'stock', 'draft', 'items', 'dispatch', 'delivery', 'complete', 'delivered', 'split'],
} as const;
export type WorkspaceWorkflow = keyof typeof workspaceStages;
export type WorkspaceStage<W extends WorkspaceWorkflow> = typeof workspaceStages[W][number];
export type WorkspaceHelp = {
  [W in WorkspaceWorkflow]: {
    workflow: W;
    stage: WorkspaceStage<W>;
    problem?: 'check-form' | 'reservation-limit' | 'dispatch-reference';
  }
}[WorkspaceWorkflow];

// Describe the visible task. A workspace can contain several unrelated orders.
export const guideMilestones: { [W in WorkspaceWorkflow]: Record<WorkspaceStage<W>, string> } = {
  business: {
    reserved: 'Ready to plan shipping', shipped: 'Track delivery', delivered: 'All items delivered',
    partial: 'Check remaining items', multiple: 'Choose an order',
    setup: 'Set up your business', settings: 'Check your settings', choose: 'Find your order',
    item: 'Add your first item', customer: 'Add a customer', supplier: 'Add a supplier',
    location: 'Add a stock location', order: 'Create an order', line: 'Add items to the order',
    submit: 'Review the order', purchasing: 'Check what to buy',
  },
  purchasing: {
    shipped: 'Track delivery', delivered: 'All items delivered',
    demand: 'Find the order', covered: 'Check shipping', choose: 'Match the order and item',
    supplier: 'Add a supplier', item: 'Add an item', quote: 'Enter a supplier price',
    draft: 'Start a purchase', line: 'Add items to the purchase', allocation: 'Match items to customers',
    approval: 'Review the purchase', receiving: 'Check incoming goods',
  },
  shipping: {
    delivered: 'All items delivered',
    empty: 'Check submitted orders', order: 'Choose an order', stock: 'Check available stock',
    draft: 'Plan a shipment', items: 'Add reserved items', dispatch: 'Check before sending',
    delivery: 'Track the delivery', complete: 'Check delivered totals', split: 'Plan separate shipments',
  },
};
export function milestone(help: WorkspaceHelp) {
  switch (help.workflow) {
    case 'business': return guideMilestones.business[help.stage];
    case 'purchasing': return guideMilestones.purchasing[help.stage];
    case 'shipping': return guideMilestones.shipping[help.stage];
  }
}
