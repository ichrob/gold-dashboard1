import {test} from 'node:test';
import assert from 'node:assert/strict';
import {generateKeyPairSync,sign,randomBytes} from 'node:crypto';
import worker,{processRequest,checks,permitsSimulation,PolicyStore} from './worker.mjs';
const {privateKey,publicKey}=generateKeyPairSync('ec',{namedCurve:'prime256v1'});
const jwk=publicKey.export({format:'jwk'});
const now=Math.floor(Date.now()/1000);
function req(action,body={},overrides={},key=privateKey){
 const payload=Buffer.from(JSON.stringify({audience:'bob-owner-v44-policy',timestamp:now,nonce:randomBytes(16).toString('hex'),action,body,...overrides}));
 return {payload:payload.toString('base64'),signature:sign('sha256',Buffer.concat([Buffer.from('BOB-OWNER-POLICY-V44\0'),payload]),key).toString('base64')};
}
class Storage {
 value=undefined; fail=false; lock=Promise.resolve();
 async transaction(fn){const prev=this.lock;let release;this.lock=new Promise(r=>release=r);await prev;try{let next=structuredClone(this.value);const out=await fn({get:async()=>structuredClone(next),put:async(k,v)=>{next=structuredClone(v);if(this.fail)throw Error('disk')}});this.value=next;return out}finally{release()}}
}
const run=(s,action,body,overrides,key,t=now)=>processRequest(s,req(action,body,overrides,key),jwk,t);
const target={limit:250,window:60,retention:5,role:'review'};
test('108 combinations x 10 checks',()=>{let n=0;for(const limit of [25,50,100,250,500,1000])for(const window of [60,120,300])for(const retention of [5,10,20])for(const role of ['read','review']){assert.equal(Object.keys(checks({limit,window,retention,role})).length,10);assert.equal(permitsSimulation({limit,window,retention,role},1,'live'),false);n++}assert.equal(n,108)});
test('signed preview, apply, readback, restore, chained journal',async()=>{const s=new Storage();assert.equal((await run(s,'read')).revision,0);const d=await run(s,'preview',{expectedRevision:0,policy:target});assert.equal((await run(s,'read')).revision,0);const a=await run(s,'apply',{draftId:d.draft.id,digest:d.digest});assert.deepEqual(a.policy,target);assert.equal(a.revision,1);const rb=await run(s,'restore-preview',{expectedRevision:1});assert.equal((await run(s,'apply',{draftId:rb.draft.id,digest:rb.digest})).revision,2);assert.equal((await run(s,'journal')).entries.length,2);assert.equal((await run(s,'read')).policy.limit,100)});
test('replay, wrong key, stale timestamp, audience and unknown action',async()=>{const s=new Storage(),r=req('read');await processRequest(s,r,jwk,now);await assert.rejects(processRequest(s,r,jwk,now));const other=generateKeyPairSync('ec',{namedCurve:'prime256v1'}).privateKey;await assert.rejects(run(s,'read',{}, {},other));await assert.rejects(run(s,'read',{}, {timestamp:now-61}));await assert.rejects(run(s,'read',{}, {audience:'elsewhere'}));await assert.rejects(run(s,'order',{}))});
test('forbidden fields and tampered digest',async()=>{const s=new Storage();await assert.rejects(run(s,'preview',{expectedRevision:0,policy:{...target,realOrders:true}}));const d=await run(s,'preview',{expectedRevision:0,policy:target});await assert.rejects(run(s,'apply',{draftId:d.draft.id,digest:'0'.repeat(64)}));assert.equal((await run(s,'read')).revision,0)});
test('concurrent apply only one winner; consumed and stale draft rejected',async()=>{const s=new Storage();const a=await run(s,'preview',{expectedRevision:0,policy:target}),b=await run(s,'preview',{expectedRevision:0,policy:{...target,limit:500}});const results=await Promise.allSettled([run(s,'apply',{draftId:a.draft.id,digest:a.digest}),run(s,'apply',{draftId:b.draft.id,digest:b.digest})]);assert.equal(results.filter(r=>r.status==='fulfilled').length,1);assert.equal((await run(s,'read')).revision,1)});
test('transaction failure and journal tampering fail closed',async()=>{const s=new Storage(),d=await run(s,'preview',{expectedRevision:0,policy:target});s.fail=true;await assert.rejects(run(s,'apply',{draftId:d.draft.id,digest:d.digest}));s.fail=false;assert.equal((await run(s,'read')).revision,0);await run(s,'apply',{draftId:d.draft.id,digest:d.digest});s.value.journal[0].event.after.limit=1000;await assert.rejects(run(s,'read'))});
test('read role denies metadata and duplicate fields rejected',async()=>{const s=new Storage();const d=await run(s,'preview',{expectedRevision:0,policy:{...target,role:'read'}});await run(s,'apply',{draftId:d.draft.id,digest:d.digest});await assert.rejects(run(s,'journal'));const r=req('read');const payload=Buffer.from(Buffer.from(r.payload,'base64').toString().replace('"action":"read"','"action":"read","action":"read"'));await assert.rejects(processRequest(s,{payload:payload.toString('base64'),signature:sign('sha256',Buffer.concat([Buffer.from('BOB-OWNER-POLICY-V44\0'),payload]),privateKey).toString('base64')},jwk,now))});
test('public deployment locked; no call into storage without enrollment',async()=>{let used=false;const env={POLICY_STORE:{get(){used=true;throw Error()}}};let h=await worker.fetch(new Request('https://x/health'),env);assert.equal(h.status,200);assert.equal((await h.json()).enrollment,'required');const f=await worker.fetch(new Request('https://x/v44/policy',{method:'POST',body:'{}'}),env);assert.equal(f.status,503);assert.equal(used,false);assert.equal((await worker.fetch(new Request('https://x/orders'),env)).status,404);assert.equal((await worker.fetch(new Request('http://x/health'),env)).status,404)});
test('edge route verifies signature before storage; actual DO interface round trip',async()=>{let calls=0;const obj=new PolicyStore({storage:new Storage()},{OWNER_PUBLIC_JWK:JSON.stringify(jwk)});const env={OWNER_PUBLIC_JWK:JSON.stringify(jwk),POLICY_STORE:{idFromName:n=>n,get(){calls++;return obj}}};const post=body=>worker.fetch(new Request('https://x/v44/policy',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)}),env);assert.equal((await post({})).status,403);assert.equal(calls,0);const r=await post(req('read'));assert.equal(r.status,200);assert.equal((await r.json()).result.revision,0);assert.equal(calls,1)});
test('Bob separate reader: policy limit, metadata, no owner access or live order',async()=>{
 const s=new Storage();const bob=generateKeyPairSync('ec',{namedCurve:'prime256v1'}),bj=bob.publicKey.export({format:'jwk'});
 const send=(action,body)=>processRequest(s,req(action,body,{audience:'bob-v44-policy-consumer'},bob.privateKey),bj,now,true);
 assert.equal((await send('evaluate-simulation',{amount:100,mode:'simulation'})).allowed,true);
 assert.equal((await send('evaluate-simulation',{amount:101,mode:'simulation'})).allowed,false);
 assert.equal((await send('evaluate-simulation',{amount:1,mode:'live'})).allowed,false);
 await assert.rejects(send('apply',{}));
 await assert.rejects(processRequest(s,req('read',{}, {},bob.privateKey),jwk,now));
 const d=await run(s,'preview',{expectedRevision:0,policy:{...target,role:'read'}});
 await run(s,'apply',{draftId:d.draft.id,digest:d.digest});
 assert.equal((await send('evaluate-simulation',{amount:250,mode:'simulation'})).allowed,true);
 assert.equal((await send('metadata-policy',{})).allowed,false);
 assert.equal((await worker.fetch(new Request('https://x/v44/bob',{method:'POST',body:'{}'}),{})).status,503);
});
