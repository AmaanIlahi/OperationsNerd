"""Exercise the Logistics tab against a fake host API, without a browser or model."""
from pathlib import Path
import shutil
import subprocess
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "frontend_app" / "logistics.js"


class LogisticsLocalAITests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is required for the Logistics UI")
    def test_local_turns_are_opt_in_scoped_and_read_only(self):
        checks = """
const assert = require('node:assert/strict');
const el = (tag, props, ...kids) => ({tag, ...props, kids, isConnected: true,
  focus() {}, scrollIntoView() {}, setAttribute(name, value) {this[name] = value;}});
const button = text => nodes().find(n => n.tag === 'button' && n.text === text);
const input = () => nodes().find(n => n.tag === 'textarea');
const fill = (node, ...kids) => { node.kids = kids; };
const container = el('div');
function nodes(node = container) {
  return node?.tag ? [node, ...node.kids.flat().flatMap(nodes)] : [];
}
const tab = () => nodes().find(n => n['aria-label'] === 'Local AI' && n.role === 'tab');
const reset = () => nodes().find(n => n.text === 'Reset').onclick();
const result = () => nodes().find(n => n.class === 'logistics-answer');
const calls = [];
let manifest, reply, references;
async function api(method, path, body) {
  calls.push([method, path, body]);
  if (path.endsWith('/nerds')) return manifest;
  if (path.endsWith('/workspace')) return {references};
  if (path.endsWith('/local-ai')) return reply();
  return {};
}
async function open(id, enabled, local_ai, inventory_ai, combined_ai) {
  manifest = {nerds: [{id: 'logistics', status: enabled ? 'enabled' : 'disabled'}], local_ai, inventory_ai, combined_ai};
  const business = {id, name: 'Sample', spec: {entities: [], links: []}};
  await LogisticsUI.render({el, fill, api, container, business, isCurrent: () => true});
  calls.length = 0; // Existing Logistics workspace load performs one sync.
}
function ask(question) {
  input().value = question;
  return nodes().find(n => n.tag === 'form').onsubmit({preventDefault() {}});
}
(async () => {
  await open(1, true, undefined);
  assert.equal(tab(), undefined);
  await open(1, false, true);
  assert.equal(tab(), undefined);
  await open(1, true, true);
  await tab().onclick();
  assert.deepEqual(calls, []);
  assert.equal(button('Inventory'), undefined);
  reply = () => ({checked: true, answer: '<b>Two</b>', context: 'one'});
  await ask('  Count dispatches  ');
  assert.equal(result().kids[0].text, 'Count dispatches');
  assert.equal(result().kids[1].text, 'Verified count');
  assert.equal(result().kids[2].text, '<b>Two</b>');
  reply = () => ({checked: false, answer: 'Which date?', context: 'two'});
  await ask('Narrow it down');
  assert.equal(result().kids[1].text, 'No verified count');
  reply = () => { throw new Error('private diagnostic'); };
  await ask('Yesterday');
  assert.doesNotMatch(JSON.stringify(result()), /private diagnostic/);
  assert.match(JSON.stringify(result()), /unavailable/);
  let resolve;
  reply = () => new Promise(done => { resolve = done; });
  const pending = ask('Count receipts');
  await ask('Duplicate');
  reset();
  resolve({answer: 'Stale', checked: true, context: 'expired'});
  await pending;
  assert.deepEqual(result().kids, []);
  const previous = result(), switched = ask('Count deliveries');
  const turn = (question, context) => ['POST', '/businesses/1/logistics/local-ai', {question, context}];
  assert.deepEqual(calls, [turn('Count dispatches', null), turn('Narrow it down', 'one'),
    turn('Yesterday', 'two'), turn('Count receipts', null), turn('Count deliveries', null)]);
  await open(2, true, true);
  await tab().onclick();
  resolve({answer: 'Stale', checked: true, context: 'wrong business'});
  await switched;
  assert.doesNotMatch(JSON.stringify(previous), /Stale/);
  assert.deepEqual(result().kids, []);
  reply = () => ({checked: true, answer: 'Three'});
  await ask('Count deliveries');
  assert.deepEqual(calls, [['POST', '/businesses/2/logistics/local-ai', {question: 'Count deliveries', context: null}]]);
  await open(2, true, false);
  assert.equal(tab(), undefined);
  assert.equal(result(), undefined);
  await open(3, true, false, true);
  assert.equal(tab(), undefined);
  references = [
    {kind: 'item', valid_to: 'past', snapshot: {sku: 'EXPIRED'}},
    {kind: 'item', core_unavailable: true, snapshot: {sku: 'OLD'}},
    {kind: 'location', snapshot: {sku: 'DEPOT'}},
    {kind: 'item', snapshot: {sku: 'ABC-23'}},
  ];
  await open(3, true, true, true);
  await tab().onclick();
  const counts = button('Delivery counts'), inventory = button('Inventory');
  assert.equal(counts['aria-pressed'], 'true');
  reply = () => ({answer: 'Three', checked: true, context: 'delivery-token'});
  await ask('Count deliveries');
  input().value = 'Delivery draft';
  inventory.onclick();
  assert.equal(inventory['aria-pressed'], 'true');
  assert.equal(counts['aria-pressed'], 'false');
  assert.deepEqual(result().kids, []);
  assert.ok(!input().value);
  const report = 'How much of ABC-23 is available?';
  button(report).onclick();
  assert.equal(input().value, report);
  assert.equal(calls.length, 1);
  reply = () => ({kind: 'report', checked: true, answer: 'On hand 4', context: 'inventory-token'});
  await ask(input().value);
  assert.equal(result().kids[1].text, 'Verified inventory report');
  inventory.onclick(); // Already selected. Preserve this conversation.
  assert.equal(result().kids[2].text, 'On hand 4');
  for (const [kind, label] of [['guide', 'Inventory guide'], ['clarify', 'More detail needed'],
                               ['refused', 'Request unavailable']]) {
    reply = () => ({kind, checked: false, answer: '<em>Plain text</em>', context: null});
    await ask(kind);
    assert.equal(result().kids[1].text, label);
    assert.equal(result().kids[2].text, '<em>Plain text</em>');
  }
  const inv = (question, context = null) => ['POST', '/businesses/3/logistics/inventory/local-ai', {question, context}];
  assert.deepEqual(calls.slice(1), [inv(report), inv('guide', 'inventory-token'), inv('clarify'), inv('refused')]);
  for (const [kind, checked] of [['guide', true], ['report', false], ['constructor', false]]) {
    reply = () => ({kind, checked, answer: 'Malformed response', context: 'bad'});
    await ask('Invalid');
    assert.match(JSON.stringify(result()), /unavailable/);
    assert.doesNotMatch(JSON.stringify(result()), /Malformed response/);
  }
  reply = () => new Promise(done => { resolve = done; });
  const late = ask(report), oldResult = result();
  counts.onclick();
  inventory.onclick();
  resolve({kind: 'report', checked: true, answer: 'Late answer', context: 'wrong'});
  await late;
  assert.deepEqual(calls.at(-1), inv(report));
  assert.doesNotMatch(JSON.stringify(oldResult), /Late answer/);
  assert.deepEqual(result().kids, []);
  reply = () => ({kind: 'report', checked: true, answer: 'On hand 5', context: 'inventory-token'});
  await ask(report);
  reset();
  assert.deepEqual(result().kids, []);
  await ask(report);
  assert.deepEqual(calls.at(-1), inv(report));
  counts.onclick();
  reply = () => ({checked: true, answer: 'Three'});
  await ask('Count receipts');
  assert.deepEqual(calls.at(-1), ['POST', '/businesses/3/logistics/local-ai', {question: 'Count receipts', context: null}]);
  assert.ok(calls.every(([method, path]) => method === 'POST' && path.endsWith('/local-ai')));
  references = [];
  await open(4, true, true, true);
  await tab().onclick();
  button('Inventory').onclick();
  assert.equal(button(report), undefined);
  button('How do I record opening stock?').onclick();
  assert.equal(input().value, 'How do I record opening stock?');
  assert.deepEqual(calls, []);
  assert.equal(button('Customer activity'), undefined);
  for (const withInventory of [false, true]) {
    await open(5, true, true, withInventory, true);
    await tab().onclick();
    const combined = button('Customer activity');
    combined.onclick();
    reply = () => ({kind:'report', checked:true, answer:'Current result', context:'activity-token'});
    await ask('Comparison');
    assert.equal(result().kids[1].text, 'Verified customer report');
    assert.deepEqual(calls[0], ['POST', '/businesses/5/logistics/combined/local-ai',
      {question:'Comparison', context:null}]);
    reply = () => new Promise(done => { resolve = done; });
    const pending = ask('Yesterday');
    assert.equal(calls.at(-1)[2].context, 'activity-token');
    button(withInventory ? 'Inventory' : 'Delivery counts').onclick();
    combined.onclick();
    resolve({kind:'report', checked:true, answer:'Old result', context:'stale'});
    await pending;
    assert.deepEqual(result().kids, []);
    reply = () => ({kind:'clarify', checked:false, answer:'Rephrase', context:null});
    await ask('Again');
    assert.equal(calls.at(-1)[2].context, null);
  }
  console.log('ok');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        done = subprocess.run([shutil.which("node")], input=SCRIPT.read_text(encoding="utf-8") + checks,
                              capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
