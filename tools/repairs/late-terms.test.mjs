import {test} from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import {modelTermsResponse} from './model-terms-route.mjs';
const hash=s=>createHash('sha256').update(s).digest('hex');
const now=Date.parse('2026-12-11T09:00:00Z'), stamp=new Date(now-60_000).toISOString();
const id='DE0000000001'.slice(0,-1);
const validId=Array.from({length:10},(_,n)=>id+n).find(s=>{const a=s.replace(/[A-Z]/g,c=>String(c.charCodeAt(0)-55));return [...a].reverse().reduce((v,c,i)=>{const x=Number(c)*(1+i%2);return v+(x>9?x-9:x)},0)%10===0});
function fixture(){
 const sql=new DatabaseSync(':memory:');
 sql.exec('CREATE TABLE bob_classic_morning_research_v1(id INTEGER PRIMARY KEY,day,batch,at INTEGER,attempts INTEGER,daily INTEGER,state,payload); CREATE TABLE bob_handset_runs_v1(digest,payload)');
 const original={batchId:'a'.repeat(32),uploadedAt:'2026-12-11T07:04:00Z'};
 const packet=JSON.stringify({isins:[validId],originalList:original,receivedAt:'2026-12-11T07:09:00Z',tradeApproved:false,realOrders:false,scope:'unverified-app-observations-not-market-inputs',results:[{isin:validId,matchedCurrentList:true}]});
 sql.prepare('insert into bob_handset_runs_v1 values(?,?)').run(hash(packet),packet);
 const old={state:'no-eligible-model',scope:'handset-membership-model-only',executable:false,realOrders:false,items:[{isin:validId,state:'issuer-terms-unconfirmed'}],listReferenceAt:original.uploadedAt};
 sql.prepare('insert into bob_classic_morning_research_v1 values(1,?,?,?,2,2,?,?)').run('2026-12-11',original.batchId,now-70*60_000,old.state,JSON.stringify(old));
 const db={prepare:q=>{const h=sql.prepare(q);const api=(args)=>({first:async()=>h.get(...args),run:async()=>({meta:h.run(...args)})});return {...api([]),bind:(...args)=>api(args)};}};
 const source='https://www.comdirect.de/inf/zertifikate/'+validId,fields={issuer:'BNP Paribas',underlying:'XAU/USD',currency:'EUR',direction:'LONG',ratio:.1,quanto:false};
 const item={isin:validId,direction:'LONG',state:'incomplete',sourceStatusEvidence:{issuerStatus:1,issuerVerified:true,issuerTerminal:false},fieldRecovery:{isin:validId,source,state:'active',inactive:false,checkedAt:stamp,unresolvedConflicts:[],conflicts:[],observations:Object.fromEntries(Object.entries(fields).map(([k,value])=>[k,{source,conditionVerified:true,value,reviewedAt:stamp}]))},timeEvidence:{terms:Object.fromEntries(['ko','strike'].map(k=>[k,{sourceField:'dated-terms-row',conditionVerified:true,dateText:'11.12.2026',sourceTimeRaw:'11.12.2026',value:3200}]))}};
 const read=async()=>{const raw=JSON.stringify({status:'ok',listUploadedAt:original.uploadedAt,lastCheckedAt:stamp,items:[item]});return {at:Date.parse(stamp)/1000,payload:JSON.stringify({format:'gzip-json-v1',data:gzipSync(raw).toString('base64'),sha256:hash(raw),sourceAt:stamp})}};
 const term={contractClockVersion:2,validBefore:null,direction:'LONG',ko:3200,strike:3200,ratio:.1,checked:now,termsBasis:'dated-issuer',termsDate:'2026-12-11'};
 let calls=0;
 const observe=async(row,m,p,n,clock,r,ids)=>{calls++;assert.deepEqual(ids,[validId]);return {items:[{isin:validId,state:'missing-current-gold-or-fx',researchTerms:term}]}};
 return {sql,db,item,read,observe,calls:()=>calls,run:(fn=observe)=>modelTermsResponse(db,read,'recovery',now,fn),daily:()=>sql.prepare('select daily from bob_classic_morning_research_v1').get().daily};
}
test('one spare check, persisted and replayable, without a second issuer call',async()=>{
 const f=fixture();const good=await f.run();assert.equal(good.status,'terms-ready');assert.equal(f.daily(),3);
 assert.equal((await f.run()).terms[validId].checked,now);assert.equal(f.calls(),1);
});
for(const [name,change] of Object.entries({
 'undated terms':f=>{f.item.timeEvidence.terms.ko.dateText='10.12.2026'},
 'terminal issuer':f=>{f.item.sourceStatusEvidence.issuerTerminal=true},
 'unresolved disagreement':f=>{f.item.fieldRecovery.unresolvedConflicts=['strike']},
 'recent initial check':f=>f.sql.prepare('update bob_classic_morning_research_v1 set at=?').run(now-5000),
 'different morning list':f=>f.sql.exec("update bob_classic_morning_research_v1 set batch='other'"),
 'no independently verified products':f=>{f.item.state='closed'}
})){
 test(name+' leaves slot and account state intact',async()=>{const f=fixture();change(f);assert.equal((await f.run()).status,'no-late-proof');assert.equal(f.daily(),2);assert.equal(f.calls(),0);});
}
test('new receipt during issuer read cannot receive or save superseded terms',async()=>{const f=fixture();const run=await f.run(async(...args)=>{const res=await f.observe(...args);f.sql.prepare('insert into bob_handset_runs_v1 values(?,?)').run('0'.repeat(64),'{}');return res});assert.equal(run.status,'list-changed');assert.equal(f.sql.prepare("select json_type(payload,'$.modelTermsRecovery.terms') t from bob_classic_morning_research_v1").get().t,null);});
test('failed final issuer verification cannot authorize a model',async()=>{const f=fixture();assert.equal((await f.run(async()=>({items:[]}))).status,'no-eligible-terms');assert.equal((await f.run()).status,'no-late-proof');});

test('complete analysis records still require current independently verified issuer fields',async()=>{
 const f=fixture();f.item.state='analysis-evidence-complete';assert.equal((await f.run()).status,'terms-ready');
 const bad=fixture();bad.item.state='analysis-evidence-complete';bad.item.sourceStatusEvidence.issuerVerified=false;
 assert.equal((await bad.run()).status,'no-late-proof');assert.equal(bad.daily(),2);
});
test('attempt count is journaled before supplier read, failed identities cannot be queried twice',async()=>{
 const f=fixture();await assert.rejects(f.run(async()=>{throw Error('provider timeout')}));
 const v=JSON.parse(f.sql.prepare('select payload from bob_classic_morning_research_v1').get().payload).modelTermsRecovery;
 assert.equal(v.used,1);assert.equal(v.claiming,true);assert.equal((await f.run()).status,'no-late-proof');
});
