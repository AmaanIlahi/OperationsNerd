import { createCipheriv, createDecipheriv, createHash, hkdfSync, randomBytes } from 'node:crypto';

// The browser holds an opaque snapshot. Bind it to the local identity and page
// so restored input cannot inject arbitrary labels into the order matcher.
export function memoryScope(env) {
  const { LOGISTICS_API_TOKEN: token, LOGISTICS_BUSINESS_KEY: business,
    LOGISTICS_ACTOR_REF: actor, LOGISTICS_DATABASE_URL: database } = env;
  if (!token || !business || !actor || !database) return undefined;
  // Socket URLs can have credentials but no hostname, which URL rejects.
  const address = database.replace(/^(postgres(?:ql)?:\/\/)[^/]*@/i, '$1');
  if (!URL.canParse(address)) return undefined;
  const url = new URL(address);
  const scope = [url.host, url.pathname, url.searchParams.get('host'), url.searchParams.get('port'), business, actor];
  return createHash('sha256').update(JSON.stringify(scope)).digest('hex');
}

export function memoryStore(env, scope, page) {
  const key = hkdfSync('sha256', env.LOGISTICS_API_TOKEN, scope, 'guide-orders-v1:' + page, 32);
  return {
    read(value) {
      if (value === null) return { orders: [] };
      if (typeof value !== 'string' || value.length > 24576) throw new Error('Invalid order memory');
      const data = Buffer.from(value, 'base64url');
      const cipher = createDecipheriv('aes-256-gcm', key, data.subarray(0, 12));
      cipher.setAuthTag(data.subarray(12, 28));
      return JSON.parse(Buffer.concat([cipher.update(data.subarray(28)), cipher.final()]).toString());
    },
    write(ledger) {
      // Bound both model context and request size. Retire whole orders, never individual movements.
      while (ledger.orders.length > 40 || Buffer.byteLength(JSON.stringify(ledger)) > 16000) {
        if (ledger.orders.length === 1) return null;
        if (ledger.active === 0) ledger.orders.splice(1, 1);
        else {
          ledger.orders.shift();
          ledger.active--;
        }
      }
      const iv = randomBytes(12);
      const cipher = createCipheriv('aes-256-gcm', key, iv);
      const data = Buffer.concat([cipher.update(JSON.stringify(ledger)), cipher.final()]);
      return Buffer.concat([iv, cipher.getAuthTag(), data]).toString('base64url');
    },
  };
}
