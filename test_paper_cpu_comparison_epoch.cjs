const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {webcrypto, createHash} = require('node:crypto');
const {TextEncoder} = require('node:util');

const source = fs.readFileSync('ops/paper-shadow/checkpoint.mjs','utf8')
  .replace('import { WorkerEntrypoint } from "cloudflare:workers";','const WorkerEntrypoint = MockEntrypoint;')
  .replace('export default class','globalThis.Worker = class');
const sha = s => createHash('sha256').update(s).digest('hex');
const versions = {'confirmed-scenario':'confirmed-scenario-shadow-v1',
  'independent-intraday':'independent-intraday-paper-20261123-v1'};
const epoch = 'cpu-2386-v1';
const revision = '4e31498ff8c01aebe7ec49e26bba6d8c6f6d0fad';
const modelVersionId = '11111111-2222-4333-8444-555555555555';
const base = 1796198400000;
let wall = base+45000;
const ctx = {MockEntrypoint:class {constructor(env){this.env=env;}},
  crypto:webcrypto, TextEncoder, Headers, Date:{now:()=>wall}};
vm.runInNewContext(source, ctx);

function fixture() {
  const store = new Map(), anchors = {}, legacy = new Map();
  let sequence = 0, modelCalls = 0, writes = 0, claims = 0;
  const state = (family, checkedAt) => ({version:versions[family],checkedAt,
    startedAt:base-3000000, syntheticBalance:1234,realOrders:false});
  for (const family of Object.keys(versions)) {
    const stateJson = JSON.stringify(state(family,base-600000));
    const body = JSON.stringify({stateJson,checkedAt:base-600000,nextDigest:sha(stateJson)});
    const key = 'simulation-shadow/v1/'+family+'.json';
    store.set(key,{body,etag:'legacy-'+family});
    legacy.set(key,body);
    anchors[family] = {checkedAt:base-600000,nextDigest:sha(stateJson)};
  }
  const compute={async fetch(url,{body,headers,redirect}) {
    assert.equal(url,"https://model.internal/transition");
    assert.equal(redirect,"manual");
    modelCalls++;
    assert.equal(headers["X-Bob-Model-Version"],modelVersionId);
    const envelope=JSON.parse(body), packet=JSON.parse(envelope.snapshot);
    const predecessor=envelope.saved===undefined?packet.state:JSON.parse(envelope.saved);
    assert.equal(sha(JSON.stringify(predecessor)),packet.expectedStateDigest);
    const stateJson=JSON.stringify({...predecessor,checkedAt:packet.now});
    return {ok:true,headers:new Headers({"X-Bob-Model-Version":modelVersionId,
      "X-Bob-Shadow-Compute":"sqlite-do-v1"}),json:async()=>({stateJson,nextStateDigest:sha(stateJson),realOrders:false})};
  }};
  const env = {
    SHADOW_MODEL_VERSION:modelVersionId,
    SHADOW_MODEL_COMPUTE:{idFromName(name){assert.equal(name,"shadow-model-compute-v1");return name;},
      get(name){assert.equal(name,"shadow-model-compute-v1");return compute;}},
    MODEL:{async fetch(){throw Error("legacy Python HTTP worker must never be called");}},
    PAPER_CPU_COMPARE_EPOCH:JSON.stringify({epoch,revision,modelVersionId,issuedAt:base-1000,
      expiresAt:base+60000,anchors}),
    CHECKPOINTS:{
      async get(key) {
        const v=store.get(key);
        return v && {etag:v.etag,json:async()=>JSON.parse(v.body)};
      },
      async put(key,body,{onlyIf}) {
        const v=store.get(key);
        const createOnly = onlyIf instanceof Headers ? onlyIf.get('If-None-Match')==='*' : onlyIf.etagDoesNotMatch==='*';
        if (key.includes('/claims/')) assert.equal(onlyIf.get('If-None-Match'), '*');
        if (createOnly ? !!v : v?.etag!==onlyIf.etagMatches) return null;
        store.set(key,{body,etag:'write-'+(++sequence)});
        if (key.includes('/claims/')) claims++;
        else writes++;
        return {etag:'write-'+sequence};
      }
    }
  };
  const packet=(family,previousAt,now)=>{
    const old=state(family,previousAt);
    const raw=JSON.stringify({state:old,now,expectedStateDigest:sha(JSON.stringify(old))});
    const expected=sha(JSON.stringify({...old,checkedAt:now}));
    return [family,raw,expected];
  };
  return {env,compute,store,anchors,packet,legacy,calls:()=>modelCalls,writes:()=>writes,claims:()=>claims,
    worker:()=>new ctx.Worker(env)};
}

(async()=>{
  for (const family of Object.keys(versions)) {
    const f=fixture();
    const first=f.packet(family,base-30000,base);
    const second=f.packet(family,base,base+30000);
    const third=f.packet(family,base+30000,base+45000);
    const legacyKey='simulation-shadow/v1/'+family+'.json';
    const epochKey='simulation-shadow/comparison/'+epoch+'/'+family+'.json';
    const legacyBefore=f.store.get(legacyKey).body;
    // Default/legacy chain still refuses a non-contiguous predecessor.
    const config=f.env.PAPER_CPU_COMPARE_EPOCH;
    delete f.env.PAPER_CPU_COMPARE_EPOCH;
    await assert.rejects(f.worker().compare(...first),/checkpoint gap/);
    assert.equal(f.calls(),0);
    f.env.PAPER_CPU_COMPARE_EPOCH=config;
    // Reject old anchor and altered seed digest; no new checkpoint.
    await assert.rejects(f.worker().compare(...f.packet(family,base-600000,base)),/invalid epoch observation/);
    const bad=JSON.parse(config);
    bad.anchors[family].nextDigest='0'.repeat(64);
    f.env.PAPER_CPU_COMPARE_EPOCH=JSON.stringify(bad);
    await assert.rejects(f.worker().compare(...first),/legacy anchor mismatch/);
    assert.equal(f.calls(),0);
    f.env.PAPER_CPU_COMPARE_EPOCH=config;
    assert.equal((await f.worker().compare(...first)).status,'matched');
    assert.equal((await f.worker().compare(...first)).status,'replayed');
    assert.equal(f.calls(),1);
    assert.equal(f.writes(),1);
    await assert.rejects(f.worker().compare(...f.packet(family,base+1000,base+30000)),/epoch checkpoint gap/);
    assert.equal(f.calls(),1);
    // Independent worker instance reads the saved R2 predecessor.
    assert.equal((await f.worker().compare(...second)).status,'matched');
    assert.equal((await f.worker().compare(...second)).status,'replayed');
    await assert.rejects(f.worker().compare(...third),/epoch budget exhausted/);
    assert.equal(f.calls(),2);
    assert.equal(f.writes(),2);
    const cp=JSON.parse(f.store.get(epochKey).body);
    assert.equal(cp.comparisonOnly,true);
    assert.equal(cp.measurementGap,true);
    assert.equal(cp.realOrders,false);
    assert.equal(cp.matched,2);
    assert.equal(cp.modelVersionId,modelVersionId);
    assert.equal(f.claims(),2);
    assert.equal(cp.seedCheckedAt,base-30000);
    assert.equal(cp.seedDigest,JSON.parse(first[1]).expectedStateDigest);
    assert.equal(cp.legacyDigest,f.anchors[family].nextDigest);
    assert.equal(cp.nextDigest,second[2]);
    assert.equal(sha(cp.stateJson),second[2]);
    assert.equal(f.store.get(legacyKey).body,legacyBefore);
    // Same fixed epoch cannot be reset by moving the time window.
    const expired=JSON.parse(config);
    expired.expiresAt=base;
    f.env.PAPER_CPU_COMPARE_EPOCH=JSON.stringify(expired);
    await assert.rejects(f.worker().compare(...third),/invalid comparison epoch/);
    assert.equal(f.writes(),2);
  }
  // Direct binding is mandatory. No old HTTP service fallback, no burned
  // claims or checkpoint writes, even when the old service exists.
  const noBinding=fixture();
  delete noBinding.env.SHADOW_MODEL_COMPUTE;
  await assert.rejects(noBinding.worker().compare(...noBinding.packet('confirmed-scenario',base-30000,base)),/private shadow compute unavailable/);
  assert.equal(noBinding.claims(),0);assert.equal(noBinding.calls(),0);assert.equal(noBinding.writes(),0);
  const legacyDirect=fixture();
  delete legacyDirect.env.PAPER_CPU_COMPARE_EPOCH;
  const legacyPacket=legacyDirect.packet('confirmed-scenario',base-600000,base);
  const oldPin=legacyDirect.env.SHADOW_MODEL_VERSION;
  delete legacyDirect.env.SHADOW_MODEL_VERSION;
  await assert.rejects(legacyDirect.worker().compare(...legacyPacket),/private shadow compute unavailable/);
  assert.equal(legacyDirect.calls(),0);assert.equal(legacyDirect.writes(),0);
  legacyDirect.env.SHADOW_MODEL_VERSION=oldPin;
  assert.equal((await legacyDirect.worker().compare(...legacyPacket)).status,'matched');
  assert.equal((await legacyDirect.worker().compare(...legacyPacket)).status,'replayed');
  assert.equal(legacyDirect.calls(),1);assert.equal(legacyDirect.writes(),1);
  const badCompute=fixture(), oldCompute=badCompute.compute.fetch;
  badCompute.compute.fetch=async(...args)=>{const r=await oldCompute(...args);
    r.headers.delete("X-Bob-Shadow-Compute");return r;};
  await assert.rejects(badCompute.worker().compare(...badCompute.packet('confirmed-scenario',base-30000,base)),/epoch model version mismatch/);
  assert.equal(badCompute.claims(),1);assert.equal(badCompute.writes(),0);
  // Missing runtime pin is rejected before claims; a wrong response version
  // cannot commit a result and never releases its already-burned slot.
  const unpinned=fixture();
  const missing=JSON.parse(unpinned.env.PAPER_CPU_COMPARE_EPOCH);
  delete missing.modelVersionId;
  unpinned.env.PAPER_CPU_COMPARE_EPOCH=JSON.stringify(missing);
  const pinPacket=unpinned.packet("confirmed-scenario",base-30000,base);
  await assert.rejects(unpinned.worker().compare(...pinPacket),/invalid comparison epoch/);
  assert.equal(unpinned.claims(),0);
  const wrong=fixture();
  const invoke=wrong.compute.fetch;
  wrong.compute.fetch=async(...args)=>{const r=await invoke(...args);return {...r,headers:new Headers({"X-Bob-Model-Version":"wrong"})};};
  await assert.rejects(wrong.worker().compare(...pinPacket),/epoch model version mismatch/);
  assert.equal(wrong.writes(),0);
  assert.equal(wrong.claims(),1);
  await assert.rejects(wrong.worker().compare(...pinPacket),/already reserved/);
  assert.equal(wrong.calls(),1);
  const swapped=fixture();
  await swapped.worker().compare(...pinPacket);
  const changed=JSON.parse(swapped.env.PAPER_CPU_COMPARE_EPOCH);
  changed.modelVersionId="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
  swapped.env.PAPER_CPU_COMPARE_EPOCH=JSON.stringify(changed);
  await assert.rejects(swapped.worker().compare(...swapped.packet("confirmed-scenario",base,base+30000)),/epoch checkpoint integrity/);
  assert.equal(swapped.calls(),1);
  // An authenticated but future-dated observation must not burn a claim.
  const clock=fixture();
  const future=clock.packet('confirmed-scenario',base+30000,base+45001);
  await assert.rejects(clock.worker().compare(...future),/invalid epoch observation/);
  assert.equal(clock.claims(),0);
  assert.equal(clock.calls(),0);
  // A measurement window predating the original candidate integration is invalid.
  const historical=fixture();
  const earlier=JSON.parse(historical.env.PAPER_CPU_COMPARE_EPOCH);
  const integrated=1796156486000;
  earlier.issuedAt=integrated-2000; earlier.expiresAt=integrated+1000;
  historical.env.PAPER_CPU_COMPARE_EPOCH=JSON.stringify(earlier);
  wall=integrated;
  try {
    await assert.rejects(historical.worker().compare(...historical.packet('confirmed-scenario',integrated-1000,integrated)),/invalid comparison epoch/);
    assert.equal(historical.claims(),0);
    assert.equal(historical.calls(),0);
  } finally {wall=base+45000;}
  const f=fixture();
  const family='confirmed-scenario';
  const first=f.packet(family,base-30000,base);
  // Explicitly hold the winning invocation in flight so the competing
  // sender cannot see an already committed result and simply replay it.
  async function race(packet) {
    const original=f.compute.fetch;
    let entered,release;
    const ready=new Promise(resolve=>{entered=resolve;});
    const hold=new Promise(resolve=>{release=resolve;});
    f.compute.fetch=async(...args)=>{entered();await hold;return original(...args);};
    const winner=f.worker().compare(...packet);
    try {
      await Promise.race([ready,winner.then(()=>{throw new Error('missing invocation barrier');})]);
      await assert.rejects(f.worker().compare(...packet),/already reserved/);
    } finally {release();f.compute.fetch=original;}
    assert.equal((await winner).status,'matched');
  }
  await race(first);
  assert.equal(f.writes(),1);
  assert.equal(f.calls(),1);
  assert.equal(f.claims(),1);
  const second=f.packet(family,base,base+30000);
  await race(second);
  assert.equal(f.calls(),2);
  assert.equal(f.claims(),2);
  assert.equal(f.writes(),2);
  const key='simulation-shadow/comparison/'+epoch+'/'+family+'.json';
  const old=f.store.get(key);
  const cp=JSON.parse(old.body);
  cp.stateJson+=' ';
  f.store.set(key,{...old,body:JSON.stringify(cp)});
  const calls=f.calls();
  await assert.rejects(f.worker().compare(...f.packet(family,base,base+30000)),/epoch checkpoint integrity/);
  assert.equal(f.calls(),calls);
  const other=fixture();
  const original=other.compute.fetch;
  other.compute.fetch=async(...args)=>{
    const r=await original(...args);
    const out=await r.json();
    out.stateJson+=' ';
    return {ok:true,headers:r.headers,json:async()=>out};
  };
  await assert.rejects(other.worker().compare(...first),/epoch result mismatch/);
  assert.equal(other.writes(),0);
  assert.equal(other.claims(),1);
  await assert.rejects(other.worker().compare(...first),/already reserved/);
  assert.equal(other.calls(),1);
  // A failure after one successful comparison cannot consume more Python
  // invocations on retry/restart, and the accepted checkpoint stays intact.
  const failed=fixture();
  await failed.worker().compare(...first);
  const accepted=failed.store.get(key).body;
  let failedCalls=0;
  failed.compute.fetch=async()=>{failedCalls++;throw new Error('lost acknowledgement');};
  await assert.rejects(failed.worker().compare(...second),/lost acknowledgement/);
  await assert.rejects(failed.worker().compare(...second),/already reserved/);
  assert.equal(failedCalls,1);
  assert.equal(failed.claims(),2);
  assert.equal(failed.writes(),1);
  assert.equal(failed.store.get(key).body,accepted);
  assert.equal((await failed.worker().compare(...first)).status,'replayed');
  // If reservation consumes the rest of the wall-clock window, no model
  // call is made. No recovery/reset of a burned slot is permitted.
  const expiry=fixture();
  const put=expiry.env.CHECKPOINTS.put.bind(expiry.env.CHECKPOINTS);
  expiry.env.CHECKPOINTS.put=async(...args)=>{
    const out=await put(...args);
    if(args[0].includes('/claims/'))wall=base+60000;
    return out;
  };
  try {
    await assert.rejects(expiry.worker().compare(...first),/epoch expired/);
    assert.equal(expiry.calls(),0);
    assert.equal(expiry.claims(),1);
    assert.equal(expiry.writes(),0);
  } finally {wall=base+45000;}
  await assert.rejects(expiry.worker().compare(...first),/already reserved/);
  assert.equal(expiry.calls(),0);
  console.log('BOB_PAPER_CPU_EPOCH_TEST two_families=true legacy_preserved=true restart_replay=true gap_rejected=true budget=2 preinvoke_claim=true future_clock_blocked=true revision_clock_blocked=true failure_retry_blocked=true cas=true integrity=true mock_provider=true');
})().catch(e=>{console.error(e);process.exitCode=1;});
