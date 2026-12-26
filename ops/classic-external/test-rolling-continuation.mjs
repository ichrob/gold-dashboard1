import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync,writeFileSync} from 'node:fs';
import {rollingContinuation,patchLiveLedger,expectedBaseSha256} from './patch-rolling-continuation.mjs';
const minute=Date.UTC(2026,11,16,7),day=86400000;
const ids=["trend800nov","normal1000nov","ema3000nov","noema5000nov","trend1000dec","normal1000dec","early1000dec","early5m1000nov"],caps=[800,1000,3000,5000,1000,1000,1000,1000];
const fixture={campaign:"classic-model-price-20261210",version:"intrinsic-paper-v1",modelOnly:true,realOrders:false,startAt:minute-6*day,lastMinute:minute-60000,accounts:Object.fromEntries(ids.map((p,i)=>[p,{profile:p,initialCapital:caps[i],cash:caps[i],equity:caps[i],realized:0,fees:0,entries:0,exits:0,unknown:0,position:null,status:i<4?"waiting":"completed",endAt:i<4?minute+20*day:minute-day}]))};
const a=rollingContinuation(fixture,minute);
assert.equal(a.extensions.length,4);assert.ok(a.extensions.every(x=>x.endAt===minute+30*day));assert.equal(fixture.accounts[ids[4]].endAt,minute-day);
for(const p of ids){const {endAt:x,...s}=a.state.accounts[p],{endAt:y,...t}=fixture.accounts[p];assert.deepEqual(s,t);}
assert.equal(rollingContinuation(a.state,minute).extensions.length,0);
const b=structuredClone(a.state);b.lastMinute=minute+24*day-60000;assert.equal(rollingContinuation(b,minute+24*day).extensions.length,8);
const c=structuredClone(fixture);c.accounts[ids[4]].position={unresolved:true};assert.equal(rollingContinuation(c,minute).extensions.length,3);
for(const mutate of [s=>s.realOrders=true,s=>s.campaign="legacy",s=>s.accounts[ids[0]].initialCapital=4,s=>delete s.accounts[ids[0]],s=>s.lastMinute=minute,s=>s.accounts[ids[4]].endAt=null]){const f=structuredClone(fixture);mutate(f);assert.throws(()=>rollingContinuation(f,minute));}
assert.throws(()=>patchLiveLedger("not the live module"));
if(process.argv[2]){
 const source=readFileSync(process.argv[2],"utf8").trim();
 assert.equal(createHash("sha256").update(source).digest("hex"),expectedBaseSha256);
 const patched=patchLiveLedger(source);
 assert.ok(patched.includes("state:modelState"));assert.ok(patched.includes("deadlineExtensions:continuation.extensions"));assert.ok(patched.includes("plan.state.accounts[p].endAt===ends[p]"));
 assert.throws(()=>patchLiveLedger(patched));
 if(process.argv[3])writeFileSync(process.argv[3],patched);
}
console.log("rolling continuation policy and exact live-module patch checks passed");
