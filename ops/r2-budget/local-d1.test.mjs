// CI-only D1 runtime test; no Cloudflare credentials, resource creation or remote binding.
import assert from 'node:assert/strict';
import {readFile, mkdtemp, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {reserveR2Budget} from './reserve.mjs';
import {refreshR2Budget} from './refresh.mjs';

assert.equal(process.env.BOB_R2_LOCAL_D1, '1', 'explicit local-only test gate');
assert.ok(process.env.WRANGLER_DIR, 'pinned Wrangler package path required');
const require = createRequire(join(process.env.WRANGLER_DIR, 'package.json'));
const {getPlatformProxy} = require('wrangler');
const directory = await mkdtemp(join(tmpdir(), 'bob-r2-d1-local-'));
let platform;
try {
  const configPath = join(directory, 'wrangler.json');
  await writeFile(join(directory,'worker.mjs'), 'export default { fetch() { return new Response("local test only"); } }');
  await writeFile(configPath, JSON.stringify({
    name:'bob-r2-budget-test',
    main:'worker.mjs',
    compatibility_date:'2026-07-01',
    d1_databases:[{binding:'DB',database_name:'bob-r2-budget-test',
      database_id:'00000000-0000-4000-8000-000000000001',remote:false}],
  }));
  // Public Wrangler API owns the installed runtime-version-specific configuration.
  platform = await getPlatformProxy({configPath,persist:false,remoteBindings:false});
  const db = platform.env.DB;
  const schema = await readFile(new URL('./schema.sql', import.meta.url), 'utf8');
  // Split only at known top-level declarations, not the semicolons in triggers.
  const ddl = schema.split(/(?=^CREATE (?:TABLE|VIEW|TRIGGER) )/m)
    .filter(x => x.startsWith('CREATE '))
    .map(x => x.slice(0, x.lastIndexOf(';') + 1));
  assert.equal(ddl.length, 5);
  const setup = await db.batch(ddl.map(sql => db.prepare(sql)));
  assert.ok(setup.every(x => x.success === true));
  const now = Date.now(), utc = new Date(now);
  const initialStart = Date.UTC(utc.getUTCFullYear(),utc.getUTCMonth(),1);
  const initialEnd = Date.UTC(utc.getUTCFullYear(),utc.getUTCMonth()+1,1);
  await db.prepare('INSERT INTO bob_r2_budget_state_v1 VALUES (1,?,?,?,?,?,?,?,?,0,0,0)')
    .bind(initialStart, initialEnd, Math.max(initialStart,now-1000), 1, 1, 8999999900, 899999, 8999999).run();
  // A recent in-range timestamp is insufficient for a shifted billing period.
  for (const [start,end] of [[initialStart-1000,initialEnd],[initialStart,initialEnd+1000]]) {
    await db.prepare('UPDATE bob_r2_budget_state_v1 SET period_start_ms=?,period_end_ms=?').bind(start,end).run();
    assert.equal((await db.prepare('SELECT level FROM bob_r2_budget_status_v1').first()).level,'unknown');
    assert.equal(await reserveR2Budget(db,'wrong-month',{bytes:1,classA:1,classB:1}),false);
    assert.equal((await db.prepare('SELECT COUNT(*) AS n FROM bob_r2_budget_reservations_v1').first()).n,0);
  }
  await db.prepare('UPDATE bob_r2_budget_state_v1 SET period_start_ms=?,period_end_ms=?').bind(initialStart,initialEnd).run();
  const direct = await db.prepare('INSERT INTO bob_r2_budget_reservations_v1 VALUES (?,?,?,?,?) RETURNING reservation_id')
    .bind('ack', Date.now(), 1, 1, 1).all();
  console.log('Local D1 INSERT success/meta.changes:', direct.success, direct.meta?.changes);
  assert.equal(direct.success, true);
  assert.equal(direct.meta?.changes, 2, 'INSERT plus AFTER trigger UPDATE');
  assert.deepEqual(direct.results,[{reservation_id:'ack'}]);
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
    const observed = kind==='stale'?t-301000:t-5000;
    await db.prepare('UPDATE bob_r2_budget_state_v1 SET period_start_ms=?,observed_ms=?,period_end_ms=?,class_a_upper=0,class_b_upper=0,peak_bytes_upper=0')
      .bind(Math.min(initialStart,observed),observed,kind==='expired'?t-1000:initialEnd).run();
    await assert.rejects(db.prepare('INSERT INTO bob_r2_budget_reservations_v1 VALUES (?,?,?,?,?)')
      .bind(kind,t-2000,1,1,1).run());
    assert.deepEqual(await counters(),{reserved_bytes:2,reserved_a:2,reserved_b:2});
  }
  // Switch only the isolated test fixture to the real current UTC month.
  // Derive times from the same DB clock used by the guard.
  const clock = async () => (await db.prepare('SELECT db_now_ms AS n FROM bob_r2_budget_status_v1').first()).n;
  let t=await clock(), d=new Date(t);
  const period=()=>({
    start:Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),1),
    end:Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,1),
  });
  // At the exact start of a month a strictly older in-month observation
  // cannot exist. Wait at most one short local tick in this test only.
  if(t===period().start){await new Promise(resolve=>setTimeout(resolve,5));t=await clock();d=new Date(t);}
  const {start,end}=period();
  await db.prepare('UPDATE bob_r2_budget_state_v1 SET period_start_ms=?,period_end_ms=?,observed_ms=?,peak_bytes_upper=100,class_a_upper=20,class_b_upper=30,coverage_verified=1,standard_only=1')
    .bind(start,end,Math.max(start,t-1000)).run();
  const row = () => db.prepare('SELECT observed_ms,peak_bytes_upper,class_a_upper,class_b_upper,reserved_bytes,reserved_a,reserved_b FROM bob_r2_budget_state_v1').first();
  const evidence={periodStartMs:start,periodEndMs:end,observedMs:t,
    peakBytesUpper:50,classAUpper:25,classBUpper:10,coverageVerified:true,standardOnlyVerified:true};
  assert.equal(await refreshR2Budget(db,evidence),true);
  assert.deepEqual(await row(),{observed_ms:t,peak_bytes_upper:100,class_a_upper:25,class_b_upper:30,
    reserved_bytes:2,reserved_a:2,reserved_b:2});
  assert.equal(await refreshR2Budget(db,{...evidence,peakBytesUpper:200}),false,'same-clock replay');
  assert.equal(await refreshR2Budget(db,{...evidence,observedMs:t-1}),false,'out-of-order');
  assert.equal(await refreshR2Budget(db,{...evidence,observedMs:t+60000}),false,'future observation');
  assert.equal(await refreshR2Budget(db,{...evidence,periodEndMs:end+1000}),false,'not the pinned month');
  // Unverified, missing or expired-month ledgers cannot be revived here.
  await db.prepare('UPDATE bob_r2_budget_state_v1 SET coverage_verified=0').run();
  assert.equal(await refreshR2Budget(db,{...evidence,observedMs:await clock()}),false);
  assert.deepEqual(await counters(),{reserved_bytes:2,reserved_a:2,reserved_b:2});
  console.log('Local D1 same-month monotone refresh, replay and preserved reservations passed.');
  console.log('Local D1 runtime: trigger, direct ACK, duplicate, concurrency, caps and DB-clock regressions passed.');
} finally {
  try { if (platform) await platform.dispose(); }
  finally { await rm(directory,{recursive:true,force:true}); }
}
