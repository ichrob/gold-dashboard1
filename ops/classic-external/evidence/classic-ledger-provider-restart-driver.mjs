import {DurableObject,WorkflowEntrypoint} from 'cloudflare:workers';
import {classicProfiles,openClassicCampaign,commitClassicSlot,readClassicScheduledReceipt} from './cloudflare-ledger.mjs';

// This existing test worker has only its LOCAL disposable test namespace.
// Never a production ledger class, source/provider binding, or scheduled event.
const INSTANCE='classic-ledger-atomic-fixture-20261210-a';
const OBJECT='synthetic-only-ledger-object-'+INSTANCE;
const origin='https://synthetic-ledger-proof.internal';
const campaign='classic-cloudflare-20261209'; // Original contract, synthetic isolated object.
const capitals=[800,1000,3000,5000,1000,1000,1000,1000];
const markerKey='test-only-owner-mark:'+INSTANCE;
const base={synthetic:true,actualMarketData:false,financialWriterCreated:false,bookedRealAccounts:false,realOrders:false};
const first={campaign,scheduledTime:3000000,slot:100,previousSlot:null,inputSha:'a'.repeat(64)};
const alternate={...first,slot:101,inputSha:'b'.repeat(64),previousSlot:100};
const second={campaign,scheduledTime:3060000,slot:102,previousSlot:100,inputSha:'c'.repeat(64)};
const check=(x,reason)=>{if(!x)throw Error(reason);};
const sha=async value=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
  new TextEncoder().encode(JSON.stringify(value)))),x=>x.toString(16).padStart(2,'0')).join('');
const userTables=sql=>sql.exec("SELECT name FROM sqlite_schema WHERE type='table'").toArray().filter(t=>!t.name.startsWith('_cf_')&&!t.name.startsWith('sqlite_'));
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
function state(storage){
 const sql=storage.sql;
 return {cash:classicProfiles.map(p=>JSON.parse(sql.exec('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').one().payload).cash),
  equity:classicProfiles.map(p=>JSON.parse(sql.exec('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').one().payload).equity),
  receipts:sql.exec('SELECT count(*) AS n FROM receipts').one().n,
  scheduleReceipts:sql.exec('SELECT count(*) AS n FROM classic_schedule_receipts').one().n};
}
function expectedState(x,n){return x.receipts===n&&x.scheduleReceipts===n&&same(x.cash,capitals.map(c=>c-n))&&same(x.equity,capitals.map(c=>c-n));}
function mutateFixture(storage,event,opts={}){
 let calls=0;
 const result=commitClassicSlot(storage,event,(exec,p,ctl)=>{
  calls++;
  exec('UPDATE bob_paper_'+p+'_control SET payload=? WHERE id=1',JSON.stringify({...ctl,cash:ctl.cash-1,equity:ctl.equity-1}));
  if(opts.failLast&&p===classicProfiles.at(-1))throw Error('synthetic-last-profile-failure');
 },()=>!opts.expire);
 return {result,calls};
}
const response=body=>Response.json({...base,...body},{headers:{'Cache-Control':'private, no-store'}});
export default {async fetch(){return new Response(null,{status:404});}};

export class ClassicModel extends DurableObject {
 constructor(ctx,env){super(ctx,env);this.nonce=crypto.randomUUID();}
 async fetch(req){
  const u=new URL(req.url);
  // Runtime identity fence: no other named object can use these fixtures/cleanup.
  if(req.method!=='POST'||u.origin!==origin||u.search||
     this.ctx.id.toString()!==this.env.CLASSIC_COMPUTE.idFromName(OBJECT).toString())return new Response(null,{status:404});
  const text=await req.text();if(text!==INSTANCE)return new Response(null,{status:403});
  const storage=this.ctx.storage, sql=storage.sql;
  const marker=await storage.get(markerKey);
  if(u.pathname==='/exercise'){
   if(marker!==undefined||userTables(sql).length!==0)return response({status:'blocked',reason:'nonempty-fixture-object'});
   await storage.put(markerKey,{instance:INSTANCE,synthetic:true,phase:'owned'});
   try{
    const deadlines=Object.fromEntries(classicProfiles.map(p=>[p,6000000]));
    check(openClassicCampaign(storage,campaign,3000000,deadlines).status==='opened','open');
    check(expectedState(state(storage),0),'opening-control');
    const a=mutateFixture(storage,first);
    check(a.result.status==='booked'&&a.calls===8,'first-atomic-eight');
    const b=mutateFixture(storage,alternate);
    check(b.result.status==='duplicate'&&b.result.slot===100&&b.calls===0&&same(a.result.accounts,b.result.accounts),'other-subslot-duplicate');
    const before=state(storage);check(expectedState(before,1),'first-state');
    for(const test of [{opts:{failLast:true},reason:'synthetic-last-profile-failure'},{opts:{expire:true},reason:'expired before commit'}]){
      let failed=false;try{mutateFixture(storage,second,test.opts);}catch(e){failed=e.message===test.reason;}
      check(failed&&same(state(storage),before),'transaction-rollback');
    }
    let stale=false;try{mutateFixture(storage,{...second,previousSlot:99});}catch(e){stale=e.message==='stale predecessor';}
    check(stale&&same(state(storage),before),'stale-predecessor');
    const stateSha=await sha(before);
    await storage.put(markerKey,{instance:INSTANCE,synthetic:true,phase:'first-committed',nonce:this.nonce,stateSha});
    await storage.sync();
    return response({status:'first-confirmed',nonce:this.nonce,accountCount:8,receiptCount:1,scheduleReceiptCount:1,
      otherMinuteSubslotBlocked:true,lastAccountRollback:true,expiryRollback:true,stalePredecessorBlocked:true,stateSha,
      databaseBytes:Number.isSafeInteger(sql.databaseSize)?sql.databaseSize:null});
   }catch(e){return response({status:'blocked',reason:['open','opening-control','first-atomic-eight','other-subslot-duplicate','first-state','transaction-rollback','stale-predecessor'].includes(e.message)?e.message:'fixture-exercise'});}
  }
  // Caller, object identity and test ownership must all match; no other storage may be cleared.
  if(!marker||marker.instance!==INSTANCE||marker.synthetic!==true)return response({status:'blocked',reason:'missing-test-owner'});
  if(u.pathname==='/restart'){
   if(marker.phase!=='first-committed'||marker.nonce!==this.nonce)return response({status:'blocked',reason:'restart-precondition'});
   await storage.put(markerKey,{...marker,phase:'restart-requested'});
   await storage.sync();
   // Cloudflare's documented reset mechanism; only for this disposable object.
   this.ctx.abort('BOB_SYNTHETIC_LEDGER_RESTART_EXPECTED',{retryAlarm:false});
  }
  if(u.pathname==='/verify'){
   try{
    check(marker.phase==='restart-requested'&&marker.nonce!==this.nonce,'fresh-instance');
    const before=state(storage);check(expectedState(before,1)&&await sha(before)===marker.stateSha,'restored-state');
    const existing=readClassicScheduledReceipt(storage,first.scheduledTime);
    check(existing?.status==='duplicate'&&existing.slot===100,'persisted-minute-receipt');
    const d=mutateFixture(storage,alternate);check(d.result.status==='duplicate'&&d.calls===0&&same(state(storage),before),'restart-retry');
    const a=mutateFixture(storage,second);check(a.result.status==='booked'&&a.calls===8,'continuation');
    const after=state(storage);check(expectedState(after,2),'continued-state');
    const stateSha=await sha(after);await storage.sync();
    return response({status:'restart-confirmed',nonce:this.nonce,priorNonce:marker.nonce,instanceChanged:true,
      accountCount:8,receiptCount:2,scheduleReceiptCount:2,priorStateSha:marker.stateSha,stateSha,
      persistedReceiptVerified:true,retryAfterRestartBlocked:true,continuationVerified:true,
      databaseBytes:Number.isSafeInteger(sql.databaseSize)?sql.databaseSize:null});
   }catch(e){return response({status:'blocked',reason:['fresh-instance','restored-state','persisted-minute-receipt','restart-retry','continuation','continued-state'].includes(e.message)?e.message:'fixture-verify'});}
  }
  if(u.pathname==='/cleanup'){
   await storage.deleteAll();await storage.sync();
   return response({status:userTables(sql).length===0&&(await storage.get(markerKey))===undefined?'cleaned':'cleanup-not-confirmed',
      remainingTestTables:userTables(sql).length});
  }
  return new Response(null,{status:404});
 }
}

export class ClassicCapacityProbe extends WorkflowEntrypoint {
 async run(e,step){
  let p;try{p=typeof e.payload==='string'?JSON.parse(e.payload):e.payload;}catch{return {...base,status:'rejected'};}
  if(e.instanceId!==INSTANCE||p?.probe!==INSTANCE||p?.synthetic!==true||Object.keys(p).length!==2)return {...base,status:'rejected'};
  return await step.do('isolated-ledger-atomic-restart',{retries:{limit:0,delay:'1 second',backoff:'constant'},timeout:'45 seconds'},async()=>{
   const ns=this.env.CLASSIC_COMPUTE;
   const call=route=>ns.get(ns.idFromName(OBJECT)).fetch(origin+route,{method:'POST',body:INSTANCE,redirect:'manual'});
   let firstResult,secondResult,cleanup,resetTransport,reason;
   try{
    const a=await call('/exercise');firstResult=await a.json();check(a.ok&&firstResult.status==='first-confirmed','first-stage');
    try{const r=await call('/restart');resetTransport=r.status;check(!r.ok,'reset-must-interrupt');}
    catch(e){if(e.message==='reset-must-interrupt')throw e;resetTransport='expected-interruption';}
    const b=await call('/verify');secondResult=await b.json();
    check(b.ok&&secondResult.status==='restart-confirmed'&&secondResult.priorNonce===firstResult.nonce&&secondResult.nonce!==firstResult.nonce,'restart-stage');
   }catch(e){reason=['first-stage','reset-must-interrupt','restart-stage'].includes(e.message)?e.message:'provider-fixture-error';}
   try{const c=await call('/cleanup');cleanup=await c.json();}catch{cleanup={status:'cleanup-readback-failed'};}
   return {...base,status:!reason&&cleanup?.status==='cleaned'?'matched-and-cleaned':'blocked',reason,
    driverVersion:this.env.CF_VERSION_METADATA?.id,first:firstResult,resetTransport,second:secondResult,cleanup};
  });
 }
}
