/* Actual authenticated Worker read handler; no provider or persistent resource. */
const assert = require('node:assert/strict');
const test = require('node:test');
const workerModule = import('./ops/source-state/worker.mjs');

function setup(options = {}) {
  const calls = {session: 0, select: 0, batch: 0, fetch: 0};
  const session = {
    prepare() {
      return {bind() {return {first() {
        calls.select++;
        if (options.readFailure) throw new Error('Synthetic read failure');
        return options.empty ? null : {at: 123, payload: '{"originalReport":true}'};
      }}}};
    },
    batch(statements) {calls.batch++; return statements.map(() => ({success: true}));},
  };
  const env = {WRITE_TOKEN: 'synthetic-auth', DB: {withSession() {calls.session++; return session;}}};
  async function call(body = {op: 'read', views: [{name: 'android-diagnostic-status', key: 'default', since: 0}]}, auth = true) {
    const payload = JSON.stringify(body);
    const request = new Request('https://fixture.invalid/v1/status-views', {method: 'POST', body: payload,
      headers: {'Content-Length': String(Buffer.byteLength(payload)), ...(auth ? {Authorization: 'Bearer synthetic-auth'} : {})}});
    const {default: worker} = await workerModule;
    return worker.fetch(request, env, {waitUntil() {throw new Error('Unexpected background work');}});
  }
  return {env, calls, call};
}

test('authenticated ordinary read adds exact dated configuration without more SQL or execution', async t => {
  t.mock.method(globalThis, 'fetch', () => {throw new Error('Unexpected additional fetch');});
  const {env, calls, call} = setup();
  env.PRIVATE_TOKEN = 'PRIVATE_FIXTURE_NOT_RETURNED';
  const before = Date.now();
  const response = await call();
  const after = Date.now();
  assert.equal(response.status, 200);
  const value = await response.json();
  assert.deepEqual(value['android-diagnostic-status'], {at: 123, report: {originalReport: true}});
  const metadata = value._ownerCloudflareConfig;
  assert.deepEqual(Object.keys(metadata).sort(), ['schemaVersion', 'source', 'scope', 'readOnly', 'realOrders',
    'observedAt', 'classicDispatchEnabled', 'classicWriterBound'].sort());
  assert.deepEqual({...metadata, observedAt: null}, {schemaVersion: 1, source: 'cloudflare-source-state',
    scope: 'dispatcher-configuration', readOnly: true, realOrders: false, observedAt: null,
    classicDispatchEnabled: false, classicWriterBound: false});
  assert.ok(Date.parse(metadata.observedAt) >= before && Date.parse(metadata.observedAt) <= after);
  assert.ok(Buffer.byteLength(JSON.stringify(metadata), 'utf8') <= 1024);
  assert.equal(JSON.stringify(value).includes('PRIVATE_FIXTURE_NOT_RETURNED'), false);
  assert.deepEqual(calls, {session: 1, select: 1, batch: 0, fetch: 0});
});

test('exact dispatch predicate and callable binding are separate facts and never invoke the binding', async () => {
  for (const flag of [undefined, '0', '1', 1, true, 'true']) {
    for (const bound of [false, true]) {
      const {env, call} = setup({empty: true});
      env.CLASSIC_CAMPAIGN_ENABLED = flag;
      env.CLASSIC_WRITER = bound ? {fetch() {throw new Error('No dispatch allowed');}} : {fetch: true};
      const value = await (await call()).json();
      assert.deepEqual(Object.keys(value), ['_ownerCloudflareConfig']);
      assert.equal(value._ownerCloudflareConfig.classicDispatchEnabled, flag === '1');
      assert.equal(value._ownerCloudflareConfig.classicWriterBound, bound);
    }
  }
});

test('unauthorized, invalid, save and failed reads do not manufacture observations', async () => {
  const denied = setup();
  assert.equal((await denied.call(undefined, false)).status, 403);
  assert.deepEqual(denied.calls, {session: 0, select: 0, batch: 0, fetch: 0});
  const invalid = setup();
  assert.equal((await invalid.call({op: 'read', views: []})).status, 400);
  assert.equal(invalid.calls.select, 0);
  const saved = setup();
  const reply = await saved.call({op: 'save', name: 'android-diagnostic-status', key: 'default',
    at: Date.now() / 1000, report: {originalReport: true}});
  assert.equal(await reply.json(), true);
  assert.equal(saved.calls.batch, 1);
  assert.equal(saved.calls.select, 0);
  const failed = setup({readFailure: true});
  await assert.rejects(failed.call(), /Synthetic read failure/);
  assert.equal(failed.calls.select, 1);
});

test('optional configuration inspection failure leaves the successful ordinary report intact', async () => {
  const {env, call, calls} = setup();
  Object.defineProperty(env, 'CLASSIC_WRITER', {get() {throw new Error('PRIVATE_ENV_FAILURE');}});
  const value = await (await call()).json();
  assert.deepEqual(value, {'android-diagnostic-status': {at: 123, report: {originalReport: true}}});
  assert.equal(calls.select, 1);
  assert.equal(calls.batch, 0);
});
