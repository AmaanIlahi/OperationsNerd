// Test-only harness for the unchanged Playwright driver and UI from the tag.
// Serve a Vite build held in memory. No Vite config, .env or business server.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { extname } from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';

const [, , source, app] = process.argv;
const { build } = await import(pathToFileURL(source + '/node_modules/vite/dist/node/index.js'));
const { localGuideMiddleware } = await import(pathToFileURL(app + '/server/local-guide.mjs'));
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
const incoming = lines[Symbol.asyncIterator]();
const send = data => process.stdout.write(JSON.stringify(data) + '\n');
const read = async () => JSON.parse((await incoming.next()).value);
const { control: catalog } = await read();

const env = {
  LOGISTICS_API_TOKEN: randomBytes(32).toString('hex'),
  LOGISTICS_BUSINESS_KEY: 'parcel-demo',
  LOGISTICS_ACTOR_REF: 'tester',
  LOGISTICS_DATABASE_URL: 'postgresql://127.0.0.1/parcel_test',
  LOGISTICS_GUIDE_OLLAMA_PORT: '11439',
  LOGISTICS_GUIDE_BACKEND: 'mlx',
  LOGISTICS_GUIDE_BUILTIN: 'true',
};
const records = [];
let fatal;
function rpc(type, expected) {
  return async (url, options) => {
    try {
      assert.equal(url, expected);
      if (type === 'planner') assert.equal(options.headers.Authorization, 'Bearer ' + env.LOGISTICS_API_TOKEN);
      send({ type, raw: options.body });
      const payload = await read();
      options.signal.throwIfAborted();
      return Response.json(payload);
    } catch (error) {
      fatal = error;
      throw error;
    }
  };
}
const guide = localGuideMiddleware(() => env,
  rpc('model', 'http://127.0.0.1:11439/api/chat'),
  rpc('planner', 'http://127.0.0.1:8001/internal/parcel-plan'));

const bundled = await build({
  root: source, configFile: false, envFile: false, logLevel: 'silent',
  build: { write: false, copyPublicDir: false },
});
const files = new Map(bundled.output.map(asset => ['/' + asset.fileName,
  asset.type === 'chunk' ? asset.code : asset.source]));
const mime = { '.js': 'text/javascript', '.html': 'text/html', '.css': 'text/css', '.woff2': 'font/woff2' };
const host = '127.0.0.1:5187';
const http = createServer(async (req, res) => {
  if (req.headers.host !== host) return res.writeHead(403).end();
  if (req.url === '/internal/local-guide') {
    if (req.method === 'POST') {
      const end = res.end.bind(res);
      const start = performance.now();
      res.end = raw => {
        const reply = JSON.parse(raw);
        records.push({
          ms: performance.now() - start, status: res.statusCode,
          checked: reply.checked, label: reply.checkedLabel, answer: reply.answer,
        });
        return end(raw);
      };
    }
    return guide(req, res, () => { throw Error('Missing middleware'); });
  }
  if (req.method !== 'GET') return res.writeHead(405).end();
  if (req.url === '/api/business/catalog')
    return res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(catalog));
  const name = req.url === '/' ? '/index.html' : req.url;
  if (!files.has(name)) return res.writeHead(404).end();
  res.writeHead(200, { 'Content-Type': mime[extname(name)] || 'application/octet-stream' }).end(files.get(name));
});

http.listen(5187, '127.0.0.1');
await once(http, 'listening');
try {
  // Leave the script's optional live-timing check off. A replay can take 0 ms.
  const child = spawn(process.execPath, ['scripts/test-parcel-chat.mjs'], {
    cwd: source, env: { ...process.env, LOGISTICS_BUSINESS_KEY: 'parcel-demo' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '', errors = '';
  child.stdout.setEncoding('utf8').on('data', text => { output += text; });
  child.stderr.setEncoding('utf8').on('data', text => { errors += text; });
  const [status] = await once(child, 'close');
  if (fatal) throw fatal;
  // The tagged script prints each question and DOM innerText, then one JSON
  // summary before asserting all 24 passed. Keep its real failed controls.
  const sections = output.split(/ \nModel ms (?:null|\d+)\n/);
  assert.equal(sections.length, 25, errors);
  const summary = JSON.parse(sections.pop());
  assert.equal(summary.checked, 24);
  assert.equal(records.length, 24);
  assert.equal(summary.passed + summary.failed.length, 24);
  assert.equal(status, summary.failed.length ? 1 : 0, errors);
  if (status) assert.match(errors, /AssertionError/);
  for (const [index, section] of sections.entries()) {
    const split = section.indexOf(' \n ');
    assert.ok(split > 0);
    const question = section.slice(0, split);
    const text = section.slice(split + 3);
    assert.ok(text);
    Object.assign(records[index], { question, text, passed: !summary.failed.includes(question) });
  }
  // The driver uses the same warehouse prompt for controls 3 and 8.
  // Reject ambiguous attribution if only one of these occurrences failed.
  assert.equal(records[2].question, records[7].question);
  assert.equal(new Set(records.map(row => row.question)).size, 23);
  assert.deepEqual(records.filter(row => !row.passed).map(row => row.question), summary.failed);
  send({ type: 'replies', replies: records });
} finally {
  http.close();
  lines.close();
}
