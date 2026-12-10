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

test('private classic input bounds and validates the open-trade map',async()=>{
  const {readClassicTrades}=await import('./paper-input.mjs');
  const read=body=>readClassicTrades(new Request('https://analysis.internal/classic-input',{method:'POST',body}));
  assert.deepEqual(await read('{}'),{});
  assert.deepEqual(await read('{"trend800nov":{"id":42}}'),{trend800nov:{id:42}});
  for(const invalid of [null,'[]','null','[1]','{"__proto__":{"id":1}}','{"other":{"id":1}}',
    '{"trend800nov":[]}','{"trend800nov":{}}','{}x',' '.repeat(65535)+'{}',new Uint8Array([0xff])])
    await assert.rejects(read(invalid));
});

test('classic campaign evaluates each distinct position on one verified original snapshot',async t=>{
  const {proofDigest}=await import('./paper-input.mjs');
  const origin=Date.parse('2026-12-07T09:34:50Z');
  let now=origin,spotCalls=0,queries=0;
  t.mock.method(Date,'now',()=>now);
  const quoteAt=new Date(origin).toISOString();
  t.mock.method(globalThis,'fetch',async url=>{
    assert.equal(new URL(url).hostname,'xaus.com'); spotCalls++;
    return Response.json({xau:{price:3500,unit:'oz',currency:'USD'},spot_usd_oz:3500,
      updated_at:quoteAt,data_state:{status:'fresh',source:'upstream',as_of:quoteAt}});
  });
  // Only the synthetic policy envelope stands in for the private owner's proof.
  // All six window digests, including the invalid-window cases, use real SHA-256.
  const policy=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'fixture',snapshotAt:origin-1000,
    state:{phase:'collection',active:'baseline',selectionEnds:origin,validationEnds:origin+42*86400000}});
  const digest=crypto.subtle.digest.bind(crypto.subtle);
  t.mock.method(crypto.subtle,'digest',async(algorithm,bytes)=>
    new TextDecoder().decode(bytes)===policy?Uint8Array.from(Buffer.from(proofDigest,'hex')).buffer:digest(algorithm,bytes));
  const results=Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}).map(([tf,n])=>{
    const step=n*60000;
    const raw=Array.from({length:200},(_,i)=>JSON.stringify({openTime:(Math.floor(origin/step)-200+i)*step,
      open:3500,high:3502,low:3498,close:3501,isOpen:false,providerIsOpen:false,
      instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5'}));
    return {source_key:'biquote/'+tf,revision:1,payload:JSON.stringify(raw),
      digest:createHash('sha256').update('['+raw.join(',')+']').digest('hex'),policy_payload:tf==='1m'?policy:null};
  });
  const calls=[];
  const db={prepare:()=>({all:async()=>{queries++;return {results};}})};
  const trades={trend800nov:{id:4},normal1000nov:{id:4},ema3000nov:{id:7}};
  const evaluate=config=>{
    calls.push(config);
    return {learningPolicy:config.learningPolicy.version,priceFresh:true,price:3500,dataAt:origin,
      analysisBarAt:origin-900000,direction:'NEUTRAL',caseId:config.trade?.id??null};
  };
  const sample=await paperInput(db,evaluate,{classic:true,trades});
  assert.deepEqual([queries,spotCalls,calls.length],[1,1,3]);
  assert.ok(calls.every(c=>c.bundle===calls[0].bundle && c.learningPolicy===calls[0].learningPolicy));
  assert.deepEqual(Object.values(sample.monitoring).map(m=>m.caseId),[4,4,7]);
  assert.equal(sample.classicMarket.caseId,null);
  const one=results[0],saved={...one};
  for(const [mutate,reason] of [
    [rows=>rows.slice(2),/length/],
    [rows=>rows.map(b=>({...b,openTime:b.openTime-60000})),/stale/],
    [rows=>rows.map((b,i)=>i===3?{...b,openTime:rows[2].openTime}:b),/invalid/],
    ...[{openTime:1},{source:'unverified'},{isOpen:true},{providerIsOpen:true},
       {instrument:'XAG/USD'},{estimated:true},{high:1},{low:9000}].map(change=>
      [rows=>rows.map((b,i)=>i===3?{...b,...change}:b),/invalid/])]){
    const raw=mutate(JSON.parse(saved.payload).map(JSON.parse)).map(b=>JSON.stringify(b));
    one.payload=JSON.stringify(raw); one.digest=createHash('sha256').update('['+raw.join(',')+']').digest('hex');
    await assert.rejects(paperInput(db,evaluate,{classic:true,trades}),reason);
  }
  Object.assign(one,saved);
  one.policy_payload=policy.replace('fixture','modified');
  await assert.rejects(paperInput(db,evaluate,{classic:true,trades}),/policy-source/);
  one.policy_payload=null;
  await assert.rejects(paperInput(db,evaluate,{classic:true,trades}),/policy-source/);
  Object.assign(one,saved);
  assert.equal(spotCalls,1);
  await assert.rejects(paperInput(db,config=>{
    const m=evaluate(config);if(config.trade) now=origin+10001;return m;
  },{classic:true,trades}),/history-stale/);
  now=origin;
  await assert.rejects(paperInput(db,config=>{
    const m=evaluate(config);return config.trade?{...m,price:3555}:m;
  },{classic:true,trades}),/signal-unavailable/);
});

test('model FX-matched spot uses fresher original endpoint, no original clock relaxation',async t=>{
  const {proofDigest}=await import('./paper-input.mjs');
  const now=Date.parse('2026-12-10T13:36:30Z'),fxAt=now-5000;
  t.mock.method(Date,'now',()=>now);
  const policy=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'fixture',snapshotAt:now-1000,
    state:{phase:'collection',active:'baseline',selectionEnds:now,validationEnds:now+42*86400000}});
  const real=crypto.subtle.digest.bind(crypto.subtle);
  t.mock.method(crypto.subtle,'digest',async(a,b)=>new TextDecoder().decode(b)===policy?Uint8Array.from(Buffer.from(proofDigest,'hex')).buffer:real(a,b));
  const results=Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}).map(([tf,n])=>{
    const step=n*60000,raw=Array.from({length:200},(_,i)=>JSON.stringify({openTime:(Math.floor(now/step)-200+i)*step,
      open:3500,high:3502,low:3498,close:3501,isOpen:false,providerIsOpen:false,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5'}));
    return {source_key:'biquote/'+tf,revision:1,payload:JSON.stringify(raw),digest:createHash('sha256').update('['+raw.join(',')+']').digest('hex'),policy_payload:tf==='1m'?policy:null};
  });
  let fetches=[],mode='aligned';
  t.mock.method(globalThis,'fetch',async url=>{
    fetches.push(String(url));const at=String(url).includes('currency=USD')?now-55000:mode==='aligned'?now-7000:now-50000;
    const stamp=new Date(at).toISOString();
    if(String(url).includes('gold-api'))return Response.json({symbol:'XAU',name:'Gold',currency:'USD',price:3500,updatedAt:stamp});
    return Response.json({xau:{price:3500,unit:'oz',currency:'USD'},spot_usd_oz:3500,updated_at:stamp,data_state:{source:'upstream',status:'fresh',as_of:stamp}});
  });
  const evaluate=({bundle,learningPolicy})=>({priceFresh:true,price:bundle.spots.xaus,dataAt:Date.parse(bundle.spots.spot_price_as_of),direction:'NEUTRAL',
    analysisBarAt:now-900000,learningPolicy:learningPolicy.version});
  const db={prepare:()=>({all:()=>({results})})};
  const v=await paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt});
  assert.equal(v.classicMarket.dataAt,now-7000);assert.equal(fetches.length,2);
  fetches=[];mode='unaligned';
  await assert.rejects(paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt}),/not-aligned/);
  assert.equal(fetches.length,3);
  fetches=[];
  const original=await paperInput(db,evaluate,{classic:true,trades:{}});
  assert.equal(original.classicMarket.dataAt,now-55000);assert.equal(fetches.length,1);
});
