import test from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {LEGACY,NEXT,CUTOVER,expectedCampaign,packetCampaign,dispatchPacket,genesisFlat} from './candidate/bob-classic-paper/epoch-policy.mjs';
import {dispatchClassicTick} from './candidate/bob-source-state/classic-dispatch.mjs';
import {modelPriceTick} from './candidate/bob-classic-paper/model-price-ledger.mjs';
const root=fileURLToPath(new URL('./full-model/',import.meta.url));
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov','trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const cap=[800,1000,3000,5000,1000,1000,1000,1000];
const sha='a'.repeat(64);
const flag={CLASSIC_NEW_EPOCH:'1'};
function result(c,minute){return {campaign:c,modelOnly:true,realOrders:false,scheduledTime:minute,status:'model-checked',checked:8,priceCount:1,receiptSha:sha,priorSha:null}}
test('old/new flag boundary and explicit packet handshake',()=>{
 assert.equal(expectedCampaign({},CUTOVER),LEGACY);assert.equal(expectedCampaign(flag,CUTOVER-60000),LEGACY);
 assert.equal(expectedCampaign(flag,CUTOVER),NEXT);
 assert.equal(packetCampaign(flag,dispatchPacket(flag,CUTOVER)),NEXT);
 assert.equal(packetCampaign({},dispatchPacket({},CUTOVER)),LEGACY);
 assert.throws(()=>packetCampaign(flag,dispatchPacket({},CUTOVER)));
 assert.throws(()=>packetCampaign({},dispatchPacket(flag,CUTOVER)));
 assert.throws(()=>packetCampaign(flag,{scheduledTime:CUTOVER,campaign:'wrong'}));
 assert.throws(()=>expectedCampaign({CLASSIC_NEW_EPOCH:'maybe'},CUTOVER));
});
test('real dispatcher handshakes and blocks mismatched single-writer flag',async()=>{
 const old=Date.now;Date.now=()=>CUTOVER+25000;
 try{
  for(const [a,b,ok] of [[{}, {},true],[flag,flag,true],[flag,{},false],[{},flag,false]]){
   let hits=0;
   const env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_MODEL_MODE:'1',CLASSIC_DISPATCH_TOKEN:'a'.repeat(40),...a,CLASSIC_WRITER:{fetch:async(url,opts)=>{
     hits++;let c;try{c=packetCampaign(b,JSON.parse(opts.body))}catch{return new Response(null,{status:409})}
     return Response.json(result(c,CUTOVER))
   }}};
   if(ok)assert.equal((await dispatchClassicTick(env,CUTOVER)).campaign,expectedCampaign(a,CUTOVER));
   else await assert.rejects(dispatchClassicTick(env,CUTOVER));
   assert.equal(hits,1);
  }
 }finally{Date.now=old}
});
class Store{
 constructor(path=':memory:'){this.db=new DatabaseSync(path);this.sql={exec:(q,...p)=>{const stmt=this.db.prepare(q);const rows=stmt.columns().length?stmt.all(...p):(stmt.run(...p),[]);return {toArray:()=>rows,one:()=>rows[0]}}}}
 transactionSync(f){this.db.exec('BEGIN');try{const x=f();this.db.exec('COMMIT');return x}catch(e){this.db.exec('ROLLBACK');throw e}}
}

const terms=(now)=>({DE0000000001:{contractClockVersion:2,currency:'EUR',underlying:'XAU/USD',checked:now,direction:'LONG',strike:1600,ko:1700,ratio:.1,termsBasis:'fixed-classic-before-maturity',validBefore:null}});
function makeMarket(minute,now,fxAt,gold=2000,stop=1980){
 const m={ready:true,priceFresh:true,price:gold,dataAt:now,analysisBarAt:minute,learningPolicy:'entry-filter-v2-guarded:baseline',direction:'LONG',score:90,ruleVersion:'test-only',session:{entryAllowed:true},atr:10,trendContext:{available:true,intact:true,direction:'LONG'},plan:{kind:'candidate',unit:'USD/oz',entry:gold,stop,target:gold+40,direction:'LONG'}};
 return {scope:'external-paper-comparison-v1',classicInputStatus:'policy-confirmed',now,classicMarket:m,spots:{is_genuine_xauusd_spot:true,estimated:false,spot_price_as_of:now,xaus:gold},classicPolicy:{issuedAt:minute-1000,expiresAt:now+60000,sourceDigest:'2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b'},monitoring:Object.fromEntries(profiles.map(p=>[p,m])),modelFxAt:fxAt,source:'https://biquote.io/api/XAUUSD'}
}
function model(p){const r=spawnSync('python',['-c','import json,sys,model_price_plan_candidate as m; print(json.dumps(m.plan_model(json.load(sys.stdin))))'],{cwd:root,input:JSON.stringify(p),encoding:'utf8'});if(r.status)throw Error(r.stderr);return JSON.parse(r.stdout)}
test('actual ledger transaction, Python engine, duplicate and restart-like reuse',async()=>{
 const old=Date.now;let minute=CUTOVER,now=minute+1000;Date.now=()=>now;let modelCalls=0;
 const env={...flag,CLASSIC_MODEL_MODE:'1',CLASSIC_RESEARCH_TOKEN:'x'.repeat(40),CLASSIC_RESEARCH_INPUT:{fetch:async(url)=>{
  const base={scope:'model-price-terms-v1',modelOnly:true,executable:false,realOrders:false,day:'2026-12-18',listDigest:sha};
  return Response.json(url.includes('?')?{...base,status:'terms-ready',terms:terms(now)}:{...base,status:'list-ready'})
 }}};
 const dir=mkdtempSync(join(tmpdir(),'epoch-proof-'));const dbpath=join(dir,'ledger.sqlite');let s=new Store(dbpath);const tick=async(gold,stop)=>modelPriceTick(s,env,minute,p=>{modelCalls++;return model(p)},{campaign:NEXT,clock:()=>now,fx:async()=>({source:'BiQuote EUR/USD',at:now,rate:.9}),market:async(env,trades,m,fxAts)=>makeMarket(m,now,fxAts[0],gold,stop),sleep:async()=>{}});
 try{
  let first=await(await tick(2000,1980)).json();assert.equal(first.status,'model-checked');assert.equal(first.genesis,true);assert.equal(first.priorSha,null);assert.equal(modelCalls,1);
  let raw=s.db.prepare('SELECT payload FROM mp_state').get().payload;let st=JSON.parse(raw);let ends=Object.fromEntries(profiles.map(p=>[p,st.accounts[p].endAt]));
  assert.equal(genesisFlat({state:st,events:Object.fromEntries(profiles.map(p=>[p,[]]))},profiles,cap,ends,now,now),true);
  s.db.close();s=new Store(dbpath);
  let replay=await(await tick(2000,1980)).json();assert.equal(replay.status,'model-duplicate');assert.equal(replay.receiptSha,first.receiptSha);assert.equal(modelCalls,1);
  minute+=60000;now=minute+1000;let second=await(await tick(2000,1980)).json();assert.equal(second.status,'model-checked');assert.equal(second.priorSha,first.receiptSha);assert.equal(second.genesis,false);
  let entered=JSON.parse(s.db.prepare('SELECT payload FROM mp_state').get().payload);assert.equal(entered.accounts.normal1000dec.entries,1);
  minute+=60000;now=minute+1000;let third=await(await tick(1970,1950)).json();assert.equal(third.status,'model-checked');assert.equal(third.priorSha,second.receiptSha);let closed=JSON.parse(s.db.prepare('SELECT payload FROM mp_state').get().payload);assert.equal(closed.accounts.normal1000dec.exits,1);
  assert.equal(s.db.prepare('SELECT count(*) n FROM mp_receipts').get().n,3);
  const saved=s.db.prepare('SELECT sha,payload FROM mp_state').get();assert.equal(Buffer.from(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(saved.payload))).toString('hex'),saved.sha);
 }finally{Date.now=old;s.db.close();rmSync(dir,{recursive:true,force:true})}
});
