import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import worker from './worker.mjs';

function candleFixture(t) {
  const db=new DatabaseSync(':memory:');
  t.after(()=>db.close());
  let batches=0;
  const schema=readFileSync(new URL('../../cloudflare_candle_delta.py',import.meta.url),'utf8').split('SCHEMA = (')[1].split('\n)')[0];
  for(const [,sql] of schema.matchAll(/"""([\s\S]*?)"""/g)) db.exec(sql);
  const session={prepare:sql=>({bind:(...args)=>({all:()=>({results:db.prepare(sql).all(...args)}),first:()=>db.prepare(sql).get(...args)})}),
    batch:stmts=>{batches++;db.exec('BEGIN');try{const out=stmts.map(s=>s.all());db.exec('COMMIT');return out;}catch(e){db.exec('ROLLBACK');throw e;}}};
  const env={DB:{withSession:()=>session},WRITE_TOKEN:'test',CANDLE_CHECKPOINT_WRITES:'1'};
  const call=(method,obj,token='test')=>{
    const body=obj && JSON.stringify(obj);
    return worker.fetch(new Request('https://example.invalid/v1/candles/biquote/1m',{method,body,
      headers:{Authorization:'Bearer '+token,'Content-Length':String(Buffer.byteLength(body??''))}}),env,{});
  };
  return {db,env,call,batches:()=>batches};
}

const bar=(openTime,close)=>JSON.stringify({close,high:2002,instrument:'XAU/USD',isOpen:false,low:1999,open:2000,openTime,providerIsOpen:false,source:'biquote · XAU/USD Broker/MT5'});

test('authorized candle transfer, correction, readback, stale write and immutable history',async(t)=>{
  const {db,env,call}=candleFixture(t);
  const a=bar(60000,2000), b=bar(120000,2000), c=bar(180000,2000), corrected=bar(120000,2001);
  const initial={revision:0,previous:[],rows:[a,b]};
  assert.equal((await call('PUT',initial,'wrong')).status,403);
  assert.equal((await call('HEAD')).status,404);
  assert.equal((await call('PUT',initial)).status,200);
  assert.equal((await call('PUT',initial)).status,200);
  const firstSeen=db.prepare('SELECT d1_first_seen_ms AS at FROM bob_candle_d1_revision_v1 WHERE payload=?');
  const observed=firstSeen.get(b).at;
  assert.ok(Number.isSafeInteger(observed) && observed>120000);
  assert.equal((await call('PUT',{revision:1,previous:[a,b],rows:[corrected,c]})).status,200);
  assert.equal((await call('PUT',{revision:1,previous:[a,b],rows:[b,c]})).status,409);
  assert.equal(firstSeen.get(b).at,observed);
  assert.ok(firstSeen.get(corrected).at>=observed);
  assert.deepEqual((await (await call('GET')).json()).rows,[corrected,c]);
  assert.equal(db.prepare('select count(*) n from bob_candle_d1_revision_v1').get().n,4);
  assert.equal((await call('HEAD')).headers.get('X-Bob-Revision'),'2');
  const full=await (await call('GET')).json();
  const check={revision:2,digest:full.head.digest,clocks:[60000,120000,180000]};
  assert.equal((await call('POST',check,'wrong')).status,403);
  assert.deepEqual((await (await call('POST',check)).json()),{
    head:full.head,rows:[{open_time:120000,payload:corrected},{open_time:180000,payload:c}]});
  assert.equal((await call('POST',{...check,revision:1})).status,409);
  assert.equal((await call('POST',{...check,digest:'0'.repeat(64)})).status,409);
  assert.equal((await call('POST',{...check,clocks:[120000,120000]})).status,400);
  assert.equal((await call('POST',{...check,clocks:Array.from({length:65},(_,i)=>60000*(i+1))})).status,400);
  assert.equal(db.prepare('select count(*) n from bob_candle_d1_revision_v1').get().n,4);
  env.CANDLE_CHECKPOINT_WRITES='0';
  assert.equal((await call('POST',check)).status,200);
  assert.equal((await call('PUT',initial)).status,503);
});

test('authenticated checkpoint gates only a large initial write, with no rejected batch',async(t)=>{
  const {db,env,call,batches}=candleFixture(t);
  const rows=Array.from({length:65},(_,i)=>bar((i+1)*60000,2000));
  const initial={revision:0,previous:[],rows};
  assert.equal((await call('PUT',initial,'wrong')).status,403);
  assert.equal((await call('PUT',initial)).status,503);
  assert.equal(batches(),0);
  for(const table of ['head','current','revision'])
    assert.equal(db.prepare('SELECT count(*) n FROM bob_candle_d1_'+table+'_v1').get().n,0);

  const prefix=rows.slice(0,64);
  assert.equal((await call('PUT',{...initial,rows:prefix})).status,200);
  const corrected=rows.map((_,i)=>bar((i+1)*60000,2001));
  const concurrent=rows.map((_,i)=>bar((i+1)*60000,2002));
  const candidates=[corrected,concurrent].map(window=>({revision:1,previous:prefix,rows:window}));
  const results=await Promise.all(candidates.map(candidate=>call('PUT',candidate)));
  assert.deepEqual(results.map(r=>r.status).sort(),[200,409]);
  const winner=candidates[results.findIndex(r=>r.ok)];
  const beforeRetry=batches();
  assert.equal((await call('PUT',{...initial,rows:winner.rows})).status,200);
  assert.equal((await call('PUT',initial)).status,409);
  assert.equal(batches(),beforeRetry);
  assert.equal(db.prepare('SELECT count(*) n FROM bob_candle_d1_revision_v1').get().n,129);
  assert.equal((await call('HEAD')).headers.get('X-Bob-Revision'),'2');

  const restored=candleFixture(t);
  restored.env.CANDLE_INITIAL_BACKFILL_WRITES='1';
  assert.equal((await restored.call('PUT',initial)).status,200);
  assert.deepEqual((await (await restored.call('GET')).json()).rows,rows);
  delete restored.env.CANDLE_INITIAL_BACKFILL_WRITES;
  const beforeRestoreRetry=restored.batches();
  assert.equal((await restored.call('PUT',initial)).status,200);
  assert.equal(restored.batches(),beforeRestoreRetry);
});
