import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import worker from './worker.mjs';

test('original times, immutable retries, repair evidence, verified archive', async () => {
  const sql = new DatabaseSync(':memory:');
  sql.exec(readFileSync(new URL('./operations-schema.sql',import.meta.url),'utf8'));
  sql.exec(readFileSync(new URL('./operations-archive-cursor.sql',import.meta.url),'utf8'));
  const session = {prepare:query=>({first:()=>sql.prepare(query).get(),bind:(...args)=>({
    all:()=>({results:sql.prepare(query).all(...args)}),run:()=>sql.prepare(query).run(...args)
  })}),batch:stmts=>stmts.map(s=>s.all())};
  const kv = new Map();
  const archive = {put:(key,value)=>kv.set(key,value),get:key=>kv.has(key)?new Blob([kv.get(key)]).stream():null};
  const env = {DB:{withSession:()=>session},WRITE_TOKEN:'test',OPS_ARCHIVE:archive};
  const pending=[];
  async function call(body) {
    const raw=JSON.stringify(body);
    const req=new Request('https://example.invalid/v1/operations',{method:'POST',body:raw,
      headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(raw))}});
    return worker.fetch(req,env,{waitUntil:p=>pending.push(p)});
  }
  const at=Date.now()/1000-1;
  const e={id:'a'.repeat(32),traceId:'b'.repeat(32),stage:'health',at,
    payload:{evidenceVersion:2,goodCodes:['job'],badCodes:[]}};
  assert.equal(await (await call({op:'put',event:e})).json(),true);
  await call({op:'put',event:{...e,payload:{badCodes:['job']}}});
  let report=await (await call({op:'report',repairs:[{code:'job',after:at-1}]})).json();
  assert.equal(report.events.length,1);
  assert.deepEqual(report.totals,[{good:1,bad:0,first:at,last:at}]);
  assert.equal((await call({op:'put',event:{...e,stage:'input'}})).status,400);
  // Include both actual FK-dependent evidence representations.
  env.HEALTH_CODE_STORAGE='compact';
  const compact={...e,id:'c'.repeat(32),payload:{evidenceVersion:2,goodCodes:['compact-job'],badCodes:[]}};
  assert.equal(await (await call({op:'put',event:compact})).json(),true);
  sql.exec('UPDATE bob_operations_v1 SET received=1');
  const oldOriginals=()=>sql.prepare('SELECT * FROM bob_operations_v1 WHERE received=1 ORDER BY id').all();
  const evidence=()=>[
    sql.prepare('SELECT * FROM bob_operation_codes_v1 ORDER BY code,observed,event_id').all(),
    sql.prepare('SELECT * FROM bob_health_samples_v2 ORDER BY flags,observed,event_id').all(),
    sql.prepare('SELECT * FROM bob_health_flags_v2 ORDER BY code,flags').all()
  ];
  const originalsBefore=oldOriginals(), evidenceBefore=evidence();
  assert.equal(originalsBefore.length,2);
  assert.deepEqual(evidenceBefore.map(rows=>rows.length),[1,1,1]);
  const repairs=[{code:'job',after:at-1},{code:'compact-job',after:at-1}];
  const totalsBefore=(await (await call({op:'report',repairs})).json()).totals;
  assert.deepEqual(totalsBefore,[{good:1,bad:0,first:at,last:at},{good:1,bad:0,first:at,last:at}]);
  const trigger={...e,id:'0'.repeat(32),stage:'transport',payload:{outcome:'ok'}};
  assert.equal(await (await call({op:'put',event:trigger})).json(),true);
  await Promise.all(pending);
  assert.equal(kv.size,1);
  const packed=await new Response(new Blob([[...kv.values()][0]]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
  assert.deepEqual(packed,originalsBefore.map(({id,received,event})=>({id,received,event})));
  // A successful gzip readback lacks independent restore and reference
  // parity: neither original nor either dependent evidence may disappear.
  assert.deepEqual(oldOriginals(),originalsBefore);
  assert.deepEqual(evidence(),evidenceBefore);
  assert.equal(sql.prepare('SELECT count(*) n FROM bob_operations_v1').get().n,3);
  assert.deepEqual((await (await call({op:'report',repairs})).json()).totals,totalsBefore);
  // A retry reuses the same archive and does not retire the source.
  assert.equal(await (await call({op:'put',event:trigger})).json(),true);
  await Promise.all(pending);
  assert.equal(kv.size,1);
  assert.deepEqual(oldOriginals(),originalsBefore);
  assert.deepEqual(evidence(),evidenceBefore);
  // An invalid archive readback also preserves all evidence and the ACK.
  const beforeFailure=sql.prepare('SELECT * FROM bob_operations_archive_cursor_v1').get();
  sql.prepare('INSERT INTO bob_operations_v1 VALUES(?,?,?,?,?)').run('e'.repeat(32),'transport',at,2,'{}');
  const beforeRetry=sql.prepare('SELECT * FROM bob_operations_archive_cursor_v1').get();
  archive.get=()=>new Blob(['invalid gzip']).stream();
  assert.equal(await (await call({op:'put',event:trigger})).json(),true);
  await assert.rejects(pending.at(-1));
  assert.deepEqual(sql.prepare('SELECT * FROM bob_operations_archive_cursor_v1').get(),beforeRetry);
  assert.equal(beforeRetry.received,beforeFailure.received);
  assert.deepEqual(oldOriginals(),originalsBefore);
  assert.deepEqual(evidence(),evidenceBefore);
  assert.deepEqual((await (await call({op:'report',repairs})).json()).totals,totalsBefore);
  // Several pages share one receipt time. A concurrent historical import
  // during readback invalidates the pending acknowledgement.
  const cursor=()=>sql.prepare('SELECT * FROM bob_operations_archive_cursor_v1').get();
  const insert=sql.prepare('INSERT INTO bob_operations_v1 VALUES(?,?,?,?,?)');
  for(let i=1;i<=260;i++) insert.run('1'+i.toString(16).padStart(31,'0'),'transport',at,3,'{}');
  const readArchive=key=>kv.has(key)?new Blob([kv.get(key)]).stream():null;
  let interrupted=false;
  archive.get=key=>{
    if(kv.has(key) && !interrupted) {
      interrupted=true;
      insert.run('1'.repeat(31)+'0','transport',at,0.5,'{}');
    }
    return readArchive(key);
  };
  async function advance() {
    assert.equal(await (await call({op:'put',event:trigger})).json(),true);
    await pending.at(-1);
  }
  await advance();
  assert.equal(interrupted,true);
  assert.equal(cursor().received,0.5);
  assert.equal(cursor().event_id,'');
  archive.get=readArchive;
  for(let i=0;i<3;i++) await advance();
  const completed=cursor();
  assert.equal(completed.received,3);
  const archivedIds=new Set();
  for(const value of kv.values()) {
    const stream=new Blob([value]).stream().pipeThrough(new DecompressionStream('gzip'));
    for(const row of await new Response(stream).json()) archivedIds.add(row.id);
  }
  assert.deepEqual(archivedIds,new Set(sql.prepare('SELECT id FROM bob_operations_v1 WHERE received<=3').all().map(r=>r.id)));
  archive.get=()=>assert.fail('fully archived page read again');
  await advance();
  assert.deepEqual(cursor(),completed);
  sql.close();
});

test('repair summaries, episode ordering, signed-receipt lookup and paged delivery history',async()=>{
  const sql=new DatabaseSync(':memory:');
  for(const f of ['operations-schema.sql','ledger-schema.sql'])
    sql.exec(readFileSync(new URL('./'+f,import.meta.url),'utf8'));
  const session={prepare(q) {
    const make=(args)=>({all:()=>({results:sql.prepare(q).all(...args)}),
      run:()=>({meta:{changes:sql.prepare(q).run(...args).changes}})});
    return {...make([]),bind:(...args)=>make(args)};
  },batch:stmts=>stmts.map(s=>{const rows=s.all();return {...rows,meta:{changes:sql.prepare('SELECT changes() n').get().n}}})};
  const env={DB:{withSession:()=>session},WRITE_TOKEN:'test'};
  async function call(op,data={},path='ledger') {
    const body=JSON.stringify({op,...data});
    const response=await worker.fetch(new Request('https://example.invalid/v1/'+path,{method:'POST',
      headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))},body}),env);
    assert.equal(response.status,200);
    return response.json();
  }
  const now=Date.now()/1000, a='a'.repeat(32), b='b'.repeat(32), c='c'.repeat(32);
  const repair=(id,kind,at)=>({type:'repair',id,kind,code:'worker-check',at,received:at});
  await call('seed',{rows:[repair(a,'detected',now-300),repair(b,'repair-verified',now-180)]});
  const stats=await call('episodes',{now}); assert.equal(stats.verified,1);assert.equal(stats.meanRepairSeconds,120);
  assert.equal((await call('repair-summary')).last[0].kind,'repair-verified');
  assert.equal((await call('recoveries'))[0].recurrences,0);
  const event=(id,traceId,payload)=>({id,traceId,at:now-15,stage:'push-delivery',payload});
  const original=event(a,b,{receiptId:c,outcome:'provider-accepted'});
  const receipt=event(b,c,{receiptId:c,receiptState:'clicked',outcome:'browser-receipt'});
  await call('seed',{rows:[original,receipt].map(e=>({id:e.id,type:'delivery',received:e.at,at:e.at,event:e}))});
  const page=await call('delivery-page',{start:now-30,end:now,offset:0});
  assert.deepEqual(page.map(r=>r.id),[a]);assert.equal((await call('receipt-keys',{ids:[b]}))[0].state,'clicked');
  assert.deepEqual(await call('test-receipts',{trace:b}),['clicked']);
});


test('compact evidence matches legacy across retries, mode changes and strict clock boundaries', async (t) => {
  let receiptMs = Date.now();
  t.mock.method(Date, 'now', () => receiptMs);
  function harness() {
    const sql = new DatabaseSync(':memory:');
    sql.exec(readFileSync(new URL('./operations-schema.sql',import.meta.url),'utf8'));
    const db = {prepare(query) {
      return {bind:(...args)=>({all:()=>({results:sql.prepare(query).all(...args)})})};
    }, batch(stmts) {
      sql.exec('BEGIN');
      try { const values=stmts.map(s=>s.all()); sql.exec('COMMIT'); return values; }
      catch (err) { sql.exec('ROLLBACK'); throw err; }
    }};
    const env = {DB:{withSession:()=>db},WRITE_TOKEN:'test'};
    async function call(data) {
      const body=JSON.stringify(data);
      const response=await worker.fetch(new Request('https://example.invalid/v1/operations',
        {method:'POST',headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))},body}),env,{});
      return response.json();
    }
    return {sql,env,call};
  }
  const reference=harness(), mixed=harness();
  const start=Date.now()/1000-1000;
  const events=Array.from({length:48},(_,i)=>({
    stage:'health',id:(i+1).toString(16).padStart(32,'0'),traceId:'a'.repeat(32),at:start+i,
    payload:{goodCodes:i%2?['feed','worker','feed']:['worker','feed'],badCodes:i%4?[]:['feed'],
      evidenceVersion:i%5?2:1}
  }));
  for (const [i,event] of events.entries()) {
    receiptMs += 1000;
    mixed.env.HEALTH_CODE_STORAGE=i>=8 && i<40?'compact':'legacy';
    for (const h of [reference,mixed]) await h.call({op:'put',event});
  }
  for (const mode of ['compact','legacy']) {
    mixed.env.HEALTH_CODE_STORAGE=mode;
    for (const event of events) await mixed.call({op:'put',event:{...event,payload:{badCodes:['changed']}}});
  }
  async function compare() {
    for (const cutoff of [-1,0,8,19,38,47,48]) {
      const request={op:'report',repairs:['feed','worker','changed'].map(code=>({code,after:start+cutoff}))};
      const a=await mixed.call(request), b=await reference.call(request);
      assert.deepEqual(a.totals,b.totals);
      assert.deepEqual(a.events.map(e=>e.id),b.events.map(e=>e.id));
    }
  }
  await compare();
  assert.equal(mixed.sql.prepare('SELECT count(*) n FROM bob_health_samples_v2').get().n,32);
  for (const h of [reference,mixed]) h.sql.prepare('DELETE FROM bob_operations_v1 WHERE observed<=?').run(start+30);
  await compare();
  for (const h of [reference,mixed]) h.sql.close();
});
