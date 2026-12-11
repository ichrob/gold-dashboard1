import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {gzipSync,gunzipSync} from 'node:zlib';
import {readFileSync} from 'node:fs';
import hourly from './aurum_hourly.mjs';
const file=n=>readFileSync(new URL('./aurum_'+n+'.mjs',import.meta.url),'utf8');
const sha=b=>createHash('sha256').update(b).digest('hex');
const min=60000,H=60*min,T=Date.parse('2026-12-11T13:15:05Z');
const src='gold-candle-history/v1/d1-observations/', out='research/aurum-observed-pilot-1/';
const base='/accounts/mock/r2/buckets/bob-private-archive/objects';
function fixture(t,mutate=()=>{}){
  const m=new Map(),end=Math.floor(t/min)*min-2*min,start=end-460*min;
  let previous=null,after=[start,'',0,''];
  for(let i=0;i<450;i+=10){
    const rows=[];
    for(let j=i;j<i+10;j++){
      const openTime=start+(j+11)*min,x=2500+Math.sin(j/7);
      const payload=JSON.stringify({source:'biquote · XAU/USD Broker/MT5',instrument:'XAU/USD',
        openTime,open:x,close:x+.1,high:x+2,low:x-2,isOpen:false,providerIsOpen:false});
      rows.push({source_key:'biquote/1m',open_time:openTime,digest:sha(payload),payload,d1_first_seen_ms:openTime+min+1});
    }
    mutate(rows,i);
    const p=JSON.stringify({version:1,start,provenance:'d1-first-seen',previous,after,rows});
    const r=rows.at(-1);
    previous=sha(p);after=[r.d1_first_seen_ms,r.source_key,r.open_time,r.digest];
    m.set(src+previous+'.json.gz',gzipSync(p));
  }
  m.set(src+'head.json',JSON.stringify({version:1,start,tip:previous,after}));
  return m;
}
async function withService(fn){
  const orig=Date.now;
  let store=new Map(),meta=[],tick=T,archive=fixture(tick);
  const s={requests:10,put:0,late:0,meta,store,
    advance(t,change){tick=t;archive=fixture(t,change)},
    last(){return JSON.parse(gunzipSync(store.get(meta[0].key)))}
  };
  globalThis.accountId='mock';Date.now=()=>tick;
  globalThis.cloudflare={request:async({path,method,query,body})=>{
    if(path==='/graphql')return {data:{viewer:{accounts:[{ops:[{sum:{requests:s.requests}}],
      storage:[{dimensions:{bucketName:'bob-private-archive'},max:{payloadSize:1000,metadataSize:1}}]}]}}};
    if(path===base){
      assert.equal(query.prefix,out);return {success:true,result:structuredClone(meta.slice(0,3))};
    }
    assert.ok(path.startsWith(base+'/'));
    const key=path.slice(base.length+1);
    if(method==='GET')return archive.get(key)??store.get(key);
    assert.equal(method,'PUT');assert.ok(key.startsWith(out));assert.equal(store.has(key),false);
    store.set(key,body);s.put++;
    meta.unshift({key,size:body.length,last_modified:new Date(tick+s.late).toISOString(),storage_class:'Standard'});
    return {success:true};
  }};
  try{await fn(s)}finally{delete globalThis.cloudflare;delete globalThis.accountId;Date.now=orig}
}
test('bundled shadow and exit functions exactly match originals',()=>{
  const a=file('hourly');
  for(const [name,begin,end] of [['shadow','const VERSION','function sessionRecords'],['exit','MAX_HOLD=','function summarizePaired']]){
    const s=file(name);assert.ok(a.includes(s.slice(s.indexOf(begin),s.indexOf(end))));
  }
});
test('7 future targets, 52 paired alternatives, repeat, restore and mature exactly once',()=>withService(async s=>{
  const r=await hourly();
  assert.equal(r.forecast,7);assert.equal(r.start,Date.parse('2026-12-11T13:16:00Z'));
  assert.equal(r.input.minutes,61);assert.equal(r.action,'WAIT');assert.equal(r.productionEligible,false);
  assert.equal(r.replay.flatMap(a=>a[2]).reduce((a,b)=>a+b),52);
  for(const a of s.last().replay){
    assert.equal(a.arms.at(-1).net,0);assert.equal(a.exits.length,2);
    assert.ok(a.arms.every(x=>x.stress<=x.net));assert.equal(a.exits[0].policies.length,4);
  }
  assert.equal((await hourly()).status,'already_recorded');assert.equal(s.put,1);
  for(let i=1;i<=6;i++){
    s.advance(T+i*H);const n=await hourly();
    if(i===1)assert.deepEqual(n.cohort.map(c=>c.n),[1,1,1,1,0,0,0]);
    if(i===6){assert.equal(n.training,1);assert.equal(n.cohort.at(-1).n,1)}
    assert.equal((await hourly()).sha,n.sha);
  }
  assert.equal(s.put,7);
}));
test('no writes on quota, weekends or stale archive',()=>withService(async s=>{
  s.requests=699999;await assert.rejects(hourly(),/quota/);s.requests=1;
  s.advance(T+24*H);assert.equal((await hourly()).status,'closed');
  s.advance(T);Date.now=()=>T+20*min;await assert.rejects(hourly(),/stale/);assert.equal(s.put,0);
}));
test('gap does not produce a forecast',()=>withService(async s=>{
  s.advance(T,(r,i)=>{if(i===440)r.splice(1,1)});
  assert.equal((await hourly()).forecast,0);
}));
test('R2 checksum or duplicate hour blocks replay',()=>withService(async s=>{
  await hourly();s.meta.push(s.meta[0]);await assert.rejects(hourly(),/ambiguous/);
  s.meta.pop();s.store.get(s.meta[0].key)[3]^=1;
  await assert.rejects(hourly(),/integrity/);assert.equal(s.put,1);
}));
test('late server receipt counts as missing, never a correct forecast',()=>withService(async s=>{
  s.late=min;assert.equal((await hourly()).timely,false);s.late=0;s.advance(T+H);
  const r=await hourly();assert.ok(r.cohort.every(c=>c.missing===1&&c.n===0));
}));
test('fail closed on row digest mismatch',()=>withService(async s=>{
  s.advance(T,(r,i)=>{if(i===440)r[0].digest='b'.repeat(64)});
  await assert.rejects(hourly(),/row_proof/);assert.equal(s.put,0);
}));
test('07:59 Zurich decision excluded even with an 08:00 fill',()=>withService(async s=>{
  s.advance(T-H);
  const r=await hourly();assert.deepEqual(r.replay.at(-1),[300,'outside_session',0,0]);
}));
test('missing future minute is explicit and no future score is fabricated',()=>withService(async s=>{
  await hourly();
  s.advance(T+H,(rows,i)=>{const j=rows.findIndex(r=>r.open_time===T+55000);if(j>=0)rows.splice(j,1)});
  const r=await hourly();
  assert.deepEqual(r.cohort.map(c=>c.missing),[1,1,1,1,0,0,0]);
  assert.ok(r.cohort.every(c=>c.n===0));
}));

import {checkEarlyTargets} from './aurum_hourly_check.mjs';
test('second computation verifies early outcomes from original R2 pages and external storage time',()=>withService(async s=>{
 const x=await hourly(),bytes=s.store.get(s.meta[0].key);
 const a=fixture(T+10*min),head=JSON.parse(a.get(src+'head.json'));
 const v={bytes,expectedSha:x.sha,storedAt:T,head,loadPage:id=>a.get(src+id+'.json.gz'),asOf:T+10*min};
 const r=await checkEarlyTargets(v);
 assert.equal(r.status,'early_reference_only');
 assert.equal(r.independentAcceptance,false);
 assert.deepEqual(r.scores.map(z=>z.minutes),[1,5]);
 for(const bad of [{storedAt:x.start},{expectedSha:'f'.repeat(64)},{asOf:T},{loadPage:()=>new Uint8Array([0])}])
   assert.equal((await checkEarlyTargets({...v,...bad})).status,'blocked');
}));
test('analog forecast has no access to outcomes until 20 distinct earlier trading dates',()=>withService(async s=>{
 let count=0;
 // Synthetic calendar; skip weekends, identical state at each day boundary.
 for(let d=0;count<=20;d++){
  const t=T+d*24*H;
  if([0,6].includes(new Date(t).getUTCDay()))continue;
  s.advance(t);await hourly();
  const f=s.last().forecast;
  assert.equal(f.similarDays,count);
  assert.ok(f.paths.every(p=>count<20?p.analog===null:Number.isFinite(p.analog?.p)));
  if(count<20){
   s.advance(t+6*H);
   const r=await hourly();
   assert.equal(r.training,count+1);
   assert.equal(r.cohort[6].n,count+1);
  }
  count++;
 }
}));
test('timestamped strategy plan survives restore, scores only once and only after its target',()=>withService(async s=>{
 const r=await hourly(),first=s.last();
 assert.equal(first.observerRevision,3);
 assert.equal(r.adaptive.plans.length,4);
 assert.ok(r.adaptive.plans.every(([,choice])=>choice===12));
 assert.ok(!Object.keys(first.study.rows).length);
 const frozen=first.forecast.paths.find(p=>p.minutes===30);
 assert.equal(frozen.result,undefined);
 s.advance(T+H);const next=await hourly(),snap=s.last();
 const old=snap.pending.find(p=>p.start===first.forecast.start);
 const trial=old.paths.find(p=>p.minutes===30);
 assert.deepEqual(trial.plan,frozen.plan);
 assert.equal(trial.result.trial.comparisons.length,2);
 assert.equal(trial.result.trial.exitChecks.length,2);
 assert.equal(trial.result.trial.selected.entered,false);
 assert.equal(old.paths.find(p=>p.minutes===60).result,undefined);
 assert.equal(next.adaptive.trials,1);assert.equal(next.adaptive.weighted.length,0);
 assert.equal((await hourly()).adaptive.trials,1);assert.equal(s.put,2);
 assert.equal(s.last().prior,r.sha);
}));
test('late checkpoints neither train decisions nor report opportunity profits',()=>withService(async s=>{
 s.late=2*min;await hourly();s.late=0;s.advance(T+H);
 const n=await hourly();
 assert.equal(n.adaptive.missing,4);
 assert.deepEqual(n.adaptive.pairedBps,{});
 assert.equal(n.adaptive.trials,0);
 assert.equal(n.action,'WAIT');
}));
