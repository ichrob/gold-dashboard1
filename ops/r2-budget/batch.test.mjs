import test from 'node:test';
import assert from 'node:assert/strict';
import {openR2Batch} from './batch.mjs';

function fixture(){
  const calls=[],reserved=[],seen=new Set();
  const env={R2_BUDGET_BATCH_ENABLED:'1',R2_PRIVATE_STANDARD_VERIFIED:'1',
    R2_D1_HEADROOM_UNTIL_MS:String(Date.now()+120_000),
    R2_BUDGET:{prepare(sql){
      assert.match(sql,/INSERT INTO bob_r2_budget_reservations_v1/);
      return {bind(id,now,bytes,a,b){return{all:async()=>{
        reserved.push({id,bytes,a,b});if(seen.has(id))return {success:false};
        seen.add(id);return {success:true,meta:{changes:2},results:[{reservation_id:id}]};
      }}}}
    }},
    ARCHIVE:{
      async put(key,value,opts){calls.push(['put',key,opts.storageClass]); if(key==='fail')throw Error('provider');return {key}},
      async get(key){calls.push(['get',key]);return {key}},
      async head(key){calls.push(['head',key]);return {key}},
      async list(){calls.push(['list']);return {objects:[]}},
    }};
  return {env,calls,reserved};
}
test('one reservation covers bounded invocation, no extra D1 write per R2 operation',async()=>{
  const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','batch-1',{bytes:4,classA:2,classB:2});
  await r.put('a','ä');await r.put('b',new Uint8Array([1,2]));
  await r.get('a');await r.head('b');
  assert.deepEqual(f.reserved,[{id:'batch-1',bytes:4,a:2,b:2}]);
  assert.equal(f.calls.length,4);
  await assert.rejects(r.put('c','x'),/r2-budget-denied/);
  await assert.rejects(r.get('c'),/r2-budget-denied/);
  assert.equal(f.calls.length,4);assert.equal(r.delete,undefined);
});
test('closed gates, stale headroom, missing ledger never reach provider',async()=>{
  const f=fixture(),limit={bytes:1,classA:1,classB:0};
  f.env.R2_BUDGET_BATCH_ENABLED='0';
  await assert.rejects(openR2Batch(f.env,'ARCHIVE','x',limit),/r2-budget-denied/);
  f.env.R2_BUDGET_BATCH_ENABLED='1';f.env.R2_D1_HEADROOM_UNTIL_MS='1';
  await assert.rejects(openR2Batch(f.env,'ARCHIVE','y',limit),/r2-budget-denied/);
  assert.deepEqual(f.calls,[]);assert.deepEqual(f.reserved,[]);
});
test('unknown D1 result, duplicate reservation, and coverage denial fail closed',async()=>{
  const f=fixture(),limit={bytes:1,classA:1,classB:0};
  await openR2Batch(f.env,'ARCHIVE','x',limit);
  await assert.rejects(openR2Batch(f.env,'ARCHIVE','x',limit),/r2-budget-denied/);
  f.env.R2_BUDGET={prepare(){return {bind(){return {all:async()=>({success:true,results:[]})}}}}};
  await assert.rejects(openR2Batch(f.env,'ARCHIVE','y',limit),/r2-budget-denied/);
  assert.deepEqual(f.calls,[]);
});
test('concurrent requests cannot overspend one allowance and failed writes are burned',async()=>{
  const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','batch-2',{bytes:1,classA:1,classB:0});
  const all=await Promise.allSettled([r.put('fail','a'),r.put('other','b')]);
  assert.deepEqual(all.map(x=>x.status),['rejected','rejected']);
  assert.deepEqual(f.calls,[['put','fail','Standard']]);assert.equal(f.reserved.length,1);
});
test('unknown bodies, storage class changes and huge budgets are denied',async()=>{
  const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','batch-3',{bytes:4,classA:1,classB:0});
  await assert.rejects(r.put('a',new ReadableStream()),/r2-budget-denied/);
  await assert.rejects(r.put('b','abc',{storageClass:'InfrequentAccess'}),/r2-budget-denied/);
  await assert.rejects(r.put('c','abcde'),/r2-budget-denied/);
  await r.put('d','abcd');assert.equal(f.calls.length,1);
  await assert.rejects(openR2Batch(f.env,'ARCHIVE','x',{bytes:129*1024*1024,classA:1,classB:0}),/r2-budget-denied/);
});
test('list consumes Class A, close burns unused quota',async()=>{
  const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','batch-4',{bytes:0,classA:1,classB:1});
  await r.list({limit:1});r.close();await assert.rejects(r.get('a'),/r2-budget-denied/);
  assert.deepEqual(f.calls,[['list']]);assert.equal(f.reserved.length,1);
});
