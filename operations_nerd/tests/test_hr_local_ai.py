"""Run the actual module registrar, tab and form with a text-only fake DOM."""
from pathlib import Path
import shutil
import subprocess
import unittest


class HRControls(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is required for the HR control tests')
    def test_opt_in_reset_late_reply_and_switch(self):
        root = Path(__file__).resolve().parents[1]/'frontend_app'
        checks = r"""
const assert = require('node:assert/strict');
const el = (tag, props, ...kids) => ({tag, ...props, kids, isConnected: true, focus() {},
  append(...nodes) {this.kids.push(...nodes);}, setAttribute(k,v) {this[k]=v;}});
const flat = node => node?.tag ? [node, ...node.kids.flat(Infinity).flatMap(flat)] : [];
const fill = (node, ...kids) => {
  for (const n of flat(node).slice(1)) n.isConnected = false;
  node.kids = kids;
};
const container = el('div');
const nodes = () => flat(container);
const find = name => nodes().find(n => n.text === name);
const input = () => nodes().find(n => n.tag === 'textarea');
const calls = [];
let flags, reply;
async function api(method,path,body) {
  if (method === 'GET' && path.endsWith('/nerds')) return {
    nerds:[{id:'hr', status:'enabled', bindings:{employee:{entity:'staff'}}}], ...flags};
  if (method === 'GET' && path.endsWith('/workspace')) return {staff: [{name:'PRIVATE', status:'active'}]};
  calls.push([method,path,body]);
  return reply();
}
async function open(id, local_ai, hr_ai) {
  flags = {local_ai, hr_ai};
  await BusinessModules.render({id:'hr', api, el, fill, container, business:{id,name:'Demo'}, isCurrent:()=>true});
}
async function ask(text) {
  input().value=text;
  return nodes().find(n=>n.tag==='form').onsubmit({preventDefault(){}});
}
(async()=>{
  await open(7,true,false);
  assert(!find('Local AI'));
  await open(7,false,true);
  assert(!find('Local AI'));
  await open(7,true,true);
  find('Local AI').onclick();
  assert(!find('PRIVATE'));
  const guide={kind:'guide', answer:'<b>Plain</b>', checked:false, context:'opaque'};
  reply=()=>guide;
  await ask('How do I hire?');
  assert(find(guide.answer));
  let resolve;
  reply=()=>new Promise(r=>{resolve=r;});
  const pending=ask('What happens next?');
  assert(input().disabled);
  find('Reset').onclick();
  resolve({...guide,answer:'late'});
  await pending;
  assert(!find('late') && !input().disabled);
  const leaving=ask('A fresh question');
  find('Staff').onclick();
  find('Local AI').onclick();
  resolve(guide);
  await leaving;
  assert(!find(guide.answer));
  reply=()=>({...guide,checked:true});
  await ask('Malformed response');
  assert(!find(guide.answer));
  const switching=ask('Before switching');
  await open(9,true,true);
  find('Local AI').onclick();
  resolve(guide);
  await switching;
  assert(!find(guide.answer));
  reply=()=>({...guide,kind:'report',checked:true,answer:'Example only'});
  await ask('Second workspace');
  assert(find('Checked result'));
  assert.deepEqual(calls.map(c=>c[2].context),[null,'opaque',null,null,null,null]);
  assert(calls.every(([method,path,body],i)=>method==='POST' &&
    path==='/businesses/'+(i===5?9:7)+'/hr/local-ai' && Object.keys(body).join()==='question,context'));
})().catch(error=>{console.error(error); process.exitCode=1;});
"""
        scripts = [(root/f).read_text() for f in ('modules.js', 'hr.js')]
        subprocess.run(['node'], input='\n'.join([*scripts, checks]), text=True, check=True)


if __name__ == '__main__':
    unittest.main()
