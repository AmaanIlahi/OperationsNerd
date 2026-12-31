// Exercise the actual guide in either checkout. Only the question, control
// and opaque state reach the middleware. The test driver owns all I/O.
import { EventEmitter } from 'node:events';
import { createInterface } from 'node:readline';
import { Readable } from 'node:stream';
import { pathToFileURL } from 'node:url';
import { randomBytes } from 'node:crypto';

const server = pathToFileURL(process.argv[2] + '/server/');
const { localGuideMiddleware } = await import(new URL('local-guide.mjs', server));
const { memoryScope, memoryStore } = await import(new URL('guide-memory.mjs', server));
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })[Symbol.asyncIterator]();
const send = data => process.stdout.write(JSON.stringify(data) + '\n');
const host = '127.0.0.1:5187';
const token = randomBytes(32).toString('hex');

async function rpc(type, opts) {
  send({ type, raw: opts.body });
  const { value, done } = await lines.next();
  if (done) throw Error('Test driver stopped');
  opts.signal?.throwIfAborted();
  return JSON.parse(value);
}

async function converse({ turns, control }) {
  const env = {
    LOGISTICS_API_TOKEN: token,
    LOGISTICS_BUSINESS_KEY: control === 'disabled' ? 'other' : 'parcel-demo',
    LOGISTICS_GUIDE_BACKEND: 'mlx',
    LOGISTICS_GUIDE_OLLAMA_PORT: '11439',
    LOGISTICS_GUIDE_BUILTIN: 'true',
    // Never pass the real database address, actor credentials or MLX token.
    LOGISTICS_DATABASE_URL: 'postgresql://127.0.0.1/parcel_test',
    LOGISTICS_ACTOR_REF: 'tester',
  };
  const store = memoryStore(env, memoryScope(env), 'parcel-phase33:/business.html');
  let row, context;
  const middleware = localGuideMiddleware(
    () => env,
    async (url, opts) => {
      if (url !== 'http://127.0.0.1:11439/api/chat') throw Error('Unexpected model URL');
      const response = await rpc('model', opts);
      if (JSON.parse(opts.body).format?.['x-guidance']) {
        row.proposals.push(JSON.parse(response.message.content));
      }
      return Response.json(response);
    },
    async (url, opts) => {
      if (url !== 'http://127.0.0.1:8001/internal/parcel-plan' || opts.headers.Authorization !== 'Bearer ' + token)
        throw Error('Unexpected planner request');
      const { selection, validate_only, previous } = JSON.parse(opts.body);
      if (!selection) row.prepared = true;
      else {
        const trace = { selection, depth: previous.length };
        if (validate_only) row.validation = trace;
        else {
          row.analytics = true;
          row.execution = trace;
        }
      }
      const response = await rpc('planner', opts);
      row.decision = response.decision;
      return Response.json(response);
    },
  );

  const replies = [];
  for (const question of turns) {
    const body = { page: '/', messages: [{ role: 'user', content: question }], parcelContext: context };
    if (control === 'scope') body.memoryScope = 'another-workspace';
    if (control === 'selection') body.recordSelection = { kind: 'order' };
    const request = Object.assign(Readable.from([Buffer.from(JSON.stringify(body))]), {
      url: '/internal/local-guide',
      method: 'POST',
      headers: {
        host, 'content-type': 'application/json',
        origin: control === 'cross-site' ? 'https://example.org' : 'http://' + host,
      },
    });
    row = { prepared: false, analytics: false, proposals: [] };
    let result;
    const response = new EventEmitter();
    response.writeHead = status => { row.status = status; };
    response.end = data => { result = JSON.parse(data); };
    const start = performance.now();
    await middleware(request, response, () => { throw Error('Missing middleware'); });
    row.ms = performance.now() - start;
    row.answer = result.answer || result.error;
    row.label = result.checkedLabel;
    row.checked = result.checked;
    row.retained = Boolean(context && context === result.parcelContext);
    context = result.parcelContext;
    if (context) row.state = store.read(context).orders;
    replies.push(row);
  }
  send({ type: 'replies', replies });
}

for (;;) {
  const { value, done } = await lines.next();
  if (done) break;
  await converse(JSON.parse(value));
}
