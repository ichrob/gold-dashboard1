import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {parsePaperSpot,paperInput} from './paper-input.mjs';
import {capturePaperInput} from '../source-state/worker.mjs';

test('one provider quote and D1 snapshot for both models, preserving original numbers',async t=>{
  const clock=Date.parse('2026-12-07T07:20:01Z');
  t.mock.method(Date,'now',()=>clock);
  const iso=new Date(clock).toISOString();
  const quote={xau:{price:4000,unit:'oz',currency:'USD'},spot_usd_oz:4000,
    data_state:{source:'upstream',status:'fresh',as_of:iso},updated_at:iso};
  assert.throws(()=>parsePaperSpot(quote,clock+60001));
  assert.throws(()=>parsePaperSpot({...quote,spot_usd_oz:1},clock));
  const raw='{"close":4000.0}';
  const digest=createHash('sha256').update('['+raw+']').digest('hex');
  const results=['1m','5m','15m','30m','1h','4h'].map(tf=>({revision:1,
    source_key:'biquote/'+tf,digest,payload:JSON.stringify([raw])}));
  let queries=0,quotes=0,signals=0;
  t.mock.method(globalThis,'fetch',async url=>{
    assert.equal(new URL(url).hostname,'xaus.com'); quotes++;
    return Response.json(quote);
  });
  const db={prepare:()=>({all:()=>{queries++;return {results};}})};
  const sample=await paperInput(db,({bundle})=>{
    signals++; assert.equal(Object.keys(bundle.history.bars_by_tf).length,6);
    return {ready:true,priceFresh:true,dataAt:clock,price:4000,direction:'NEUTRAL',analysisBarAt:clock-900000};
  });
  assert.deepEqual([queries,quotes,signals],[1,1,1]);
  assert.deepEqual(sample.barRows['1m'],[raw]);
  results[0].digest='bad';
  await assert.rejects(paperInput(db,()=>assert.fail()),/digest/);
  let stored;
  const env={PAPER_INPUT_PILOT_DAY:'2026-12-07',CANDLE_ANALYSIS:{fetch:()=>Response.json(sample)},
    CANDLE_ARCHIVE:{head:async()=>stored,put:async(k,v,o)=>{assert.equal(o.onlyIf.get('If-None-Match'),'*');stored={k,v,o};}}};
  await capturePaperInput(env,clock-1000);
  assert.match(stored.k,/0820\.json\.gz$/);
  const data=await new Response(new Blob([stored.v]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  assert.equal(createHash('sha256').update(data).digest('hex'),stored.o.customMetadata.sha256);
  env.CANDLE_ANALYSIS.fetch=()=>assert.fail('duplicate sample');
  await capturePaperInput(env,clock-1000);
  await capturePaperInput(env,clock-60000);
});
