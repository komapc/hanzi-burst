// worker/index.js routes with D1, ASSETS and Gemini stubbed: node --test tests/js/*.test.js
// The worker is an ES module; CI runs Node 20 without a package.json, so it is loaded through vm like background.js.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const src = fs.readFileSync(path.join(__dirname, '../../worker/index.js'), 'utf8').replace('export default', 'globalThis.worker =');
let gemini = () => { throw new Error('no network'); };   // what fetch() to Gemini answers in the current test
const ctx = vm.createContext({ Response, Request, URL, URLSearchParams, crypto, TextEncoder, TextDecoder, btoa, atob,
  console: { error() {}, log() {}, warn() {} }, fetch: (...a) => gemini(...a) });
vm.runInContext(src, ctx);
const worker = ctx.worker;

const SITE = 'https://hanzi.lipu.dev';
// count: what SELECT COUNT(*) on known answers; usage(key): today's value of the daily counter `key` after the bump
function fakeEnv({ mnemonics = [], count = 1, usage = () => 1 } = {}) {
  const sql = [];   // [statement, args] of every write (and of .first(), which the counters use)
  const DB = {
    prepare(q) {
      const st = { q, args: [], bind(...a) { st.args = a; return st; },
        all: async () => ({ results: mnemonics }),
        first: async () => { sql.push([q, st.args]); return { n: q.includes('INTO usage') ? usage(st.args[0]) : count }; },
        run: async () => { sql.push([q, st.args]); return {}; } };
      return st;
    },
    batch: async s => { s.forEach(st => sql.push([st.q, st.args])); return s; },
  };
  const ASSETS = { fetch: async () => new Response(JSON.stringify({ '水': { pinyin: ['shuǐ'], definition: 'water', components: [] } })) };
  return { env: { DB, ASSETS, GEMINI_MODEL: 'm', GEMINI_API_KEY: 'k', EXPLAIN_DAILY_LIMIT: '15', GLOBAL_DAILY_LIMIT: '300' }, sql };
}
const post = (p, body, headers = {}) => new Request(SITE + p, { method: 'POST', body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', Origin: SITE, ...headers } });

test('cookie writes from another origin are refused, even a sibling *.lipu.dev', async () => {
  const { env, sql } = fakeEnv();
  const r = await worker.fetch(post('/api/explain', { ch: '水' }, { Origin: 'https://other.lipu.dev' }), env);
  assert.equal(r.status, 403);
  assert.equal(sql.length, 0);
});

test('explain and translate need JSON (a plain form cannot post them)', async () => {
  for (const p of ['/api/explain', '/api/translate']) {
    const r = await worker.fetch(post(p, { ch: '水', zh: '水' }, { 'Content-Type': 'text/plain' }), fakeEnv().env);
    assert.equal(r.status, 415, p);
  }
});

test('the extension may call translate (its Origin is not the site)', async () => {
  gemini = async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: '{"translation": "water"}' }] } }] }));
  const r = await worker.fetch(post('/api/translate', { zh: '水', lang: 'en' }, { Origin: 'chrome-extension://abc' }), fakeEnv().env);
  assert.equal(r.status, 200);
  assert.equal((await r.json()).translation, 'water');
});

// Gemini 3.x answers 400 INVALID_ARGUMENT to thinkingBudget (that broke prod translate on 12-21); 2.x needs it to switch thinking off.
test('thinking is kept minimal in the form the model accepts', async () => {
  const sent = {};
  for (const model of ['gemini-3.5-flash-lite', 'gemini-2.5-flash']) {
    gemini = async (url, init) => { sent[model] = [url, JSON.parse(init.body).generationConfig.thinkingConfig];
      return new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: '{"translation": "water"}' }] } }] })); };
    const { env } = fakeEnv();
    env.GEMINI_MODEL = model;
    assert.equal((await worker.fetch(post('/api/translate', { zh: '水', lang: 'en' }), env)).status, 200, model);
  }
  assert.ok(sent['gemini-3.5-flash-lite'][0].includes('/models/gemini-3.5-flash-lite:generateContent'));
  assert.deepEqual({ ...sent['gemini-3.5-flash-lite'][1] }, { thinkingLevel: 'minimal' });
  assert.deepEqual({ ...sent['gemini-2.5-flash'][1] }, { thinkingBudget: 0 });
});

test('mnemonics are not cached by the browser: a new one shows after reload', async () => {
  const r = await worker.fetch(new Request(SITE + '/api/mnemonics?ch=水&lang=en'), fakeEnv().env);
  assert.equal(r.headers.get('Cache-Control'), 'no-cache');
});

test('translate has its own site-wide counter', async () => {
  gemini = () => { throw new Error('down'); };
  const { env, sql } = fakeEnv();
  const r = await worker.fetch(post('/api/translate', { zh: '水' }), env);
  assert.equal(r.status, 502);
  const ids = sql.map(([, a]) => a[0]);
  assert.ok(ids.includes('t:*'));
  assert.ok(!ids.includes('*'));
});

test('an empty Gemini answer is not stored as a mnemonic', async () => {
  gemini = async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: '{"mnemonic": "  "}' }] } }] }));
  const { env, sql } = fakeEnv();
  const r = await worker.fetch(post('/api/explain', { ch: '水', lang: 'en' }), env);
  assert.equal(r.status, 502);
  assert.ok(!sql.some(([q]) => q.includes('INTO mnemonics')));
});

test('a good answer is stored', async () => {
  gemini = async () => new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: '{"mnemonic": "Rain drops"}' }] } }] }));
  const { env, sql } = fakeEnv();
  const r = await worker.fetch(post('/api/explain', { ch: '水', lang: 'en' }), env);
  assert.equal(r.status, 200);
  assert.ok(sql.some(([q, a]) => q.includes('INTO mnemonics') && a.includes('Rain drops')));
});

test('the Yandex verification file is served at its exact address (200, no redirect)', async () => {
  const { env } = fakeEnv();
  let asked = null;
  env.ASSETS = { fetch: async u => { asked = new URL(u).pathname; return new Response('Verification: 075f1191e804f3a2'); } };
  const r = await worker.fetch(new Request(SITE + '/yandex_075f1191e804f3a2.html'), env);
  assert.equal(r.status, 200);
  assert.equal(asked, '/yandex_075f1191e804f3a2');
});

// anonymous rate-limit keys: HMAC of the IP with IP_HASH_SECRET (a plain SHA-256 of an IPv4 is brute-forceable)
const b64u = buf => Buffer.from(buf).toString('base64url');
const usageKeys = sql => sql.filter(([q]) => q.includes('INTO usage')).map(([, a]) => a[0]);
test('anonymous limits are keyed by an HMAC of the IP when IP_HASH_SECRET is set', async () => {
  gemini = () => { throw new Error('down'); };
  const req = () => post('/api/translate', { zh: '水' }, { 'CF-Connecting-IP': '203.0.113.7' });
  const plain = 't:ip:' + b64u(await crypto.subtle.digest('SHA-256', new TextEncoder().encode('hanzi-burst:203.0.113.7'))).slice(0, 22);
  const a = fakeEnv(); await worker.fetch(req(), a.env);
  assert.equal(usageKeys(a.sql)[0], plain);                  // no secret: old key, still works
  const b = fakeEnv(); b.env.IP_HASH_SECRET = 'test-secret'; await worker.fetch(req(), b.env);
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode('test-secret'), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const mac = 't:ip:' + b64u(await crypto.subtle.sign('HMAC', key, new TextEncoder().encode('hanzi-burst:203.0.113.7'))).slice(0, 22);
  assert.equal(usageKeys(b.sql)[0], mac);
  assert.notEqual(mac, plain);
});

// /api/known needs a session: sign one the way the worker does
async function signedCookie(secret, text) {
  const enc = new TextEncoder();
  const body = b64u(enc.encode(text));
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return `hb_session=${body}.${b64u(await crypto.subtle.sign('HMAC', key, enc.encode(body)))}`;
}
const sessionCookie = (secret, payload = {}) =>
  signedCookie(secret, JSON.stringify({ sub: 'u1', exp: Math.floor(Date.now() / 1000) + 60, ...payload }));
const putKnown = async (env, body) => worker.fetch(new Request(SITE + '/api/known', { method: 'PUT', body: JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', Origin: SITE, Cookie: await sessionCookie(env.SESSION_SECRET) } }), env);

test('known: only hanzi/kana are added; markup characters are dropped', async () => {
  const { env, sql } = fakeEnv(); env.SESSION_SECRET = 's';
  const r = await putKnown(env, { add: ['水', 'マ', '<', '"', 'ab', 7, '𠔼'] });
  assert.equal(r.status, 200);
  const added = sql.filter(([q]) => q.includes('INTO known')).map(([, a]) => a[1]);
  assert.deepEqual(added, ['水', 'マ', '𠔼']);
});

test('known: legacy junk can still be removed', async () => {
  const { env, sql } = fakeEnv(); env.SESSION_SECRET = 's';
  await putKnown(env, { remove: ['<'] });
  assert.ok(sql.some(([q, a]) => q.startsWith('DELETE FROM known') && a[1] === '<'));
});

test('known: a user is capped (409 past the limit)', async () => {
  const full = fakeEnv({ count: 20000 }); full.env.SESSION_SECRET = 's';
  const r = await putKnown(full.env, { add: ['水'] });
  assert.equal(r.status, 409);
  assert.ok(!full.sql.some(([q]) => q.includes('INTO known')));
  const ok = fakeEnv({ count: 10 }); ok.env.SESSION_SECRET = 's';
  assert.equal((await putKnown(ok.env, { add: ['水'] })).status, 200);
  assert.ok(ok.sql.some(([q, a]) => q.includes('INTO known') && a[1] === '水'));
});

/* ---------- daily limits: EXPLAIN_DAILY_LIMIT per person, GLOBAL_DAILY_LIMIT per site ---------- */
// The fake D1 answers each usage bump with usage(key), the counter's value after it; the real upsert SQL is not run here.
// Anonymous people are counted by 'ip:…' (explain) and 't:ip:…' (translate); the site by '*' and 't:*'.
const geminiSays = (field, text) => {
  const calls = [];
  gemini = async (...a) => { calls.push(a); return new Response(JSON.stringify({ candidates: [{ content: { parts: [{ text: JSON.stringify({ [field]: text }) }] } }] })); };
  return calls;
};
const explain = (env, body = {}, headers = {}) => worker.fetch(post('/api/explain', { ch: '水', lang: 'en', ...body }, headers), env);
const translate = (env, body = {}, headers = {}) => worker.fetch(post('/api/translate', { zh: '水', lang: 'en', ...body }, headers), env);
// [route, Gemini's answer field, the person's counter prefix, the site counter]
const LIMITED = [[explain, 'mnemonic', 'ip:', '*'], [translate, 'translation', 't:ip:', 't:*']];

test('a person may make exactly EXPLAIN_DAILY_LIMIT requests a day; the next gets 429 and Gemini is not called', async () => {
  for (const [send, field, own] of LIMITED) {
    const ok = fakeEnv({ usage: k => (k.startsWith(own) ? 15 : 1) });
    const okCalls = geminiSays(field, 'water');
    assert.equal((await send(ok.env)).status, 200, own);
    assert.equal(okCalls.length, 1, own);

    const over = fakeEnv({ usage: k => (k.startsWith(own) ? 16 : 1) });
    const calls = geminiSays(field, 'water');
    const r = await send(over.env);
    assert.equal(r.status, 429, own);
    assert.equal((await r.json()).error, 'rate_limited', own);
    assert.equal(calls.length, 0, own);
    assert.ok(!over.sql.some(([q]) => q.includes('INTO mnemonics')), own);
  }
});

test('the whole site may make exactly GLOBAL_DAILY_LIMIT requests a day; the next gets 429 and Gemini is not called', async () => {
  for (const [send, field, , all] of LIMITED) {
    const ok = fakeEnv({ usage: k => (k === all ? 300 : 1) });
    const okCalls = geminiSays(field, 'water');
    assert.equal((await send(ok.env)).status, 200, all);
    assert.equal(okCalls.length, 1, all);

    const over = fakeEnv({ usage: k => (k === all ? 301 : 1) });
    const calls = geminiSays(field, 'water');
    assert.equal((await send(over.env)).status, 429, all);
    assert.equal(calls.length, 0, all);
  }
});

test('a person over their own limit does not use up the site-wide budget', async () => {
  for (const [send, field, own, all] of LIMITED) {
    const { env, sql } = fakeEnv({ usage: k => (k.startsWith(own) ? 16 : 1) });
    geminiSays(field, 'water');
    assert.equal((await send(env)).status, 429, own);
    assert.ok(!usageKeys(sql).includes(all), all);
  }
});

test('translations do not eat the mnemonic budget', async () => {
  const { env } = fakeEnv({ usage: k => (k.startsWith('t:') ? 1000 : 1) });
  geminiSays('mnemonic', 'Rain drops');
  assert.equal((await explain(env)).status, 200);
});

test('a rate-limited request for one more variant still returns the variants that exist', async () => {
  const have = [{ variant: 1, text: 'Old one' }];
  const { env } = fakeEnv({ mnemonics: have, usage: k => (k.startsWith('ip:') ? 16 : 1) });
  const calls = geminiSays('mnemonic', 'New one');
  const r = await explain(env, { more: true });
  assert.equal(r.status, 429);
  assert.deepEqual((await r.json()).variants, have);
  assert.equal(calls.length, 0);
});

test('cached mnemonics and bad requests do not count against the limits', async () => {
  const calls = geminiSays('mnemonic', 'New one');
  const one = [{ variant: 1, text: 'Old one' }];
  const full = [1, 2, 3].map(variant => ({ variant, text: 'v' + variant }));
  for (const [what, env, sql, send] of [
    ['cached', ...Object.values(fakeEnv({ mnemonics: one })), env => explain(env)],
    ['max variants', ...Object.values(fakeEnv({ mnemonics: full })), env => explain(env, { more: true })],
  ]) {
    const r = await send(env);
    assert.equal(r.status, 200, what);
    assert.equal((await r.json()).cached, true, what);
    assert.deepEqual(usageKeys(sql), [], what);
  }
  const bad = fakeEnv();
  assert.equal((await explain(bad.env, { ch: 'a' })).status, 400);
  assert.equal((await translate(bad.env, { zh: 'hello' })).status, 400);
  assert.deepEqual(usageKeys(bad.sql), []);
  assert.equal(calls.length, 0);
});

test('a signed-in person is counted by their account, an anonymous one by IP', async () => {
  gemini = () => { throw new Error('down'); };   // the counters are bumped before Gemini is asked
  const signedIn = fakeEnv(); signedIn.env.SESSION_SECRET = 's';
  const cookie = { Cookie: await sessionCookie('s') };
  await explain(signedIn.env, {}, cookie);
  await translate(signedIn.env, {}, cookie);
  assert.deepEqual(usageKeys(signedIn.sql), ['u1', '*', 't:u1', 't:*']);

  const anon = fakeEnv();
  await explain(anon.env);
  await translate(anon.env);
  const keys = usageKeys(anon.sql);
  assert.equal(keys.length, 4);
  assert.match(keys[0], /^ip:/);
  assert.equal(keys[1], '*');
  assert.match(keys[2], /^t:ip:/);
  assert.equal(keys[3], 't:*');
});

test('without EXPLAIN_DAILY_LIMIT and GLOBAL_DAILY_LIMIT the limits are 30 per person and 300 per site', async () => {
  for (const [send, field, own, all] of LIMITED) {
    const status = async usage => {
      const { env } = fakeEnv({ usage });
      delete env.EXPLAIN_DAILY_LIMIT;
      delete env.GLOBAL_DAILY_LIMIT;
      geminiSays(field, 'water');
      return (await send(env)).status;
    };
    assert.equal(await status(k => (k.startsWith(own) ? 30 : 1)), 200, own);
    assert.equal(await status(k => (k.startsWith(own) ? 31 : 1)), 429, own);
    assert.equal(await status(k => (k === all ? 300 : 1)), 200, all);
    assert.equal(await status(k => (k === all ? 301 : 1)), 429, all);
  }
});

test('a limit that is not a whole number falls back to the default instead of switching the limit off', async () => {
  // parseInt('abc') is NaN, and `n > NaN` is always false: before, a typo in wrangler.toml meant no limit at all.
  for (const bad of ['abc', 'unlimited', '1e3', '0x10', '-5', '2.5', ' ']) {
    for (const [send, field, own, all] of LIMITED) {
      const status = async (name, usage) => {
        const { env } = fakeEnv({ usage });
        env[name] = bad;
        geminiSays(field, 'water');
        return (await send(env)).status;
      };
      assert.equal(await status('EXPLAIN_DAILY_LIMIT', k => (k.startsWith(own) ? 30 : 1)), 200, `${own} ${bad}`);
      assert.equal(await status('EXPLAIN_DAILY_LIMIT', k => (k.startsWith(own) ? 31 : 1)), 429, `${own} ${bad}`);
      assert.equal(await status('GLOBAL_DAILY_LIMIT', k => (k === all ? 300 : 1)), 200, `${all} ${bad}`);
      assert.equal(await status('GLOBAL_DAILY_LIMIT', k => (k === all ? 301 : 1)), 429, `${all} ${bad}`);
    }
  }
});

test('a limit of 0 closes the route, and a number in wrangler.toml works like a string', async () => {
  for (const [send, field, own, all] of LIMITED) {
    for (const name of ['EXPLAIN_DAILY_LIMIT', 'GLOBAL_DAILY_LIMIT']) {
      const { env } = fakeEnv();
      env[name] = '0';
      const calls = geminiSays(field, 'water');
      assert.equal((await send(env)).status, 429, `${name}=0`);
      assert.equal(calls.length, 0, `${name}=0`);
    }
    const status = async (name, value, usage) => {
      const { env } = fakeEnv({ usage });
      env[name] = value;
      geminiSays(field, 'water');
      return (await send(env)).status;
    };
    assert.equal(await status('EXPLAIN_DAILY_LIMIT', 15, k => (k.startsWith(own) ? 15 : 1)), 200, own);
    assert.equal(await status('EXPLAIN_DAILY_LIMIT', 15, k => (k.startsWith(own) ? 16 : 1)), 429, own);
    assert.equal(await status('GLOBAL_DAILY_LIMIT', 300, k => (k === all ? 301 : 1)), 429, all);
  }
});

/* ---------- 401: /api/known needs a valid session ---------- */
test('known: a valid session gets in (control for the 401 cases below)', async () => {
  const { env } = fakeEnv(); env.SESSION_SECRET = 's';
  const r = await worker.fetch(new Request(SITE + '/api/known', { headers: { Cookie: await sessionCookie('s') } }), env);
  assert.equal(r.status, 200);
});

test('known: no cookie, a forged, expired or broken one, or no SESSION_SECRET all get 401 and touch nothing', async () => {
  const now = Math.floor(Date.now() / 1000);
  const cases = [
    ['no cookie', null, 's'],
    ['signed with another secret', await sessionCookie('not-the-secret'), 's'],
    ['expired', await sessionCookie('s', { exp: now - 1 }), 's'],
    ['no expiry', await sessionCookie('s', { exp: undefined }), 's'],
    ['signed, but not JSON', await signedCookie('s', 'not json'), 's'],
    ['not base64', 'hb_session=%%%.###', 's'],
    ['no signature', 'hb_session=abc', 's'],
    ['sign-in not set up (no SESSION_SECRET)', await sessionCookie('s'), undefined],
  ];
  for (const [what, cookie, secret] of cases) {
    for (const [method, p] of [['GET', '/api/known'], ['PUT', '/api/known'], ['GET', '/api/known/x']]) {
      const { env, sql } = fakeEnv();
      if (secret) env.SESSION_SECRET = secret;
      const headers = { 'Content-Type': 'application/json', Origin: SITE, ...(cookie ? { Cookie: cookie } : {}) };
      const body = method === 'PUT' ? JSON.stringify({ add: ['水'] }) : undefined;
      const r = await worker.fetch(new Request(SITE + p, { method, headers, body }), env);
      assert.equal(r.status, 401, `${what}: ${method} ${p}`);
      assert.deepEqual(sql, [], `${what}: ${method} ${p}`);
    }
  }
});

/* ---------- 401: Google sign-in ---------- */
// Google's tokeninfo is fetched through the same stubbed fetch() as Gemini
const tokeninfo = (fields = {}, status = 200) => {
  const calls = [];
  gemini = async u => {
    calls.push(String(u));
    return new Response(JSON.stringify({ aud: 'client-1', iss: 'https://accounts.google.com', email_verified: 'true', sub: 'g1', email: 'a@example.com', name: 'A', ...fields }), { status });
  };
  return calls;
};
const loginEnv = () => { const e = fakeEnv(); e.env.GOOGLE_CLIENT_ID = 'client-1'; e.env.SESSION_SECRET = 's'; return e; };
const login = (env, body = { credential: 'tok' }) => worker.fetch(post('/api/auth/google', body), env);

test('Google sign-in: a valid token creates the user and sets the session cookie (control)', async () => {
  const calls = tokeninfo();
  const { env, sql } = loginEnv();
  const r = await login(env);
  assert.equal(r.status, 200);
  assert.match(r.headers.get('Set-Cookie') || '', /^hb_session=[^;.]+\.[^;]+; Path=\/; HttpOnly; Secure; SameSite=Lax; Max-Age=\d+$/);
  assert.ok(sql.some(([q, a]) => q.includes('INTO users') && a[0] === 'g1'));
  assert.deepEqual(calls, ['https://oauth2.googleapis.com/tokeninfo?id_token=tok']);
});

test('Google sign-in: a bad token gets 401, no cookie and no user row', async () => {
  const cases = [
    ['no credential', () => tokeninfo(), {}],
    ['tokeninfo rejects the token (its body is not trusted)', () => tokeninfo({}, 400)],
    ['token for another app (aud)', () => tokeninfo({ aud: 'someone-else' })],
    ['token not issued by Google (iss)', () => tokeninfo({ iss: 'https://evil.example' })],
    ['email not verified', () => tokeninfo({ email_verified: 'false' })],
  ];
  for (const [what, stub, body] of cases) {
    const calls = stub();
    const { env, sql } = loginEnv();
    const r = await login(env, body);
    assert.equal(r.status, 401, what);
    assert.equal((await r.json()).error, 'invalid_token', what);
    assert.equal(r.headers.get('Set-Cookie'), null, what);
    assert.ok(!sql.some(([q]) => q.includes('INTO users')), what);
    assert.equal(calls.length, what === 'no credential' ? 0 : 1, what);
  }
});
