import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {DatabaseSync} from 'node:sqlite';
import {patchModelOwnerListBundle} from './patch-model-owner-list-identity.mjs';
// Offline exact-module regression: two input files are the pinned deployed originals.
// All receipts and prices below are isolated synthetic fixtures; no network or production DB.
const source={modelTerms:readFileSync(process.argv[2],'utf8'),learningPair:readFileSync(process.argv[3],'utf8')};
assert.throws(()=>patchModelOwnerListBundle({...source,modelTerms:source.modelTerms+'\n'}),/version changed/);
assert.throws(()=>patchModelOwnerListBundle({...source,learningPair:source.learningPair+'\n'}),/version changed/);
const patched=patchModelOwnerListBundle(source),dir=mkdtempSync(join(tmpdir(),'bob-owner-cas-'));
const now=Date.parse('2026-12-15T09:00:15Z'),uploadedAt=new Date(now-3600000).toISOString(),day='2026-12-15',batch='fixture';
let n=0;
const savedNow=Date.now;
try{
writeFileSync(join(dir,'research-input.mjs'),`import {createHash} from 'node:crypto';
export async function memberIds(row,n){if(!row||createHash('sha256').update(row.payload).digest('hex')!==row.digest)return [];const p=JSON.parse(row.payload);return p.isins.filter(id=>p.results.some(v=>v.isin===id&&v.matchedCurrentList===true));}
export const observeMembers=async()=>{throw Error('unexpected provider read')};
export const auditItems=async()=>[{isin:globalThis.bobAuditIsin||'L2',direction:'LONG',fieldRecovery:{checkedAt:new Date(${now}-10000).toISOString(),observations:{issuer:{value:'Société Générale'},ratio:{value:0.1}}}}];
export const staticAudit=()=>true;`);
writeFileSync(join(dir,'terms.mjs'),patched.modelTerms);
writeFileSync(join(dir,'pair.mjs'),patched.learningPair);
const {modelTermsResponse}=await import(pathToFileURL(join(dir,'terms.mjs')));
Date.now=()=>now;
const make=(ids,at,revision=1)=>{
 const payload=JSON.stringify({scope:'unverified-app-observations-not-market-inputs',tradeApproved:false,realOrders:false,originalList:{batchId:batch,uploadedAt},receivedAt:new Date(at).toISOString(),isins:ids,results:ids.map(isin=>({isin,matchedCurrentList:true})),revision});
 return {payload,digest:createHash('sha256').update(payload).digest('hex')};
};
const terms={contractClockVersion:2,direction:'LONG',ratio:0.1,strike:4000,ko:4000,termsBasis:'dated-issuer',termsDate:day,validBefore:null,checked:now-5000};
function fixture({targeted=true,changeBeforeReserve=false}={}){
 const db=new DatabaseSync(':memory:');
 db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT,payload TEXT);CREATE TABLE bob_classic_morning_research_v1(id INTEGER,day TEXT,batch TEXT,at INTEGER,daily INTEGER,attempts INTEGER,state TEXT,payload TEXT)');
 const insert=r=>db.prepare('INSERT INTO bob_handset_runs_v1 VALUES (?,?)').run(r.digest,r.payload);
 const broad=make(['L1','L2','S1'],now-120000),target=targeted?make(['L1'],now-50000,2):broad;
 insert(broad);if(targeted)insert(target);
 const other=make(['S1'],now-20000,3);
 const prior={listReferenceAt:uploadedAt,scope:'handset-membership-model-only',executable:false,realOrders:false,items:[{isin:'L2',state:'issuer-terms-unconfirmed'},{isin:'S1',state:'issuer-terms-unconfirmed'}]};
 db.prepare('INSERT INTO bob_classic_morning_research_v1 VALUES (1,?,?,?,?,?,?,?)').run(day,batch,now-4000000,2,2,'no-eligible-model',JSON.stringify(prior));
 let changed=false,calls=0,writes=0;
 const D1={withSession(){return this},prepare(sql){const st=db.prepare(sql);function args(a){return {first:async()=>st.get(...a)??null,all:async()=>({results:st.all(...a)}),run:async()=>{
   if(changeBeforeReserve&&!changed&&sql.includes('SET daily=3')){changed=true;insert(other)}
   writes++;return {meta:{changes:st.run(...a).changes}};
 }}};return {...args([]),bind:(...a)=>args(a)}}};
 const state=()=>{const row=db.prepare('SELECT daily,payload FROM bob_classic_morning_research_v1').get();return {daily:row.daily,payload:JSON.parse(row.payload)}};
 const recover=async(changeAfterReserve=false,empty=false)=>modelTermsResponse(D1,async()=>null,'recovery',now,async(row,_market,_provider,_n,_clock,_read,only)=>{
   calls++;assert.equal(row.digest,broad.digest);assert.deepEqual(only,[globalThis.bobAuditIsin||'L2']);if(changeAfterReserve)insert(other);
   return {items:empty?[]:[{isin:globalThis.bobAuditIsin||'L2',state:'missing-current-gold-or-fx',researchTerms:terms}]};
 });
 const pair=async(key)=>{const {retainLearningPair}=await import(pathToFileURL(join(dir,'pair.mjs')).href+'?case='+ ++n);
  const result={campaign:'classic-model-price-20261210',status:'model-checked',checked:8,modelOnly:true,realOrders:false,receiptSha:'a'.repeat(64),inputSha:'b'.repeat(64),scheduledTime:Math.floor(now/60000)*60000,goldAt:now-1000,fxAt:now-1000,
    learningPair:{...terms,isin:'L2',key,goldSource:'https://biquote.io/api/XAUUSD',gold:5000,usdEur:.9,fxSource:'BiQuote EUR/USD'}};
  await retainLearningPair(D1,result,now);
 };
 const setPayload=payload=>db.prepare('UPDATE bob_classic_morning_research_v1 SET payload=? WHERE id=1').run(JSON.stringify(payload));
 return {db,D1,broad,target,other,insert,state,recover,pair,setPayload,get calls(){return calls},get writes(){return writes}};
}
// 1. Actual DML: reserve/save using the latest head, keep selected receipt for provenance.
let f=fixture();try{
 const r=await f.recover();assert.equal(r.status,'terms-ready');assert.equal(r.sourceReceipt,f.broad.digest);assert.equal(f.calls,1);
 const {daily,payload}=f.state(),proof=payload.modelTermsRecovery;assert.equal(daily,3);assert.equal(proof.receipt,f.broad.digest);assert.equal(proof.headReceipt,f.target.digest);assert.equal(proof.claiming,false);assert.equal(proof.used,1);assert.deepEqual(proof.attempted,['L2']);assert.deepEqual(Object.keys(proof.terms),['L2']);
 // 2. The authoritative learning CAS accepts the captured head, but stores earlier provenance.
 await f.pair(proof.key);assert.equal(f.state().payload.learningLongPair.receipt,f.broad.digest);
}finally{f.db.close()}
// 3. A new actual head just before reservation must leave budget and provider untouched.
f=fixture({changeBeforeReserve:true});try{
 const r=await f.recover();assert.equal(r.status,'no-late-proof');assert.equal(f.calls,0);assert.equal(f.state().daily,2);assert.equal(f.state().payload.modelTermsRecovery,undefined);
}finally{f.db.close()}
// 4. A same-batch head change during provider read must still reject save and never reset budget.
f=fixture();try{
 const r=await f.recover(true);assert.equal(r.status,'list-changed');assert.equal(f.calls,1);const {daily,payload}=f.state();assert.equal(daily,3);assert.equal(payload.modelTermsRecovery.claiming,true);assert.equal(payload.modelTermsRecovery.terms,undefined);
}finally{f.db.close()}
// 5. A later head change after valid save must reject the learning CAS without rebind.
f=fixture();try{
 const r=await f.recover();assert.equal(r.status,'terms-ready');f.insert(f.other);await f.pair(f.state().payload.modelTermsRecovery.key);assert.equal(f.state().payload.learningLongPair,undefined);
}finally{f.db.close()}
// 6. Old proofs without separate head retain exact receipt behavior.
f=fixture({targeted:false});try{
 const r=await f.recover();assert.equal(r.status,'terms-ready');let p=f.state().payload;delete p.modelTermsRecovery.headReceipt;f.setPayload(p);await f.pair(p.modelTermsRecovery.key);assert.equal(f.state().payload.learningLongPair.receipt,f.broad.digest);
}finally{f.db.close()}
// 7. An explicitly invalid head must fail closed; no legacy fallback.
f=fixture({targeted:false});try{
 const r=await f.recover();assert.equal(r.status,'terms-ready');let p=f.state().payload;p.modelTermsRecovery.headReceipt=null;f.setPayload(p);await f.pair(p.modelTermsRecovery.key);assert.equal(f.state().payload.learningLongPair,undefined);
}finally{f.db.close()}
// 8. A spent, empty recovery is pinned to its original actual head; no new
// reservation attempt, provider call or write after a same-batch head change.
f=fixture();try{
 const first=await f.recover(false,true);assert.equal(first.status,'no-eligible-terms');
 const old=f.state(),writes=f.writes;assert.equal(old.payload.modelTermsRecovery.used,1);
 f.insert(f.other);globalThis.bobAuditIsin='S1';
 const next=await f.recover();assert.equal(next.status,'no-late-proof');
 assert.deepEqual(f.state(),old);assert.equal(f.calls,1);assert.equal(f.writes,writes);
}finally{delete globalThis.bobAuditIsin;f.db.close()}
// 9. Same head may continue the one already-accounted recovery budget; no reset.
f=fixture();try{
 assert.equal((await f.recover(false,true)).status,'no-eligible-terms');
 globalThis.bobAuditIsin='S1';assert.equal((await f.recover()).status,'terms-ready');
 const {daily,payload}=f.state(),proof=payload.modelTermsRecovery;
 assert.equal(daily,3);assert.equal(proof.used,2);assert.deepEqual(proof.attempted,['L2','S1']);
 assert.equal(proof.receipt,f.broad.digest);assert.equal(proof.headReceipt,f.target.digest);assert.equal(f.calls,2);assert.equal(f.writes,4);
}finally{delete globalThis.bobAuditIsin;f.db.close()}
// 10. Legacy proof without separate head is bound to its own receipt, not a new head.
f=fixture({targeted:false});try{
 assert.equal((await f.recover(false,true)).status,'no-eligible-terms');
 const p=f.state().payload;delete p.modelTermsRecovery.headReceipt;f.setPayload(p);
 globalThis.bobAuditIsin='S1';assert.equal((await f.recover()).status,'terms-ready');
 assert.equal(f.state().payload.modelTermsRecovery.headReceipt,f.broad.digest);assert.equal(f.calls,2);
}finally{delete globalThis.bobAuditIsin;f.db.close()}
f=fixture();try{
 assert.equal((await f.recover(false,true)).status,'no-eligible-terms');
 const p=f.state().payload;delete p.modelTermsRecovery.headReceipt;f.setPayload(p);
 globalThis.bobAuditIsin='S1';const old=f.state(),writes=f.writes;
 assert.equal((await f.recover()).status,'no-late-proof');assert.deepEqual(f.state(),old);
 assert.equal(f.calls,1);assert.equal(f.writes,writes);
}finally{delete globalThis.bobAuditIsin;f.db.close()}
// 11. Invalid explicit head never opts into the legacy receipt fallback.
for(const head of [null,'',[],['a'.repeat(64)],'invalid']){
 f=fixture({targeted:false});try{
  assert.equal((await f.recover(false,true)).status,'no-eligible-terms');
  const p=f.state().payload;p.modelTermsRecovery.headReceipt=head;f.setPayload(p);
  globalThis.bobAuditIsin='S1';const old=f.state(),writes=f.writes;
  assert.equal((await f.recover()).status,'no-late-proof');assert.deepEqual(f.state(),old);
  assert.equal(f.calls,1);assert.equal(f.writes,writes);
 }finally{delete globalThis.bobAuditIsin;f.db.close()}
}
// 12. Completed proven terms remain read-only when the currently validated
// list key and provenance are unchanged; no rebind or new recovery attempt.
f=fixture();try{
 const first=await f.recover();assert.equal(first.status,'terms-ready');
 const old=f.state(),writes=f.writes;f.insert(f.other);
 const next=await f.recover();assert.equal(next.status,'terms-ready');
 assert.deepEqual(next.terms,first.terms);assert.deepEqual(f.state(),old);
 assert.equal(f.calls,1);assert.equal(f.writes,writes);
 await f.pair(old.payload.modelTermsRecovery.key);assert.equal(f.state().payload.learningLongPair,undefined);
}finally{f.db.close()}
// 13. Malformed or still-claiming proof is not accepted even for read-only reuse.
for(const mutate of [p=>p.modelTermsRecovery.headReceipt=null,p=>p.modelTermsRecovery.claiming=true]){
 f=fixture();try{
  assert.equal((await f.recover()).status,'terms-ready');
  const p=f.state().payload;mutate(p);f.setPayload(p);const old=f.state(),writes=f.writes;
  assert.equal((await f.recover()).status,'no-late-proof');assert.deepEqual(f.state(),old);
  assert.equal(f.calls,1);assert.equal(f.writes,writes);
 }finally{f.db.close()}
}
// 14. During an allowed continuation, the existing atomic save still rejects
// a changed actual head without undoing the reserved budget.
f=fixture();try{
 assert.equal((await f.recover(false,true)).status,'no-eligible-terms');
 globalThis.bobAuditIsin='S1';assert.equal((await f.recover(true)).status,'list-changed');
 const {daily,payload}=f.state();assert.equal(daily,3);assert.equal(payload.modelTermsRecovery.used,2);
 assert.equal(payload.modelTermsRecovery.headReceipt,f.target.digest);assert.equal(payload.modelTermsRecovery.claiming,true);
 assert.equal(payload.modelTermsRecovery.terms,undefined);assert.equal(f.calls,2);
}finally{delete globalThis.bobAuditIsin;f.db.close()}
console.log('14 real SQLite CAS scenario groups + 2 exact-module negative hash checks passed; no live writes, no provider/network actions.');
}finally{Date.now=savedNow;rmSync(dir,{recursive:true,force:true})}
