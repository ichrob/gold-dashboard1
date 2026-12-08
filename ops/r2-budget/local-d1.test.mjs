// CI-only D1 runtime test; no Cloudflare credentials, resource creation or remote binding.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {reserveR2Budget} from './reserve.mjs';

assert.equal(process.env.BOB_R2_LOCAL_D1, '1', 'explicit local-only test gate');
assert.ok(process.env.WRANGLER_DIR, 'pinned Wrangler package path required');
const require = createRequire(join(process.env.WRANGLER_DIR, 'package.json'));
const {Miniflare} = require('miniflare');
const mf = new Miniflare({workers: [{
  name: 'bob-r2-budget-test',
  modules: true,
  script: 'export default { fetch() { return new Response("local test only"); } }',
  compatibilityDate: '2026-07-01',
  d1Databases: {DB: '00000000-0000-4000-8000-000000000001'},
}]});
try {
  const db = await mf.getD1Database('DB', 'bob-r2-budget-test');
  const schema = await readFile(new URL('./schema.sql', import.meta.url), 'utf8');
  // Split only at known top-level declarations, not the semicolons in triggers.
  const ddl = schema.split(/(?=^CREATE (?:TABLE|VIEW|TRIGGER) )/m)
    .filter(x => x.startsWith('CREATE '))
    .map(x => x.slice(0, x.lastIndexOf(';') + 1));
  assert.equal(ddl.length, 5);
  const setup = await db.batch(ddl.map(sql => db.prepare(sql)));
  assert.ok(setup.every(x => x.success === true));
  const now = Date.now();
  await db.prepare('INSERT INTO bob_r2_budget_state_v1 VALUES (1,?,?,?,?,?,?,?,?,0,0,0)')
    .bind(now-1000000, now+1000000, now-1000, 1, 1, 8999999900, 899999, 8999999).run();
  const direct = await db.prepare('INSERT INTO bob_r2_budget_reservations_v1 VALUES (?,?,?,?,?)')
    .bind('ack', Date.now(), 1, 1, 1).run();
  console.log('Local D1 INSERT success/meta.changes:', direct.success, direct.meta?.changes);
  assert.equal(direct.success, true);
  assert.equal(direct.meta?.changes, 1, 'adapter requires exactly one direct INSERT change despite trigger');
  const counters = () => db.prepare('SELECT reserved_bytes,reserved_a,reserved_b FROM bob_r2_budget_state_v1').first();
  assert.deepEqual(await counters(), {reserved_bytes:1,reserved_a:1,reserved_b:1});
  assert.equal(await reserveR2Budget(db,'blocked',{bytes:0,classA:0,classB:1}),false);
  // A fresh isolated fixture, not a production reset.
  await db.prepare('UPDATE bob_r2_budget_state_v1 SET class_a_upper=899998,class_b_upper=8999998').run();
  assert.equal(await reserveR2Budget(db,'ack',{bytes:1,classA:1,classB:1}),false);
  const competing = await Promise.all(Array.from({length:16},(_,i)=>
    reserveR2Budget(db,'parallel-'+i,{bytes:1,classA:1,classB:1})));
  assert.equal(competing.filter(Boolean).length,1);
  assert.deepEqual(await counters(),{reserved_bytes:2,reserved_a:2,reserved_b:2});
  assert.equal((await db.prepare('SELECT level FROM bob_r2_budget_status_v1').first()).level,'stop');
  // DB-clock stale and expiry races with a plausible client timestamp.
  for (const kind of ['stale','expired']) {
    const t=Date.now();
    await db.prepare('UPDATE bob_r2_budget_state_v1 SET observed_ms=?,period_end_ms=?,class_a_upper=0,class_b_upper=0,peak_bytes_upper=0')
      .bind(kind==='stale'?t-301000:t-5000,kind==='expired'?t-1000:t+1000000).run();
    await assert.rejects(db.prepare('INSERT INTO bob_r2_budget_reservations_v1 VALUES (?,?,?,?,?)')
      .bind(kind,t-2000,1,1,1).run());
    assert.deepEqual(await counters(),{reserved_bytes:2,reserved_a:2,reserved_b:2});
  }
  console.log('Local D1 runtime: trigger, direct ACK, duplicate, concurrency, caps and DB-clock regressions passed.');
} finally {
  await mf.dispose();
}
