import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import worker, {dueDay, researchAdmissionEnabled} from './worker.mjs';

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
  const env = {DEVICE_TOKEN:'test', RESEARCH_PAUSED:'0', DB:{prepare(sql) {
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

test('paired native phone reads only leased historical pages and completes once', async t => {
  const now = Date.parse('2026-12-02T19:10Z');
  t.mock.method(Date,'now',()=>now);
  const keys = await crypto.subtle.generateKey({name:'RSASSA-PKCS1-v1_5',modulusLength:2048,
    publicExponent:new Uint8Array([1,0,1]),hash:'SHA-256'},true,['sign','verify']);
  const db = new DatabaseSync(':memory:');
  t.after(()=>db.close());
  db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
  const env = {NATIVE_PUBLIC_KEY:Buffer.from(await crypto.subtle.exportKey('spki',keys.publicKey)).toString('base64'),
    RESEARCH_EXECUTOR:'bob-handy',RESEARCH_PAUSED:'1',NATIVE_ARCHIVE_MANIFEST:'a'.repeat(64),ARCHIVE_READ_TOKEN:'test-only',
    DB:{prepare(sql){const stmt=db.prepare(sql);return {bind:(...args)=>({run:()=>stmt.run(...args),first:()=>stmt.get(...args)})};}}};
  async function post(path,day='',lease='') {
    const stamp=String(now/1000), message=[stamp,'POST',path,day,lease].join('\n');
    const signature=await crypto.subtle.sign('RSASSA-PKCS1-v1_5',keys.privateKey,new TextEncoder().encode(message));
    return worker.fetch(new Request('https://example.test'+path,{method:'POST',headers:{'X-Device-Time':stamp,
      'X-Device-Signature':Buffer.from(signature).toString('base64'),'X-Report-Day':day,'X-Report-Lease':lease}}),env);
  }
  await worker.scheduled({scheduledTime:now},env);
  assert.equal((await post('/native/claim')).status,204);
  env.RESEARCH_PAUSED='0';
  const claim=await (await post('/native/claim')).json();
  assert.equal(claim.day,'2026-12-02');
  const page='/native/page?before='+now;
  assert.equal((await post(page,claim.day,'wrong')).status,409);
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    assert.equal(new URL(url).host,'bob-source-state.robsimon.workers.dev');
    assert.equal(new URL(url).searchParams.get('beforeOpenTime'),String(now));
    assert.equal(options.headers.Authorization,'Bearer test-only');
    return Response.json({key:'biquote/1m'});
  });
  assert.equal((await post(page,claim.day,claim.lease)).status,200);
  env.RESEARCH_PAUSED='1';
  assert.equal((await post('/native/complete',claim.day,claim.lease)).status,409);
  env.RESEARCH_PAUSED='0';
  assert.equal((await post('/native/complete',claim.day,claim.lease)).status,204);
  assert.equal((await post('/native/complete',claim.day,claim.lease)).status,409);
});

test('owner research admission is explicit and fail-closed', () => {
  assert.equal(researchAdmissionEnabled({RESEARCH_PAUSED:'0'}), true);
  for (const value of ['1', undefined, '', 'unexpected']) {
    assert.equal(researchAdmissionEnabled({RESEARCH_PAUSED:value}), false);
  }
});

test('paused legacy executor never checks out a weekday assignment', async t => {
  t.mock.method(Date, 'now', () => Date.parse('2026-12-07T19:05:00Z'));
  let assignments = 0;
  const env = {DEVICE_TOKEN: 'fixture', DB: {prepare() {
    assignments++;
    return {bind: () => ({first: () => ({report_day: '2026-12-07'})})};
  }}};
  const claim = () => worker.fetch(new Request('https://example.test/claim', {
    method: 'POST', headers: {Authorization: 'Bearer fixture'}
  }), env);
  for (const paused of ['1', undefined, '', 'unexpected']) {
    env.RESEARCH_PAUSED = paused;
    assert.equal((await claim()).status, 204);
  }
  assert.equal(assignments, 0);
  env.RESEARCH_PAUSED = '0';
  assert.equal((await claim()).status, 200);
  assert.equal(assignments, 1);
});

test('paused single-day pilot uses the pinned cutoff, one device lease and one compressed signed result', async t => {
  const start = Date.parse('2026-12-07T19:05Z');
  let now = start;
  t.mock.method(Date, 'now', () => now);
  const keys = await crypto.subtle.generateKey({name:'RSASSA-PKCS1-v1_5',modulusLength:2048,
    publicExponent:new Uint8Array([1,0,1]),hash:'SHA-256'},true,['sign','verify']);
  const digest = async data => Buffer.from(await crypto.subtle.digest('SHA-256', data)).toString('hex');
  const day = '2026-12-07', manifest = 'a'.repeat(64), cutoff = Date.parse('2026-12-04T19:06Z')/1000;
  const reference = Buffer.from(JSON.stringify({day,manifest,cutoff,previous:null,referenceReportSha:'c'.repeat(64)}));
  let writes = 0;
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
  const env = {NATIVE_PUBLIC_KEY:Buffer.from(await crypto.subtle.exportKey('spki',keys.publicKey)).toString('base64'),
    RESEARCH_EXECUTOR:'bob-handy',RESEARCH_PAUSED:'1',NATIVE_ARCHIVE_MANIFEST:manifest,ARCHIVE_READ_TOKEN:'fixture',
    SAMSUNG_PILOT_DAY:day,PILOT_REFERENCE_SHA:await digest(reference),
    DB:{prepare(sql){const stmt=db.prepare(sql);return {bind:(...args)=>({run:()=>stmt.run(...args),first:()=>stmt.get(...args)})};}},
    PILOT_REPORTS:{get:async key => {assert.equal(key,'research/samsung-pilot/'+day+'/reference.json');return new Blob([reference]);},
      put:async (key,zip,opts) => {
        assert.equal(key,'research/samsung-pilot/'+day+'/report.json.gz');
        assert.equal(opts.onlyIf.etagDoesNotMatch,'*');
        assert.ok(opts.customMetadata.signature);
        const raw = await new Response(new Blob([zip]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
        assert.equal(await digest(raw),opts.customMetadata.sha256);
        writes++;return {};
      }}};
  async function send(path, lease='', bytes=Buffer.alloc(0)) {
    const stamp=String(now/1000), reportDay=lease?day:'';
    const signature=await crypto.subtle.sign('RSASSA-PKCS1-v1_5',keys.privateKey,Buffer.from([stamp,'POST',path,reportDay,lease].join('\n')));
    return worker.fetch(new Request('https://dispatch.test'+path,{method:'POST',body:bytes,headers:{
      'Content-Length':String(bytes.length),'X-Device-Time':stamp,'X-Report-Day':reportDay,'X-Report-Lease':lease,
      'X-Device-Signature':Buffer.from(signature).toString('base64')}}),env);
  }
  assert.equal((await (await send('/native/mode')).json()).mode,'pilot');
  assert.equal((await send('/native/claim')).status,204);
  await worker.scheduled({scheduledTime:now},env);
  const correct = env.PILOT_REFERENCE_SHA;
  env.PILOT_REFERENCE_SHA='d'.repeat(64);
  assert.equal((await send('/native/pilot/claim')).status,409);
  env.PILOT_REFERENCE_SHA=correct;
  const job=await (await send('/native/pilot/claim')).json();
  assert.equal(job.cutoff,cutoff);
  assert.equal((await send('/native/pilot/claim')).status,204);
  now += 601000;
  assert.equal((await send('/native/pilot/claim')).status,204);
  now = start + 60000;
  t.mock.method(globalThis,'fetch',async url=>{
    assert.equal(new URL(url).hostname,'bob-source-state.robsimon.workers.dev');
    assert.equal(Date.parse(new URL(url).searchParams.get('asOf')),cutoff*1000);
    return Response.json({});
  });
  assert.equal((await send('/native/pilot/page?before='+cutoff*1000,job.lease)).status,200);
  const bytes=Buffer.from(JSON.stringify({automaticOrder:false,version:'test',status:'descriptive_only',evidence:{sha256:'e'.repeat(64)},archiveEvidence:{archiveAsOf:new Date(cutoff*1000).toISOString()},
    operatingSample:{executor:'samsung',runtime:'bob-handy'}}));
  const path='/native/pilot/report?sha='+await digest(bytes);
  assert.equal((await send(path,job.lease,Buffer.from('{}'))).status,400);
  assert.equal((await send(path,job.lease,bytes)).status,204);
  assert.equal((await send(path,job.lease,bytes)).status,409);
  assert.equal(writes,1);
  now = start + 86400000;
  assert.equal((await (await send('/native/mode')).json()).mode,'paused');
  assert.equal((await send('/native/pilot/claim')).status,409);
});
