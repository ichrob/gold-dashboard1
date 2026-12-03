import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createClient} from '@libsql/client';
import {session, stagingFetch} from './staging.mjs';
import worker from '../worker.mjs';

test('libSQL preserves immutable health evidence, status freshness and atomic writes', async () => {
  const client = createClient({url:'file::memory:'});
  try {
    for (const schema of ['operations-schema','ledger-schema','status-schema'])
      await client.executeMultiple(await readFile(new URL('../'+schema+'.sql',import.meta.url),'utf8'));
    const db = session(client);
    const env = {DB:{withSession:()=>db},WRITE_TOKEN:'test'};
    async function call(path, data) {
      const body = JSON.stringify(data);
      const response = await worker.fetch(new Request('https://example.invalid/v1/'+path, {
        method:'POST', body, headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}
      }), env, {});
      assert.equal(response.status, 200);
      return response.json();
    }
    const at = Date.now()/1000;
    const event = {id:'1'.repeat(32), traceId:'2'.repeat(32), stage:'health', at,
      payload:{evidenceVersion:2,goodCodes:['job'],badCodes:[]}};
    await call('operations',{op:'put',event});
    await call('operations',{op:'put',event:{...event,payload:{badCodes:['job']}}});
    const report = await call('operations',{op:'report',repairs:[{code:'job',after:at-1}]});
    assert.equal(report.events.length,1);
    assert.deepEqual(report.totals,[{good:1,bad:0,first:at,last:at}]);
    const row = {name:'storage-health',key:'default',at,report:{status:'ok'}};
    await call('status-views',{op:'save',...row});
    const read = await call('status-views',{op:'read',views:[{...row,since:at-1}]});
    assert.deepEqual(read['storage-health'].report,row.report);
    await assert.rejects(db.batch([db.prepare('DELETE FROM bob_status_views_v1'),
      db.prepare('INSERT INTO no_such_table VALUES(1)')]));
    assert.equal((await db.prepare('SELECT count(*) n FROM bob_status_views_v1').first()).n,1);
  } finally {
    client.close();
  }
});

for (const mode of ['legacy', 'compact']) {
  test(mode+' retry keeps a transport original out of health evidence', async () => {
    const client = createClient({url:'file::memory:'});
    try {
      await client.executeMultiple(await readFile(new URL('../operations-schema.sql', import.meta.url),'utf8'));
      const db = session(client);
      const env = {DB:{withSession:()=>db}, WRITE_TOKEN:'test', HEALTH_CODE_STORAGE:mode};
      async function call(data) {
        const body = JSON.stringify(data);
        const req = new Request('https://example.invalid/v1/operations', {
          method:'POST', body, headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}
        });
        const response = await worker.fetch(req,env,{});
        assert.equal(response.status,200);
        return response.json();
      }
      const event = {id:'a'.repeat(32), traceId:'b'.repeat(32), stage:'transport',
        at:Date.now()/1000-1, payload:{evidenceVersion:2,goodCodes:['original']}};
      await call({op:'put',event});
      await call({op:'put',event:{...event,stage:'health',payload:{badCodes:['retry']}}});
      const health = {...event,stage:'health',id:'c'.repeat(32)};
      await call({op:'put',event:health});
      await call({op:'put',event:{...health,payload:{badCodes:['retry']}}});
      const report = await call({op:'report',repairs:['original','retry'].map(code=>({code,after:event.at-1}))});
      assert.deepEqual(report.totals,[{good:1,bad:0,first:event.at,last:event.at},{good:0,bad:0,first:null,last:null}]);
      assert.deepEqual(report.events.map(e=>[e.stage,e.id]),[['health',health.id],['transport',event.id]]);
      const sample = await db.prepare('SELECT count(*) n FROM bob_health_samples_v2').first();
      assert.equal(sample.n,mode==='compact'?1:0);
    } finally { client.close(); }
  });
}

test('health evidence is stage-bound and survives compact/legacy retries without duplication', async () => {
  const client = createClient({url:'file::memory:'});
  try {
    await client.executeMultiple(await readFile(new URL('../operations-schema.sql',import.meta.url),'utf8'));
    const db = session(client);
    const env = {DB:{withSession:()=>db},WRITE_TOKEN:'test'};
    const at = Date.now()/1000;
    const evidence = {evidenceVersion:2,goodCodes:['job'],badCodes:[]};
    const event = (id, stage) => ({id:id.repeat(32),traceId:'e'.repeat(32),stage,at,payload:evidence});
    async function call(data) {
      const body = JSON.stringify(data);
      const res = await worker.fetch(new Request('https://example.invalid/v1/operations',{
        method:'POST',body,headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}
      }),env,{});
      assert.equal(res.status,200);
      return res.json();
    }
    const report = after => call({op:'report',repairs:[{code:'job',after}]});
    for (const [mode,id] of [['legacy','a'],['compact','b']]) {
      env.HEALTH_CODE_STORAGE=mode;
      await call({op:'put',event:event(id,'transport')});
      await call({op:'put',event:event(id,'health')});
      assert.deepEqual((await report(at-1)).totals,[{good:0,bad:0,first:null,last:null}]);
      assert.equal((await db.prepare('SELECT stage FROM bob_operations_v1 WHERE id=?').bind(id.repeat(32)).first()).stage,'transport');
    }
    for (const [id,initial,retry] of [['c','legacy','compact'],['d','compact','legacy']]) {
      env.HEALTH_CODE_STORAGE=initial;
      await call({op:'put',event:event(id,'health')});
      env.HEALTH_CODE_STORAGE=retry;
      await call({op:'put',event:{...event(id,'health'),payload:{evidenceVersion:2,goodCodes:[],badCodes:['job']}}});
    }
    assert.deepEqual((await report(at-1)).totals,[{good:2,bad:0,first:at,last:at}]);
    assert.deepEqual((await report(at)).totals,[{good:0,bad:0,first:null,last:null}]);
  } finally {
    client.close();
  }
});

for (const failReadback of [false,true]) {
  test('journal ACK precedes archive completion; readback failure='+failReadback, async () => {
    const client = createClient({url:'file::memory:'});
    const tasks = [];
    let closeCount = 0;
    let archiveBytes;
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    try {
      for (const name of ['operations-schema','operations-archive-cursor'])
        await client.executeMultiple(await readFile(new URL('../'+name+'.sql',import.meta.url),'utf8'));
      const old = Date.now()/1000-8*86400;
      const archivedId = 'a'.repeat(32);
      await client.execute({sql:'INSERT INTO bob_operations_v1 VALUES (?,?,?,?,?)',
        args:[archivedId,'health',old,old,'{}']});
      await client.execute({sql:'INSERT INTO bob_operation_codes_v1 VALUES (?,?,?,?,?)',
        args:['job',old,archivedId,1,0]});
      const fetch = stagingFetch(() => ({
        execute: stmt => client.execute(stmt), batch: (stmts,mode) => client.batch(stmts,mode),
        close() { closeCount++; }
      }));
      const archive = {
        async get() {
          await gate;
          if (!archiveBytes || failReadback) return null;
          return new Response(archiveBytes).body;
        },
        async put(key,bytes) { archiveBytes = bytes; }
      };
      const event = {id:'0'.repeat(32),traceId:'b'.repeat(32),stage:'transport',at:Date.now()/1000,payload:{}};
      const body = JSON.stringify({op:'put',event});
      const response = await fetch(new Request('https://example.invalid/v1/operations',{
        method:'POST', body, headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}
      }),{WRITE_TOKEN:'test',OPS_ARCHIVE:archive},{waitUntil(task) { tasks.push(task); }});
      assert.equal(await response.json(),true);
      assert.equal(closeCount,0);
      release();
      const [archived,closed] = await Promise.allSettled(tasks);
      assert.equal(archived.status, failReadback?'rejected':'fulfilled');
      if (failReadback) assert.match(archived.reason.message,/readback incomplete/);
      assert.equal(closed.status,'fulfilled');
      assert.equal(closeCount,1);
      const cursor = await client.execute('SELECT event_id FROM bob_operations_archive_cursor_v1');
      assert.equal(cursor.rows[0].event_id,failReadback?'':archivedId);
      assert.equal((await client.execute('SELECT count(*) n FROM bob_operations_v1')).rows[0].n,2);
      assert.equal((await client.execute('SELECT event_id FROM bob_operation_codes_v1')).rows[0].event_id,archivedId);
    } finally { release(); await Promise.allSettled(tasks); client.close(); }
  });
}

test('per-stage top 20 breaks receipt-time ties by original ID',async () => {
  const client = createClient({url:'file::memory:'});
  try {
    await client.executeMultiple(await readFile(new URL('../operations-schema.sql',import.meta.url),'utf8'));
    const db = session(client);
    const received = Date.now()/1000;
    const ids = Array.from({length:23},(_,i)=>i.toString(16).padStart(32,'0'));
    for (const id of ids)
      await client.execute({sql:'INSERT INTO bob_operations_v1 VALUES (?,?,?,?,?)',
        args:[id,'transport',received,received,JSON.stringify({id,stage:'transport',at:received})]});
    const body = JSON.stringify({op:'report',repairs:[]});
    const request = new Request('https://example.invalid/v1/operations',{method:'POST',body,
      headers:{Authorization:'Bearer t','Content-Length':String(Buffer.byteLength(body))}});
    const response = await worker.fetch(request,{WRITE_TOKEN:'t',DB:{withSession:()=>db}},{});
    assert.deepEqual((await response.json()).events.map(e=>e.id),ids.reverse().slice(0,20));
  } finally { client.close(); }
});
