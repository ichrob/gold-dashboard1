// Explicit separate single-writer paper campaign. All permanent state lives
// in the existing ClassicLedger namespace with its own named object. Never
// admit computed amounts to the original quote book.
import {classicTradingMinute,originalClassicEnds} from './classic-clock.mjs';
import {classicProfiles,classicMarketInputHeaders,verifyClassicMarketCompute} from './cloudflare-ledger.mjs';
export const modelCampaign='classic-model-price-20261210';
const version='intrinsic-paper-v1';
const header={'Cache-Control':'private, no-store'};
const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'});
const digest=async v=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(v))),x=>x.toString(16).padStart(2,'0')).join('');
const validSha=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
const validClock=(t,n,age=60000)=>Number.isSafeInteger(t)&&t<=n&&n-t<=age;
const good=x=>typeof x==='number'&&Number.isFinite(x)&&x>0;
const reply=(scheduledTime,status,rest={},http=200)=>Response.json({campaign:modelCampaign,modelOnly:true,realOrders:false,scheduledTime,status,...rest},{status:http,headers:header});
async function bounded(r,limit){
  if(!r.ok)throw Error('source unavailable');
  const b=await r.arrayBuffer();
  if(b.byteLength<2||b.byteLength>limit)throw Error('source size');
  return JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(b));
}
function init(storage) {
  return storage.transactionSync(()=>{
    const sql=storage.sql;
    const rows=sql.exec("SELECT name FROM sqlite_schema WHERE type='table'").toArray().map(x=>x.name);
    if(rows.some(x=>!x.startsWith('_cf_')&&!x.startsWith('sqlite_')&&!['mp_state','mp_receipts','mp_terms','mp_events','mp_fx'].includes(x)))
      throw Error('model price requires independent ledger');
    sql.exec('CREATE TABLE IF NOT EXISTS mp_state(id INTEGER PRIMARY KEY CHECK(id=1),minute INTEGER NOT NULL,sha TEXT NOT NULL,payload TEXT NOT NULL)');
    sql.exec('CREATE TABLE IF NOT EXISTS mp_receipts(minute INTEGER PRIMARY KEY,sha TEXT NOT NULL,prior_sha TEXT,receipt TEXT NOT NULL)');
    sql.exec('CREATE TABLE IF NOT EXISTS mp_terms(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)');
    sql.exec('CREATE TABLE IF NOT EXISTS mp_fx(id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)');
    sql.exec('CREATE TABLE IF NOT EXISTS mp_events(minute INTEGER PRIMARY KEY,payload TEXT NOT NULL)');
    return true;
  });
}
const first=(s,q,...p)=>s.sql.exec(q,...p).toArray()[0]??null;
async function termsSource(env,refresh){
  const url='https://research.internal/v1/classic-model-terms'+(refresh?'?refresh=1':'');
  const v=await bounded(await env.CLASSIC_RESEARCH_INPUT.fetch(url,{method:'GET',redirect:'manual',
    headers:{Authorization:'Bearer '+env.CLASSIC_RESEARCH_TOKEN}}),65536);
  if(v.scope!=='model-price-terms-v1'||v.modelOnly!==true||v.executable!==false||v.realOrders!==false||
     v.day!==day.format(Date.now())||!validSha(v.listDigest))throw Error('terms provenance');
  return v;
}
async function currentTerms(storage,env,now) {
  const head=await termsSource(env,false);
  if(head.status!=='list-ready')throw Error('no current list');
  const row=first(storage,'SELECT payload FROM mp_terms WHERE id=1');
  let old=row?JSON.parse(row.payload):{};
  if(old.day!==head.day)old={day:head.day,attempts:0};
  if(old.listDigest===head.listDigest&&old.terms&&Object.keys(old.terms).length)return old.terms;
  if((old.attempts||0)>=3||(old.at&&now-old.at<10*60000))throw Error('bounded terms refresh');
  // Persist budget BEFORE provider access. A failed/replayed request does not
  // consume unlimited quota. Concurrent results must match the same list.
  const claim={day:head.day,listDigest:head.listDigest,attempts:(old.attempts||0)+1,at:now};
  storage.transactionSync(()=>storage.sql.exec('INSERT INTO mp_terms VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',JSON.stringify(claim)));
  const v=await termsSource(env,true);
  if(v.status!=='terms-ready'||v.listDigest!==head.listDigest||!v.terms||Object.keys(v.terms).length<1||Object.keys(v.terms).length>12)
    throw Error('terms unavailable');
  storage.transactionSync(()=>{
    const state=JSON.parse(first(storage,'SELECT payload FROM mp_terms WHERE id=1').payload);
    if(state.at!==claim.at||state.listDigest!==claim.listDigest)throw Error('terms changed');
    storage.sql.exec('UPDATE mp_terms SET payload=? WHERE id=1',JSON.stringify({...claim,terms:v.terms}));
  });
  return v.terms;
}
export async function originalFx(now=Date.now,provider=(url,options)=>fetch(url,options)) {
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
  let q;
  try{
    const r=await provider('https://biquote.io/api/EURUSD',{redirect:'manual',signal:controller.signal,
      headers:{Accept:'application/json','Cache-Control':'no-cache'}});
    if(!r.ok)throw Error('fx-http-'+r.status);
    q=await bounded(r,65536);
  }finally{clearTimeout(timer);}
  const at=typeof q.lastQuoteAt==='string'&&/Z$|[+-]\d\d:\d\d$/.test(q.lastQuoteAt)?Date.parse(q.lastQuoteAt):NaN;
  if(q.symbol!=='EURUSD'||q.marketState!=='open'||q.stale!==false||q.delayed===true||
    !good(q.bid)||!good(q.ask)||q.ask<q.bid||!validClock(at,now()))throw Error('unconfirmed FX');
  return {source:'BiQuote EUR/USD',at,rate:2/(q.bid+q.ask)};
}
async function sampleMarket(env, trades, scheduledTime, fxAts){
  const r=await env.CLASSIC_INPUT.fetch('https://analysis.internal/classic-input',{
    method:'POST',redirect:'manual',headers:{...classicMarketInputHeaders(env.CLASSIC_INPUT_VERSION),'X-Bob-Model-Fx-At':fxAts.join(',')},body:JSON.stringify(trades)});
  if(!r.ok){
    const code=r.headers.get('X-Bob-Model-Input-Code');
    if(['model-spot-fx-not-aligned','model-fx-clock-invalid','classic-history-stale','classic-history-length','series-digest','classic-policy-unavailable','spot-unavailable','backup-spot-unavailable','signal-unavailable'].includes(code))
      throw Error('market-code-'+code);
    throw Error('market-http-'+r.status);
  }
  verifyClassicMarketCompute(r,env.CLASSIC_INPUT_VERSION);
  const v=await bounded(r,1048576);
  if(v.scope!=='external-paper-comparison-v1'||v.classicInputStatus!=='policy-confirmed'||
    !Number.isSafeInteger(v.now)||v.now<scheduledTime||v.now>=scheduledTime+60000||
    !v.classicMarket||!v.monitoring||!v.spots)throw Error('market packet');
  // Full window verification remains in the existing pinned market DO.
  const frames=['1m','5m','15m','30m','1h','4h'];
  if(!frames.every(t=>v.revisions?.[t]?.revision>=1&&validSha(v.revisions[t].digest)&&Array.isArray(v.barRows?.[t])&&v.barRows[t].length>=200))throw Error('market windows');
  const {barRows,...reduced}=v;
  return reduced;
}
export async function modelPriceTick(storage,env,scheduledTime,callModel,{clock=Date.now,fx=originalFx,market=sampleMarket}={}){
  if(env.CLASSIC_MODEL_MODE!=='1'||!Number.isSafeInteger(scheduledTime)||!classicTradingMinute(scheduledTime)||
    !validClock(scheduledTime,clock(),59999))return reply(scheduledTime,'waiting-input',{},503);
  init(storage);
  const already=first(storage,'SELECT receipt FROM mp_receipts WHERE minute=?',scheduledTime);
  if(already)return reply(scheduledTime,'model-duplicate',JSON.parse(already.receipt));
  const previous=first(storage,'SELECT minute,sha,payload FROM mp_state WHERE id=1');
  if(previous&&previous.minute>=scheduledTime)return reply(scheduledTime,'waiting-commit',{},503);
  const state=previous?JSON.parse(previous.payload):null;
  if(previous&&await digest(previous.payload)!==previous.sha)throw Error('model stored state hash');
  let terms;
  try{terms=await currentTerms(storage,env,clock());}
  catch{return reply(scheduledTime,'waiting-terms',{},503);}
  let sample,fxValue,phase='fx';
  try{
    const trades={};
    if(state)for(const [p,a] of Object.entries(state.accounts))if(a.position&&!a.position.unresolved)trades[p]=a.position.engine.trade;
    // The original sources have independent publication cadences. Try at most
    // two complete source pairs in the SAME provider minute. Never retime a
    // quote, use stale inputs or materialize a second scheduled identity.
    const oldFx=first(storage,'SELECT payload FROM mp_fx WHERE id=1');
    let retained=oldFx?JSON.parse(oldFx.payload):[];
    if(!Array.isArray(retained)||retained.length>4)throw Error('fx-cache-shape');
    let aligned=false;
    for(let attempt=0;attempt<2;attempt++){
      if(attempt){
        if(clock()-scheduledTime>38000)break;
        await new Promise(resolve=>setTimeout(resolve,6000));
      }
      phase='fx';const observed=await fx(clock);
      retained=[observed,...retained].filter((v,i,a)=>v.source==='BiQuote EUR/USD'&&good(v.rate)&&
        validClock(v.at,clock())&&a.findIndex(x=>x.at===v.at)===i).slice(0,4);
      // Preserve the actual prior quote clocks; never re-date or use expired
      // values. A recent prior FX quote can align with a delayed gold source.
      storage.transactionSync(()=>storage.sql.exec('INSERT INTO mp_fx VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',JSON.stringify(retained)));
      const candidates=retained.filter(v=>validClock(v.at,clock()));
      if(!candidates.length)throw Error('unconfirmed FX');
      phase='market';
      try{sample=await market(env,trades,scheduledTime,candidates.map(v=>v.at));}
      catch(e){if(attempt===0&&['market-http-503','market-code-model-spot-fx-not-aligned','market-code-model-fx-clock-invalid','market-code-backup-spot-unavailable','market-code-spot-unavailable'].includes(e?.message)&&clock()-scheduledTime<=38000)continue;throw e;}
      fxValue=candidates.find(v=>v.at===sample.modelFxAt);
      // The pinned live market route must return the exact selected source
      // clock. Unit tests emulate it explicitly, never infer a missing clock.
      if(!fxValue)throw Error('unconfirmed FX match');
      aligned=validClock(sample.classicMarket.dataAt,clock())&&validClock(fxValue.at,clock())&&
        Math.abs(sample.classicMarket.dataAt-fxValue.at)<=15000&&fxValue.at<=sample.now;
      if(aligned)break;
    }
    if(!aligned)return reply(scheduledTime,'waiting-input',{reason:'source-clock-alignment',
      goldAt:sample?.classicMarket?.dataAt,fxAt:fxValue?.at},503);
  }catch(e){
    const allowed=/^(fx|market)-http-[1-5][0-9]{2}$/.test(e?.message)||/^market-code-[a-z-]+$/.test(e?.message)?e.message:
      ['unconfirmed FX','unconfirmed FX match','market packet','market windows','classic market compute unavailable','source size'].includes(e?.message)?e.message:phase+'-'+(['AbortError','TimeoutError','TypeError','SyntaxError','RangeError','Error'].includes(e?.name)?e.name:'failure');
    return reply(scheduledTime,'waiting-input',{reason:allowed},503);
  }
  const ends=state?Object.fromEntries(Object.entries(state.accounts).map(([p,a])=>[p,a.endAt])):originalClassicEnds(sample.now);
  let plan;
  try{plan=await callModel({state,ends,scheduledTime,sample,terms,fx:fxValue});}
  catch{return reply(scheduledTime,'waiting-compute',{},503);}
  if(plan.campaign!==modelCampaign||plan.version!==version||plan.modelOnly!==true||plan.realOrders!==false||
    plan.checked!==8||plan.goldAt!==sample.classicMarket.dataAt||plan.fxAt!==fxValue.at||!Number.isInteger(plan.priceCount)||plan.priceCount<1||
    plan.state?.lastMinute!==scheduledTime||plan.state?.campaign!==modelCampaign||
    !classicProfiles.every(p=>plan.state.accounts?.[p]?.checkedAt===sample.now&&Object.hasOwn(plan.events,p)))return reply(scheduledTime,'waiting-compute',{},503);
  const payload=JSON.stringify(plan.state),sha=await digest(payload);
  if(new TextEncoder().encode(payload).length>524288)return reply(scheduledTime,'waiting-commit',{},503);
  const eventJson=JSON.stringify(plan.events),eventSha=await digest(eventJson);
  const inputSha=await digest(JSON.stringify({sample,terms,fx:fxValue}));
  const summary={checked:8,priceCount:plan.priceCount,goldAt:plan.goldAt,fxAt:plan.fxAt,receiptSha:sha,priorSha:previous?.sha??null,eventSha,inputSha};
  // Nothing can be booked in two minutes or after input expiry. The current
  // state and its receipt are committed atomically, then read back in SQLite.
  try{
    storage.transactionSync(()=>{
      const cur=first(storage,'SELECT minute,sha FROM mp_state WHERE id=1');
      if((cur?.minute??null)!==(previous?.minute??null)||(cur?.sha??null)!==(previous?.sha??null)||
        !validClock(scheduledTime,clock(),59999)||!validClock(plan.goldAt,clock())||!validClock(plan.fxAt,clock()))
        throw Error('concurrent or stale commit');
      const sql=storage.sql;
      if(Object.values(plan.events).some(e=>e.length))sql.exec('INSERT INTO mp_events VALUES(?,?)',scheduledTime,eventJson);
      sql.exec('INSERT INTO mp_receipts VALUES(?,?,?,?)',scheduledTime,sha,summary.priorSha,JSON.stringify(summary));
      sql.exec('INSERT INTO mp_state VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET minute=excluded.minute,sha=excluded.sha,payload=excluded.payload',
        scheduledTime,sha,payload);
      const saved=first(storage,'SELECT minute,sha,payload FROM mp_state WHERE id=1');
      if(saved.minute!==scheduledTime||saved.sha!==sha||saved.payload!==payload)throw Error('readback');
    });
  }catch{return reply(scheduledTime,'waiting-commit',{},503);}
  return reply(scheduledTime,'model-checked',summary);
}
