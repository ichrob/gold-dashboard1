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
  const classicMarket={...sample.market,plan:{direction:'SHORT'},score:16,
    session:{entryAllowed:true},trendContext:{direction:'SHORT'},paperCampaignEntries:{},
    paperNoEmaEntry:{},relaxedPaper:{}};
  const classic=await paperInput(db,()=>classicMarket);
  assert.equal(classic.scope,'external-paper-comparison-v1');
  assert.deepEqual(classic.classicMarket,classicMarket);
  assert.deepEqual(Object.keys(classic.barRows).sort(),['15m','1h','1m','30m','4h','5m']);
  assert.equal(sample.market.score,undefined);
  const policy={campaign:'entry-filter-v2-guarded',base:'intraday-trend-follow-v7',
    variant:'baseline',version:'entry-filter-v2-guarded:baseline',issuedAt:clock-30000,expiresAt:clock+90000};
  const row=results.find(r=>r.source_key==='biquote/1m');
  for(const [value,accepted] of [[policy,true],[{...policy,issuedAt:clock-120000,expiresAt:clock},false],
      [{...policy,issuedAt:clock+1},false],[{...policy,variant:'other'},false]]){
    row.policy_payload=JSON.stringify(value);
    const checked=await paperInput(db,({learningPolicy})=>{
      assert.equal(Boolean(learningPolicy),accepted);
      return {...classicMarket,learningPolicy:learningPolicy?.version??'unavailable'};
    });
    assert.deepEqual(checked.classicPolicy,accepted?policy:null);
    assert.equal(checked.classicInputStatus,accepted?'policy-confirmed':'policy-unavailable');
  }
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

test('one CPU proof per family, with exact bytes, separate from account checkpoints',async t=>{
  const clock=Date.parse('2026-12-07T07:22:00Z');
  t.mock.method(Date,'now',()=>clock);
  const {gzipSync}=await import('node:zlib');
  const hash=v=>createHash('sha256').update(v).digest('hex');
  const data=gzipSync('{"snapshot":"test"}'), fixture=hash(data), expected=hash('{}');
  const stored=new Map();
  let calls=0;
  const env={PAPER_INPUT_PILOT_DAY:'2026-12-07',
    PAPER_CPU_FIXTURES:JSON.stringify({'independent-intraday':{fixture,expected}}),
    CANDLE_ARCHIVE:{
      get:async k=>{assert.ok(k.endsWith(fixture+'.json.gz'));return new Blob([data]);},
      put:async(k,v,o)=>{assert.ok(k.startsWith('simulation-shadow/cpu-pilot/'));
        assert.equal(o.onlyIf.get('If-None-Match'),'*');
        if(stored.has(k))return null; stored.set(k,v);return {};}},
    PAPER_CPU_MODEL:{fetch:async(url,req)=>{calls++;assert.equal(url,'https://model.internal/transition');
      assert.equal(req.body,'{"snapshot":"test"}');
      return Response.json({stateJson:'{}',nextStateDigest:expected,realOrders:false});}}};
  await capturePaperInput(env,clock); await capturePaperInput(env,clock);
  assert.equal(calls,1);
  assert.equal(JSON.parse([...stored.values()][1]).status,'matched');
});

test('a dated troy-ounce quote stays bound to its price and original clock',()=>{
  const stamp='2026-12-02T07:45:15Z', now=Date.parse(stamp)+21973;
  const raw={xau:{price:4000,currency:'USD',unit:'troy_oz'},spot_usd_oz:4000,
    data_state:{status:'fresh',source:'upstream',as_of:stamp},price_as_of:stamp,updated_at:stamp};
  assert.equal(parsePaperSpot(raw,now).spot_price_as_of,stamp);
  for(const changed of [{stale:true},{price_as_of:'2026-12-02T07:43:14Z'},
    {xau:{...raw.xau,unit:'gram'}},{data_state:{...raw.data_state,source:'cache'}}])
    assert.throws(()=>parsePaperSpot({...raw,...changed},now));
  assert.throws(()=>parsePaperSpot(raw,Date.parse(stamp)+60001));
});

test('expired primary snapshot uses one direct fallback, re-evaluates price, and rejects stale or wrong assets',async t=>{
  const base=Date.parse('2026-12-02T07:45:36Z');
  let clock=base;
  t.mock.method(Date,'now',()=>clock);
  const iso=v=>new Date(v).toISOString();
  const primary={xau:{price:4000,currency:'USD',unit:'troy_oz'},spot_usd_oz:4000,
    data_state:{status:'fresh',source:'upstream',as_of:iso(base-59999)},updated_at:iso(base)};
  const backup={symbol:'XAU',name:'Gold',currency:'USD',price:4001,updatedAt:iso(base-21000)};
  let reply=backup, reads=0, urls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    urls.push(new URL(url).hostname);
    return Response.json(urls.at(-1)==='xaus.com'?primary:reply);
  });
  const raw='{"close":4000}',digest=createHash('sha256').update('['+raw+']').digest('hex');
  const results=['1m','5m','15m','30m','1h','4h'].map(tf=>({revision:1,
    source_key:'biquote/'+tf,digest,payload:JSON.stringify([raw])}));
  const db={prepare:()=>({all:()=>{reads++;return {results};}})};
  const seen=[];
  const evaluate=({bundle:{spots}})=>{
    seen.push(spots.xaus);clock+=5;
    return {ready:true,direction:'NEUTRAL',priceFresh:true,price:spots.xaus,
      dataAt:Date.parse(spots.spot_price_as_of),analysisBarAt:base-900000};
  };
  const sample=await paperInput(db,evaluate);
  assert.deepEqual(seen,[4000,4001]); assert.equal(sample.market.price,4001);
  assert.equal(sample.source,'https://api.gold-api.com/price/XAU');
  assert.equal(sample.market.dataAt,Date.parse(backup.updatedAt));
  assert.deepEqual(urls,['xaus.com','api.gold-api.com']);assert.equal(reads,1);
  primary.data_state.as_of='2026-12-02T07:43:14Z';
  for(const changed of [{updatedAt:iso(base-100000)},{updatedAt:iso(base+100000)},
    {symbol:'XAG'},{currency:'CHF'},{updatedAt:undefined}]){
    reply={...backup,...changed};
    await assert.rejects(paperInput(db,evaluate),/backup-spot-unavailable/);
  }
  assert.deepEqual(seen,[4000,4001]);
});
