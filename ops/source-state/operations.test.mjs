import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import worker from './worker.mjs';

test('original times, immutable retries, repair evidence, verified archive', async () => {
  const sql = new DatabaseSync(':memory:');
  sql.exec(readFileSync(new URL('./operations-schema.sql',import.meta.url),'utf8'));
  const session = {prepare:query=>({bind:(...args)=>({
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
  sql.exec('UPDATE bob_operations_v1 SET received=1');
  await call({op:'put',event:{...e,id:'0'.repeat(32),stage:'transport',payload:{outcome:'ok'}}});
  await Promise.all(pending);
  const packed=await new Response(new Blob([[...kv.values()][0]]).stream().pipeThrough(new DecompressionStream('gzip'))).json();
  assert.equal(JSON.parse(packed[0].event).at,at);
  assert.equal(sql.prepare('SELECT count(*) n FROM bob_operation_codes_v1').get().n,0);
  assert.equal(sql.prepare('SELECT count(*) n FROM bob_operations_v1').get().n,1);
  sql.close();
});
