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

// Mock the documented FixedLengthStream contract in Node, not a claim of
// the real provider runtime. Cloudflare enforces this length in production.
class TestFixedLengthStream {
  constructor(length){
    let seen=0;
    const tx=new TransformStream({
      transform(chunk,controller){
        seen+=chunk.byteLength;
        if(seen>length)throw new Error('length overflow');
        controller.enqueue(chunk);
      },
      flush(){if(seen!==length)throw new Error('length underflow');},
    });
    this.readable=tx.readable;this.writable=tx.writable;
  }
}
const streamOf=arr=>new ReadableStream({start(c){c.enqueue(Uint8Array.from(arr));c.close();}});
test('fixed length is admitted once and preserves all streamed bytes',async()=>{
  globalThis.FixedLengthStream=TestFixedLengthStream;
  try{
    const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','stream-ok',{bytes:3,classA:1,classB:0});
    f.env.ARCHIVE.put=async(key,value,opts)=>{
      assert.equal(opts.storageClass,'Standard');
      const data=new Uint8Array(await new Response(value).arrayBuffer());
      assert.deepEqual([...data],[1,2,3]);return {key,size:data.length};
    };
    assert.deepEqual(await r.putFixedLength('x',streamOf([1,2,3]),3),{key:'x',size:3});
    await assert.rejects(r.putFixedLength('y',streamOf([1]),1),/r2-budget-denied/);
    assert.equal(f.reserved.length,1);
  }finally{delete globalThis.FixedLengthStream;}
});
test('short and oversized streams fail, and ambiguity burns capacity',async()=>{
  globalThis.FixedLengthStream=TestFixedLengthStream;
  try{
    for(const arr of [[1],[1,2,3,4]]){
      const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','stream-bad',{bytes:3,classA:1,classB:0});
      f.env.ARCHIVE.put=async(key,value)=>({key,size:(await new Response(value).arrayBuffer()).byteLength});
      await assert.rejects(r.putFixedLength('x',streamOf(arr),3),/length/);
      await assert.rejects(r.put('y','a'),/r2-budget-denied/);
    }
  }finally{delete globalThis.FixedLengthStream;}
});
test('conditional rejection terminates a non-consumed stream',async()=>{
  globalThis.FixedLengthStream=TestFixedLengthStream;
  try{
    const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','stream-null',{bytes:3,classA:1,classB:0});
    f.env.ARCHIVE.put=async()=>null;
    assert.equal(await r.putFixedLength('x',streamOf([1,2,3]),3),null);
    await assert.rejects(r.put('y','a'),/r2-budget-denied/);
  }finally{delete globalThis.FixedLengthStream;}
});
test('provider error terminates an unread stream; no retry',async()=>{
  globalThis.FixedLengthStream=TestFixedLengthStream;
  try{
    const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','stream-error',{bytes:3,classA:1,classB:0});
    f.env.ARCHIVE.put=async()=>{throw new Error('provider failure')};
    await assert.rejects(r.putFixedLength('x',streamOf([1,2,3]),3),/provider failure/);
    await assert.rejects(r.put('y','a'),/r2-budget-denied/);
  }finally{delete globalThis.FixedLengthStream;}
});
test('no runtime support, resizable buffers and stream beyond budget are denied',async()=>{
  const f=fixture(),r=await openR2Batch(f.env,'ARCHIVE','stream-deny',{bytes:3,classA:1,classB:0});
  await assert.rejects(r.putFixedLength('x',streamOf([1]),1),/r2-budget-denied/);
  await assert.rejects(r.put('x',new ArrayBuffer(1,{maxByteLength:10})),/r2-budget-denied/);
  await assert.rejects(r.put('x',new Uint8Array(new ArrayBuffer(1,{maxByteLength:10}))),/r2-budget-denied/);
  globalThis.FixedLengthStream=TestFixedLengthStream;
  try{await assert.rejects(r.putFixedLength('x',streamOf([1,2,3,4]),4),/r2-budget-denied/);}
  finally{delete globalThis.FixedLengthStream;}
  assert.equal(f.calls.length,0);
});
