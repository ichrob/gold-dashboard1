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
import {auditItems,bnpTerms,liveResearchMarket,staticAudit} from './research-input.mjs';
import {gzipSync} from 'node:zlib';
function originalIssuer(){
 const url='https://www.comdirect.de/inf/zertifikate/'+isin,source='https://derivate.bnpparibas.com/product-details/'+isin+'/';
 const obs=Object.fromEntries(Object.entries({issuer:'BNP Paribas',underlying:'XAU/USD',currency:'EUR',ratio:.1,quanto:false,direction:'LONG'}).map(([k,value])=>[k,{value,source:url,reviewedAt:iso(n),conditionVerified:true}]));
 const terms=Object.fromEntries(['strike','ko'].map(k=>[k,{value:4000,source,sourceField:'dated-terms-row',dateText:'10.12.2026',sourceTimeRaw:'10.12.2026',reviewedAt:iso(n),conditionVerified:true}]));
 const item={isin,direction:'LONG',state:'incomplete',fieldRecovery:{isin,source:url,state:'active',inactive:false,conflicts:[],unresolvedConflicts:[],checkedAt:iso(n),observations:obs},timeEvidence:{terms},sourceStatusEvidence:{issuerStatus:1,issuerVerified:true,issuerTerminal:false}};
 const config=Object.fromEntries(['isMatured','isKnockedOut','isMaturedOrKnockOut','isCanceled','isEarlyRedeemed','isLifeCycleEnded','hasMultipleUnderlying'].map(k=>[k,false]));
 const data={result:{isin,issuerCompanyName:'BNP Paribas',derivativeTypeName:'Unlimited Long',keyFigures:{maturityDateTimestamp:-1},config:{...config,isPublicTradable:true},currency:{isoCode:'EUR'},first:{underlyingISIN:'USFX00000XAU',currency:{isoCode:'USD'},strikeCurrencyIsoCode:'USD',strikeAbsolute:4000,knockOutAbsolute:4000,ratio:.1}}};
 return {item,data};
}
test('original BNP terms and verified independent static fields are both mandatory',()=>{
 const {item,data}=originalIssuer();assert.equal(bnpTerms(data,item,isin,n).termsBasis,'dated-issuer');
 for(const mutate of [(d,i)=>d.result.first.ratio=1,(d,i)=>d.result.config.isKnockedOut=true,(d,i)=>i.timeEvidence.terms.ko.dateText='09.12.2026',(d,i)=>i.fieldRecovery.observations.quanto.value=true,(d,i)=>i.fieldRecovery.observations.issuer.source='screen',(d,i)=>i.fieldRecovery.unresolvedConflicts=['strike']]){
  const d=structuredClone(data),i=structuredClone(item);mutate(d,i);assert.equal(bnpTerms(d,i,isin,n),null)}
});
test('SG status 65 and fixed Classic expire at maturity; no proof by omission',()=>{
 assert.ok(sgTerms({...prod,Status:65},props,isin,n));
 for(const Status of [0,2,3,66,67,73,81,97,129,'65',true])assert.equal(sgTerms({...prod,Status},props,isin,n),null);
 const {item}=originalIssuer();const o=item.fieldRecovery.observations;o.issuer.value='Société Générale';o.ko={value:4000};o.strike={value:4000};
 const p={...prod,IsQuanto:undefined,MaturityDate:'2026-12-18T00:00:00'},rows=props.filter(r=>r.Name!=='StrikeBarrierUpdateTime').map(r=>r.Name==='ClassificationName'?{...r,Value:'Classic Turbo-Optionsscheine'}:r);
 assert.equal(sgTerms(p,rows,isin,n,item).termsBasis,'fixed-classic-before-maturity');
 assert.equal(sgTerms({...p,IsQuanto:true},rows,isin,n,item),null);assert.equal(sgTerms({...p,MaturityDate:'2026-12-10T00:00:00'},rows,isin,n,item),null);
 o.ko.value=4001;assert.equal(sgTerms(p,rows,isin,n,item),null);
});
test('audit row must match the exact handset upload, original bytes, freshness and source clock',async()=>{
 const {item}=originalIssuer(),sourceAt=iso(n),listAt=iso(n-600000);
 const raw=JSON.stringify({items:[item],status:'ok',lastCheckedAt:sourceAt,listUploadedAt:listAt});
 const packet={format:'gzip-json-v1',sha256:h(raw),sourceAt,data:gzipSync(raw).toString('base64')};const fetch=p=>()=>({at:n/1000,payload:JSON.stringify(p)});
 assert.deepEqual(await auditItems(fetch(packet),listAt,n),[item]);assert.deepEqual(await auditItems(fetch({...packet,sha256:'0'.repeat(64)}),listAt,n),[]);
 assert.deepEqual(await auditItems(fetch(packet),iso(n),n),[]);assert.deepEqual(await auditItems(fetch(packet),listAt,n+3600001),[]);
});
test('delayed EUR feed uses separately observed FX, preserving clocks and inversion',async()=>{
 const g={xau:{currency:'USD',unit:'oz',price:4000},spot_usd_oz:4000,data_state:{status:'fresh',source:'upstream',as_of:iso(n-4000)},updated_at:iso(n)};
 const f={result:'success',source:'live',base:'USD',sources:{EUR:'live'},rates:{EUR:.9},effective_at:{EUR:iso(n)},data_updated_at:iso(n),delayed_minutes:15,market_session:'open'};
 const q={symbol:'EURUSD',marketState:'open',stale:false,bid:1.2,ask:1.3,lastQuoteAt:iso(n-3000)};
 const run=q=>liveResearchMarket(u=>u.includes('xaus.com')?g:u.includes('biquote')?q:f,()=>n,()=>Promise.resolve(),1);
 const x=await run(q);assert.equal(x.fx,.8);assert.equal(x.fxAt,q.lastQuoteAt);assert.equal(x.goldAt,g.data_state.as_of);
 for(const u of [{...q,symbol:'USDEUR'},{...q,stale:true},{...q,ask:1},{...q,lastQuoteAt:iso(n-45000)},{...q,lastQuoteAt:iso(n+1)}])assert.equal(await run(u),null);
});

test('second original spot and a previous in-window FX tick can form a genuine pair',async()=>{
 const spot=(t,price)=>({xau:{currency:'USD',unit:'oz',price},spot_usd_oz:price,data_state:{status:'fresh',source:'upstream',as_of:iso(t)},updated_at:iso(t)});
 let t=n,round=0;const provider=async u=>{if(u.includes('currency=USD'))return spot(n-65000,4000);
   if(u.endsWith('compact=1'))return round?spot(n-7000,4001):spot(n-45000,4000);
   if(u.includes('biquote'))return {symbol:'EURUSD',marketState:'open',stale:false,bid:1.1,ask:1.11,lastQuoteAt:iso(t)};return null};
 const x=await liveResearchMarket(provider,()=>t,async()=>{round++;t+=12000});
 assert.equal(x.goldAt,iso(n-7000));assert.equal(x.fxAt,iso(n));assert.equal(x.gold,4001);
});
test('one market recovery consumes the last daily attempt without resetting ordinary attempts',async()=>{
 const now=Date.now,fetch0=globalThis.fetch,db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('./morning-research.sql',import.meta.url),'utf8'));
 db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT)');const a=run(n);db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(a.digest,a.payload);
 const at=n+300000;const env={CLASSIC_MORNING_RESEARCH:'1',DB:{withSession:()=>({prepare(sql){let args=[];const q=db.prepare(sql);return {bind(...v){args=v;return this},first:async()=>q.get(...args),run:async()=>({meta:{changes:Number(q.run(...args).changes)}})}}})}};
 db.prepare('INSERT INTO bob_classic_morning_research_v1 VALUES(1,?,?,?,?,?,?,?)').run('2026-12-10',batch,n,2,2,'no-eligible-model',JSON.stringify({items:[{state:'missing-current-gold-or-fx'}]}));
 try{let t=at;Date.now=()=>t;globalThis.fetch=async()=>new Response(null,{status:404});await Promise.all([morningValuation(env,t),morningValuation(env,t)]);
 const first=db.prepare('SELECT * FROM bob_classic_morning_research_v1').get();assert.equal(first.daily,3);assert.equal(first.attempts,2);assert.equal(JSON.parse(first.payload).marketClockRetry,true);
 t+=300000;await morningValuation(env,t);assert.deepEqual(db.prepare('SELECT * FROM bob_classic_morning_research_v1').get(),first);
 }finally{Date.now=now;globalThis.fetch=fetch0;db.close()}
});
import {researchValue} from './research-input.mjs';
test('a confirmed private contract can be valued without reading the product source again',async()=>{
 const m={checked:n,direction:'LONG',ratio:.1,ko:4000,strike:4000,termsBasis:'dated-issuer',termsDate:'2026-12-10'};
 const g={...original(),goldAt:iso(n+299000),fxAt:iso(n+298000),fxEffectiveAt:iso(n+298000)};
 assert.equal(researchValue(isin,m,g,n+300000).price,13.8);
 assert.equal(researchValue(isin,{...m,checked:n-900001},g,n+300000).state,'issuer-terms-unconfirmed');
 assert.equal(researchValue(isin,m,{...g,gold:3999},n+300000).state,'barrier-or-strike-reached');
 const now=Date.now,fetch0=globalThis.fetch,db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('./morning-research.sql',import.meta.url),'utf8'));
 db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT)');const a=run(n);db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(a.digest,a.payload);
 const payload={scope:'handset-membership-model-only',termSnapshotVersion:1,executable:false,realOrders:false,listReferenceAt:iso(n-300000),items:[researchValue(isin,m,null,n)]};
 db.prepare('INSERT INTO bob_classic_morning_research_v1 VALUES(1,?,?,?,?,?,?,?)').run('2026-12-10',batch,n,2,3,'no-eligible-model',JSON.stringify(payload));
 const env={CLASSIC_MORNING_RESEARCH:'1',DB:{withSession:()=>({prepare(sql){let args=[];const q=db.prepare(sql);return {bind(...v){args=v;return this},first:async()=>q.get(...args),run:async()=>({meta:{changes:Number(q.run(...args).changes)}})}}})}};
 const t=n+300000;let calls=0;
 try{Date.now=()=>t;globalThis.fetch=async u=>{calls++;assert.doesNotMatch(u,/Products|product.header/i);
 const p=u.includes('xaus.com')?{xau:{price:4150,currency:'USD',unit:'oz'},spot_usd_oz:4150,data_state:{status:'fresh',source:'upstream',as_of:g.goldAt},updated_at:g.goldAt}:u.includes('biquote')?{symbol:'EURUSD',bid:1.25,ask:1.25,stale:false,marketState:'open',lastQuoteAt:g.fxAt}:{};return Response.json(p)};
 await Promise.all([morningValuation(env,t),morningValuation(env,t)]);const o=db.prepare('SELECT * FROM bob_classic_morning_research_v1').get(),b=JSON.parse(o.payload);
 assert.equal(o.daily,3);assert.equal(o.attempts,2);assert.equal(o.state,'modeled');assert.equal(b.marketAttempts,1);assert.equal(b.items[0].price,12);assert.equal(calls,5);
 }finally{Date.now=now;globalThis.fetch=fetch0;db.close()}
});
test('market-only recovery may span the publishing minute but never relaxes either original clock',async()=>{
 let time=n,round=0;const evidence={};
 const provider=u=>u.includes('xaus.com')?{xau:{price:4100,currency:'USD',unit:'oz'},spot_usd_oz:4100,data_state:{status:'fresh',source:'upstream',as_of:iso(round>=6?n+45000:n-90000)},updated_at:iso(time)}:
 u.includes('biquote')?{symbol:'EURUSD',marketState:'open',stale:false,bid:1.08,ask:1.081,lastQuoteAt:iso(time)}:null;
 const m=await liveResearchMarket(provider,()=>time,async d=>{time+=d;round++},8,evidence);
 assert.equal(evidence.round,7);assert.ok(time-n>=60000);assert.ok(Math.abs(Date.parse(m.goldAt)-Date.parse(m.fxAt))<=15000);
 assert.ok(time-Date.parse(m.goldAt)<=60000);
});
import {completePartial} from './research-input.mjs';
test('late issuer publication completes a partial batch once, without re-dating old marks',async()=>{
 const savedNow=Date.now,t=n+3600000;Date.now=()=>t;
 const db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('./morning-research.sql',import.meta.url),'utf8'));db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT)');
 try{const device=JSON.parse(run(n).payload);device.isins.push(id);device.results.push({isin:id,matchedCurrentList:true});const raw=JSON.stringify(device),digest=h(raw);db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(digest,raw);
 const was={isin:id,state:'intrinsic-only',price:5,goldAt:iso(n-3000)},old={scope:'handset-membership-model-only',state:'modeled',executable:false,realOrders:false,listReferenceAt:device.originalList.uploadedAt,items:[was,{isin,state:'issuer-terms-unconfirmed'}]};
 const row={old_day:'2026-12-10',batch,old_at:n,old_payload:JSON.stringify(old),digest,uploaded:old.listReferenceAt};
 db.prepare('INSERT INTO bob_classic_morning_research_v1 VALUES(1,?,?,?,?,?,?,?)').run(row.old_day,batch,n,2,3,'modeled',row.old_payload);
 const api={prepare(sql){let args=[];const q=db.prepare(sql);return {bind(...v){args=v;return this},first:async()=>q.get(...args),run:async()=>({meta:{changes:Number(q.run(...args).changes)}})}}};
 let count=0;const observe=async(...x)=>{count++;assert.deepEqual(x.at(-1),[isin]);return {...old,items:[{isin,state:'missing-current-gold-or-fx',researchTerms:{ratio:.1,direction:'LONG',ko:4000,strike:4000,checked:t,termsBasis:'dated-issuer',termsDate:'2026-12-10'}}]}};
 const read=()=>JSON.parse(db.prepare('SELECT payload FROM bob_classic_morning_research_v1').get().payload);
 await completePartial(api,row,old,n+300000,null,observe);assert.equal(count,0);
 await Promise.all([completePartial(api,row,old,t,null,observe),completePartial(api,row,old,t,null,observe)]);assert.equal(count,1);assert.deepEqual(read().items[0],was);assert.equal(read().lateChecks,1);
 const late=read();Date.now=()=>t+300000;const market=async()=>({...original(),goldAt:iso(Date.now()),fxAt:iso(Date.now()),fxEffectiveAt:iso(Date.now())});
 await completePartial(api,{...row,old_payload:JSON.stringify(late)},late,t+300000,null,observe,market);assert.equal(count,1);assert.deepEqual(read().items[0],was);assert.equal(read().items[1].price,13.8);
 }finally{Date.now=savedNow;db.close()}
});
import {newOwnerBatch} from './research-input.mjs';
test('new authenticated upload gets its own result after earlier budget exhaustion',async()=>{
 const now=Date.now;const db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('./morning-research.sql',import.meta.url),'utf8'));db.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT)');
 try{const t=n+7200000;Date.now=()=>t;const newRun=run(t);db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(newRun.digest,newRun.payload);
 const before={realOrders:false,executable:false,listReferenceAt:iso(n-300000),items:[{isin:id,state:'intrinsic-only',price:777}]},old=JSON.stringify(before),prev='b'.repeat(32);
 db.prepare('INSERT INTO bob_classic_morning_research_v1 VALUES(1,?,?,?,?,?,?,?)').run('2026-12-10',prev,n,2,3,'modeled',old);
 const row={digest:newRun.digest,batch,old_batch:prev,old_day:'2026-12-10',old_at:n,old_payload:old,uploaded:iso(t-300000),daily:3};
 const api={prepare(sql){let args=[];const q=db.prepare(sql);return {bind(...v){args=v;return this},first:async()=>q.get(...args),run:async()=>({meta:{changes:Number(q.run(...args).changes)}})}}};
 let calls=0;const observe=async()=>{calls++;return {scope:'handset-membership-model-only',realOrders:false,executable:false,listReferenceAt:row.uploaded,state:'no-eligible-model',items:[{isin,state:'issuer-terms-unconfirmed'}]}};
 await newOwnerBatch(api,{...row,uploaded:before.listReferenceAt},t,null,observe);assert.equal(calls,0);await Promise.all([newOwnerBatch(api,row,t,null,observe),newOwnerBatch(api,row,t,null,observe)]);
 const res=db.prepare('SELECT * FROM bob_classic_morning_research_v1').get();assert.equal(calls,1);assert.equal(res.batch,batch);assert.equal(res.daily,3);assert.equal(res.attempts,1);assert.equal(JSON.parse(res.payload).ownerRefresh.count,1);assert.equal(JSON.parse(res.payload).items[0].price,undefined);
 }finally{Date.now=now;db.close()}
});
