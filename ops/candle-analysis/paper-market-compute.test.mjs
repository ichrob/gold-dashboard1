import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {dispatchPaperMarket,computePaperMarket} from './paper-market-compute.mjs';
import {proofDigest} from './paper-input.mjs';
import {classicMarketInputHeaders,verifyClassicMarketCompute} from '../classic-external/cloudflare-ledger.mjs';

const version='33333333-3333-4333-8333-333333333333';
const wrong='44444444-4444-4444-8444-444444444444';
const now=Date.parse('2026-12-09T09:34:50Z');
const origin='https://analysis.internal',internal='https://analysis-compute.internal';
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const sha=s=>createHash('sha256').update(s).digest('hex');
const req=(body='{}',v=version,host=origin)=>new Request(host+'/classic-input',{
  method:'POST',headers:classicMarketInputHeaders(v),body});
test('Classic requires exact private compute version and named DO; no HTTP fallback',async()=>{
  let touched=0;
  const env={CF_VERSION_METADATA:{id:version},DB:{withSession(){touched++;throw Error('unexpected direct DB');}}};
  const evaluator=()=>assert.fail('unexpected direct evaluate');
  assert.equal((await dispatchPaperMarket(req(),env,evaluator)).status,503);
  assert.equal((await dispatchPaperMarket(req('{}',wrong),env,evaluator)).status,409);
  assert.equal((await dispatchPaperMarket(req('{}',version,'https://public.example'),env,evaluator)).status,404);
  env.PAPER_MARKET_COMPUTE={idFromName(){throw Error('fixture namespace unavailable');}};
  assert.equal((await dispatchPaperMarket(req(),env,evaluator)).status,503);
  assert.equal((await computePaperMarket(req('{}',version,origin),env,evaluator)).status,404);
  assert.equal((await computePaperMarket(req('{}',wrong,internal),env,evaluator)).status,409);
  assert.equal(touched,0);
  assert.throws(()=>classicMarketInputHeaders(undefined));
  for(const response of [
    Response.json({}),Response.json({},{headers:{'X-Bob-Classic-Input-Version':version}}),
    Response.json({},{headers:{'X-Bob-Classic-Input-Version':wrong,'X-Bob-Classic-Market-Compute':'sqlite-do-v1'}}),
    new Response(null,{status:503,headers:{'X-Bob-Classic-Input-Version':version,'X-Bob-Classic-Market-Compute':'sqlite-do-v1'}})])
    assert.throws(()=>verifyClassicMarketCompute(response,version));
});
test('eight open-position evaluations use exactly one original D1 snapshot and one spot inside the compute object',async t=>{
  t.mock.method(Date,'now',()=>now);
  const iso=new Date(now-1000).toISOString();
  let reads=0,spot=0,objectCalls=0;
  t.mock.method(globalThis,'fetch',async url=>{
    assert.equal(new URL(url).hostname,'xaus.com');spot++;
    return Response.json({xau:{price:4000,unit:'oz',currency:'USD'},spot_usd_oz:4000,
      data_state:{source:'upstream',status:'fresh',as_of:iso},updated_at:iso});
  });
  const proof=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'synthetic-only',snapshotAt:now-5000,
    state:{phase:'collection',active:'baseline',selectionEnds:now,validationEnds:now+42*86400000}});
  // The private policy digest is synthetic in this test, just as in the existing
  // paper-input.test.mjs. Candle windows always use their real SHA-256.
  const digest=crypto.subtle.digest.bind(crypto.subtle);
  t.mock.method(crypto.subtle,'digest',async(alg,bytes)=>new TextDecoder().decode(bytes)===proof?
    Uint8Array.from(Buffer.from(proofDigest,'hex')).buffer:digest(alg,bytes));
  const results=Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}).map(([tf,n])=>{
    const step=n*60000;
    const raw=Array.from({length:240},(_,i)=>JSON.stringify({openTime:(Math.floor(now/step)-240+i)*step,
      open:4000,high:4001,low:3999,close:4000,source:'biquote · XAU/USD Broker/MT5',
      instrument:'XAU/USD',isOpen:false,providerIsOpen:false,estimated:false}));
    return {source_key:'biquote/'+tf,revision:1,digest:sha('['+raw.join(',')+']'),
      payload:JSON.stringify(raw),policy_payload:tf==='1m'?proof:null};
  });
  const evaluatorCalls=[];
  const evaluator=config=>{
    evaluatorCalls.push(config);
    return {priceFresh:true,price:4000,dataAt:now-1000,direction:'NEUTRAL',
      analysisBarAt:now-300000,learningPolicy:config.learningPolicy.version,caseId:config.trade?.id??null};
  };
  const computeEnv={CF_VERSION_METADATA:{id:version},DB:{withSession(mode){
    assert.equal(mode,'first-primary');
    return {prepare:()=>({all:async()=>{reads++;return {results};}})};
  }}};
  const env={CF_VERSION_METADATA:{id:version},
    DB:{withSession(){assert.fail('HTTP router must not read D1');}},
    PAPER_MARKET_COMPUTE:{idFromName(name){assert.equal(name,'paper-market-compute-v1');return 'test-only';},
      get(id){assert.equal(id,'test-only');return {fetch:async request=>{
        objectCalls++;assert.equal(request.url,internal+'/classic-input');
        assert.equal(request.headers.get('X-Bob-Classic-Input-Version'),version);
        return computePaperMarket(request,computeEnv,evaluator);
      }};}}};
  const response=await dispatchPaperMarket(req(JSON.stringify(Object.fromEntries(profiles.map((p,i)=>[p,{id:i}])))),env,
    ()=>assert.fail('HTTP router must not evaluate'));
  assert.equal(response.status,200);
  verifyClassicMarketCompute(response,version);
  const sample=await response.json();
  assert.equal(sample.classicInputStatus,'policy-confirmed');
  assert.deepEqual(Object.keys(sample.monitoring),profiles);
  assert.deepEqual(Object.values(sample.monitoring).map(m=>m.caseId),profiles.map((_,i)=>i));
  assert.deepEqual([reads,spot,objectCalls,evaluatorCalls.length],[1,1,1,9]);
  assert.ok(evaluatorCalls.every(c=>c.bundle===evaluatorCalls[0].bundle&&c.learningPolicy===evaluatorCalls[0].learningPolicy));
  assert.equal((await dispatchPaperMarket(req('[]'),env,evaluator)).status,400);
  assert.deepEqual([reads,spot,objectCalls],[1,1,2]);
});
test('legacy comparison still operates unchanged without the optional compute binding',async t=>{
  t.mock.method(Date,'now',()=>now);
  const iso=new Date(now).toISOString(),raw='{"close":4000}';
  t.mock.method(globalThis,'fetch',async()=>Response.json({
    xau:{price:4000,unit:'oz',currency:'USD'},spot_usd_oz:4000,
    data_state:{source:'upstream',status:'fresh',as_of:iso},updated_at:iso}));
  const results=['1m','5m','15m','30m','1h','4h'].map(tf=>({revision:1,source_key:'biquote/'+tf,
    digest:sha('['+raw+']'),payload:JSON.stringify([raw])}));
  let direct=0,forwarded=0;
  const env={DB:{withSession(){direct++;return {prepare:()=>({all:()=>({results})})};}}};
  const evaluator=()=>({priceFresh:true,price:4000,dataAt:now,direction:'NEUTRAL',analysisBarAt:now-300000});
  const legacy=()=>new Request(origin+'/paper-input');
  const first=await dispatchPaperMarket(legacy(),env,evaluator);
  assert.equal(first.status,200);const a=await first.json();
  env.PAPER_MARKET_COMPUTE={idFromName:()=>1,get:()=>({fetch:req=>{forwarded++;return computePaperMarket(req,env,evaluator);}})};
  const second=await dispatchPaperMarket(legacy(),env,()=>assert.fail('must not evaluate in HTTP router'));
  assert.equal(second.status,200);assert.deepEqual(await second.json(),a);
  assert.deepEqual([direct,forwarded],[2,1]);
});
