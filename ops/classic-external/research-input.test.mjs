import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {researchInput} from './research-input.mjs';
const n=Date.parse('2026-12-10T09:00:00Z'),iso=x=>new Date(x).toISOString(),id='DE000TEST009',h=s=>createHash('sha256').update(s).digest('hex');
function fixture(){
 const raw=JSON.stringify({listOrigin:'degiro-screenshot',listUploadedAt:iso(n-600000),products:[{isin:id}]});
 const m={isin:id,direction:'LONG',underlying:'XAU/USD',ratio:0.1,ko:4000,strike:4000,classification:43,checkedAt:iso(n-30000),tradingEndAt:iso(n+3600000)};
 return {schema:'classic-committed-list-v1',listJson:raw,listSha256:h(raw),auditFeedBinding:'sha256-v1:'+h('bob-product-feed-v1\0'+raw),modelTerms:{[id]:m}};
}
const calc=(s,market,now=n)=>researchInput(async()=>({at:n/1000,payload:JSON.stringify({sourceAt:iso(n),classicOriginalList:s})}),market,now);
const original=()=>({gold:4150,fx:.92,goldAt:iso(n-2000),fxAt:iso(n-1000),fxEffectiveAt:iso(n-4000)});
test('original list plus contract and dated inputs produce the same intrinsic EUR as Bob',async()=>{
 const r=await calc(fixture(),original);assert.equal(r.items[0].price,13.8);
 for(const k of ['ask','bid','tradeApproved'])assert.equal(r.items[0][k],undefined);
 assert.equal(r.executable,false);
});
test('partial, conflicting, stale or unqualified inputs cannot create a price',async()=>{
 const bomb=()=>{throw Error('unexpected market read')};
 assert.equal((await calc(undefined,bomb)).state,'missing-committed-list');
 assert.equal((await calc({...fixture(),listSha256:'0'.repeat(64)},bomb)).state,'invalid-committed-list');
 assert.equal((await calc({...fixture(),modelTerms:{}},bomb)).items[0].state,'missing-current-terms');
 for(const q of [null,{...original(),fxAt:iso(n-16001),goldAt:iso(n)}, {...original(),gold:3900},
  {...original(),receivedAt:n+65000}, {...original(),goldAt:'no clock'}])
   assert.equal((await calc(fixture(),()=>q)).items[0].price,undefined);
 assert.equal((await calc(fixture(),bomb,n+86400000)).state,'invalid-or-old-list');
});
import {memberIds,observeMembers,sgTerms} from './research-input.mjs';
const batch='a'.repeat(32),isin='DE000FG4JXV7';
const run=n=>{const payload=JSON.stringify({scope:'unverified-app-observations-not-market-inputs',realOrders:false,tradeApproved:false,originalList:{batchId:batch,uploadedAt:iso(n-300000)},receivedAt:iso(n-60000),isins:[isin],results:[{isin,matchedCurrentList:true,observation:{fields:{'Zuletzt':999}}}]});return {payload,digest:h(payload)}};
const prod={Isin:isin,Id:101,Status:1,Currency:'EUR',ExchangeCode:'CBDE',AssetNMP:'XAUUSD',AssetCurrency:'USD',ProductClassificationId:43,IsQuanto:false};
const props=Object.entries({Isin:[isin],PutOrCall:['Call'],Ratio:[10,':1'],Strike:[4000,'USD'],Barrier:[4000,'USD'],StrikeBarrierUpdateTime:['2026-12-10T08:00:00'],ClassificationName:['Open-End Turbo']}).map(([Name,[Value,Suffix]])=>({Name,Value,Suffix}));
test('matched handset identity plus separate official terms, no handset price in arithmetic',async()=>{
 const v=await observeMembers(run(n),original,async u=>u.endsWith(isin)?prod:props,n,()=>n);
 assert.equal(v.items[0].price,13.8);assert.equal(v.completeOriginalList,false);
 assert.deepEqual(await memberIds({...run(n),digest:'0'.repeat(64)},n),[]);
 for(const p of [{...prod,Status:2},{...prod,IsQuanto:true},{...prod,AssetNMP:'FUTURE'},{...prod,Currency:'CHF'}])assert.equal(sgTerms(p,props,isin,n),null);
 assert.equal(sgTerms(prod,props.concat(props[0]),isin,n),null);
 assert.equal(sgTerms(prod,props.map(p=>p.Name==='StrikeBarrierUpdateTime'?{...p,Value:'2026-12-09T14:00:00'}:p),isin,n),null);
 const before=n-3*3600000;assert.equal((await observeMembers(run(before),()=>assert.fail(),()=>assert.fail(),before,()=>before)).state,'outside-session');
});
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {morningValuation} from './research-input.mjs';
test('natural reader is indexed, capped and idempotent; blocked evidence stays blocked',async()=>{
 const now=Date.now,fetch0=globalThis.fetch;
 const db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('./morning-research.sql',import.meta.url),'utf8'));
 db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT)');
 const a=run(n);db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(a.digest,a.payload);
 const env={CLASSIC_MORNING_RESEARCH:'1',DB:{withSession:()=>({prepare(sql){let args=[];const q=db.prepare(sql);return {bind(...a){args=a;return this},first:async()=>q.get(...args),run:async()=>({meta:{changes:Number(q.run(...args).changes)}})}}})}};
 const read=()=>db.prepare('SELECT * FROM bob_classic_morning_research_v1').get();
 try{globalThis.fetch=async()=>new Response(null,{status:404});let t=n+300000;Date.now=()=>t;
   await Promise.all([morningValuation(env,t),morningValuation(env,t)]);
   assert.equal(read().attempts,1);assert.equal(read().state,'no-eligible-model');assert.equal(JSON.parse(read().payload).items[0].price,undefined);
   t+=300000;await morningValuation(env,t);assert.equal(read().attempts,1);
   t+=900000;await morningValuation(env,t);assert.equal(read().attempts,2);
   t+=900000;await morningValuation(env,t);assert.equal(read().attempts,2);
 }finally{Date.now=now;globalThis.fetch=fetch0;db.close()}
});
