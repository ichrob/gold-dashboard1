import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createClient} from '@libsql/client';
import {session} from './staging.mjs';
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
