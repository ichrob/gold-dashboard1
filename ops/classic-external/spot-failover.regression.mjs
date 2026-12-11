import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {paperInput,proofDigest} from './paper-input-live.mjs';

test('aligned model prefers independent Gold-API immediately after failed primary, within same minute',async t=>{
  const minute=Date.parse('2026-12-11T10:15:00Z');let now=minute+42000;
  const fxAt=minute+41000;
  t.mock.method(Date,'now',()=>now);
  // Simulated provider durations and original timestamps (no actual network).
  t.mock.method(AbortSignal,'timeout',ms=>({testBudget:ms}));
  const policy=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'fixture',snapshotAt:now-1000,
    state:{phase:'collection',active:'baseline',selectionEnds:now,validationEnds:now+42*86400000}});
  const real=crypto.subtle.digest.bind(crypto.subtle);
  t.mock.method(crypto.subtle,'digest',async(a,b)=>new TextDecoder().decode(b)===policy?Uint8Array.from(Buffer.from(proofDigest,'hex')).buffer:real(a,b));
  const results=Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}).map(([tf,n])=>{
    const step=n*60000,raw=Array.from({length:200},(_,i)=>JSON.stringify({openTime:(Math.floor(now/step)-200+i)*step,
      open:3500,high:3502,low:3498,close:3501,isOpen:false,providerIsOpen:false,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5'}));
    return {source_key:'biquote/'+tf,revision:1,payload:JSON.stringify(raw),digest:createHash('sha256').update('['+raw.join(',')+']').digest('hex'),policy_payload:tf==='1m'?policy:null};
  });
  const fetches=[];t.mock.method(globalThis,'fetch',async(url,options)=>{
    const gold=String(url).includes('gold-api.com'),delay=gold?5000:3500;
    fetches.push({gold,at:now,budget:options.signal.testBudget});
    if(options.signal.testBudget<delay){now+=options.signal.testBudget;throw Object.assign(new Error('synthetic timeout'),{name:'TimeoutError'});}
    now+=delay;
    if(!gold)return new Response(null,{status:503});
    return Response.json({symbol:'XAU',name:'Gold',currency:'USD',price:3500,updatedAt:new Date(minute+42000).toISOString()});
  });
  const evaluate=({bundle,learningPolicy})=>({priceFresh:true,price:bundle.spots.xaus,dataAt:Date.parse(bundle.spots.spot_price_as_of),direction:'NEUTRAL',analysisBarAt:minute-900000,learningPolicy:learningPolicy.version});
  const db={prepare:()=>({all:()=>({results})})};
  const v=await paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt});
  assert.equal(v.classicMarket.dataAt,minute+42000);
  assert.equal(v.modelFxAt,fxAt);
  assert.equal(fetches.length,2);
  assert.deepEqual(fetches.map(x=>x.gold),[false,true]);
  assert.ok(now<minute+52000);
});

test('independent fallback cannot bypass identity, original FX pairing, or nonmodel routing',async t=>{
  const minute=Date.parse('2026-12-11T11:15:00Z'),now=minute+20000,fxAt=now-2000;
  t.mock.method(Date,'now',()=>now);
  const policy=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'fixture',snapshotAt:now-1000,state:{phase:'collection',active:'baseline',selectionEnds:now,validationEnds:now+42*86400000}});
  const real=crypto.subtle.digest.bind(crypto.subtle);
  t.mock.method(crypto.subtle,'digest',async(a,b)=>new TextDecoder().decode(b)===policy?Uint8Array.from(Buffer.from(proofDigest,'hex')).buffer:real(a,b));
  const results=Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240}).map(([tf,n])=>{
    const step=n*60000,raw=Array.from({length:200},(_,i)=>JSON.stringify({openTime:(Math.floor(now/step)-200+i)*step,open:3500,high:3502,low:3498,close:3501,isOpen:false,providerIsOpen:false,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5'}));
    return {source_key:'biquote/'+tf,revision:1,payload:JSON.stringify(raw),digest:createHash('sha256').update('['+raw.join(',')+']').digest('hex'),policy_payload:tf==='1m'?policy:null};
  });
  const evaluate=({bundle,learningPolicy})=>({priceFresh:true,price:bundle.spots.xaus,dataAt:Date.parse(bundle.spots.spot_price_as_of),direction:'NEUTRAL',analysisBarAt:minute-900000,learningPolicy:learningPolicy.version});
  const db={prepare:()=>({all:()=>({results})})};
  const xaus=(clock,symbol='USD')=>Response.json({xau:{price:3500,unit:'oz',currency:symbol},spot_usd_oz:3500,updated_at:new Date(clock).toISOString(),data_state:{source:'upstream',status:'fresh',as_of:new Date(clock).toISOString()}});
  const gold=(clock,symbol='XAU')=>Response.json({symbol,name:'Gold',currency:'USD',price:3500,updatedAt:new Date(clock).toISOString()});
  let calls=[],mode='wrong-gold';
  t.mock.method(globalThis,'fetch',async url=>{
    const u=String(url),backup=u.includes('gold-api'),primary=u.includes('currency=USD');
    calls.push(backup?'gold':primary?'primary':'secondary');
    if(mode==='primary-good')return xaus(fxAt);
    if(mode==='uncorrelated') return backup?gold(now-45000):primary?new Response(null,{status:503}):xaus(now-50000);
    if(backup)return gold(fxAt,'XAG');
    if(primary)return new Response(null,{status:503});
    return xaus(fxAt);
  });
  let input=await import('./paper-input-live.mjs?negative1');
  const ok=await input.paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt});
  assert.equal(ok.classicMarket.dataAt,fxAt);
  assert.deepEqual(calls,['primary','gold','secondary']);
  calls=[];mode='uncorrelated';
  input=await import('./paper-input-live.mjs?negative2');
  await assert.rejects(input.paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt}),/not-aligned/);
  assert.deepEqual(calls,['primary','gold','secondary']);
  calls=[];mode='primary-good';
  input=await import('./paper-input-live.mjs?negative3');
  await input.paperInput(db,evaluate,{classic:true,trades:{},modelFxAt:fxAt});
  assert.deepEqual(calls,['primary']);
  calls=[];mode='wrong-gold';
  input=await import('./paper-input-live.mjs?negative4');
  await assert.rejects(input.paperInput(db,evaluate,{classic:true,trades:{}}),/backup-spot-unavailable/);
  assert.deepEqual(calls,['primary','gold']);
});
