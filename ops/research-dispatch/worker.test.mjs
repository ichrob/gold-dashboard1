import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import worker, {dueDay} from './worker.mjs';

test('Zurich session including summer time and weekends', () => {
  for (const [t, day] of [['2026-11-27T19:00Z','2026-11-27'], ['2026-11-29T19:00Z',null],
    ['2026-07-01T18:00Z','2026-07-01'], ['2026-11-27T20:00Z',null]])
    assert.equal(dueDay(Date.parse(t)), day);
});

test('duplicate dispatch, lease expiration, stale acknowledgement and completion', async t => {
  let now = Date.parse('2026-11-27T19:00Z');
  t.mock.method(Date, 'now', () => now);
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  db.exec(readFileSync(new URL('./schema.sql', import.meta.url), 'utf8'));
  const env = {DEVICE_TOKEN:'test', DB:{prepare(sql) {
    const stmt = db.prepare(sql);
    return {bind:(...args) => ({first:() => stmt.get(...args), run:() => stmt.run(...args)})};
  }}};
  const call = (path, headers={}) => worker.fetch(new Request('https://example.org'+path, {
    method:'POST', headers:{Authorization:'Bearer test', ...headers}}), env);
  await worker.scheduled({scheduledTime:now},env);
  await worker.scheduled({scheduledTime:now},env);
  assert.equal((await call('/claim',{Authorization:'invalid'})).status,403);
  const first = await (await call('/claim')).json();
  assert.equal((await call('/claim')).status,204);
  now += 600001;
  const second = await (await call('/claim')).json();
  const finish = job => call('/complete',{'X-Report-Day':job.day,'X-Report-Lease':job.lease});
  assert.equal((await finish(first)).status,409);
  assert.equal((await finish(second)).status,204);
  assert.equal((await call('/claim')).status,204);
});

test('native and Termux registrations cannot both claim a day', async () => {
  const call = path => new Request('https://example.org'+path, {method:'POST',headers:{Authorization:'Bearer old'}});
  assert.equal((await worker.fetch(call('/native/claim'),{DEVICE_TOKEN:'old'})).status,403);
  assert.equal((await worker.fetch(call('/claim'),{DEVICE_TOKEN:'old',RESEARCH_EXECUTOR:'bob-handy'})).status,403);
  assert.equal((await worker.fetch(call('/native/claim'),{DEVICE_TOKEN:'old',RESEARCH_EXECUTOR:'bob-handy'})).status,403);
});
