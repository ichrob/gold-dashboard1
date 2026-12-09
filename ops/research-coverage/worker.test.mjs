import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './worker.mjs';

test('authentication precedes database access', async () => {
  const response = await worker.fetch(new Request('https://example.org/daily'), {});
  assert.equal(response.status, 401);
});

test('only fixed campaign and bounded dates are queried', async () => {
  const rows = [{day:'2026-11-27', reported_at:1000, expected:1680, observed:1622, valid:1620}];
  const CATALOG = {prepare(sql) {
    assert.match(sql, /WHERE campaign=\? ORDER BY day DESC LIMIT 20$/);
    return {bind(campaign) {
      assert.equal(campaign, 'better-v1-20261019');
      return {all: async () => ({results:rows})};
    }};
  }};
  const response = await worker.fetch(new Request('https://example.org/daily', {
    headers:{Authorization:'Bearer fixture'}
  }), {READ_TOKEN:'fixture', CATALOG});
  assert.equal(response.headers.get('Cache-Control'), 'private, no-store');
  assert.deepEqual((await response.json()).days, rows);
});

test('health requires the workflow identity before making any data request', async () => {
  const env = new Proxy({}, { get() { throw new Error('Unexpected resource access'); } });
  const request = new Request('https://example.org/aiven-health');
  assert.equal((await worker.fetch(request, env)).status, 403);
  assert.equal((await worker.fetch(new Request(request, { method: 'POST' }), env)).status, 405);
});
