'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs');
const {createAuditReadPool}=require('./bob_audit_read_pool.js');
(async()=>{
 let requests=0,finish;
 const sample={status:'ok',lastCheckedAt:new Date(Date.now()-60000).toISOString(),
  items:[{isin:'DE000FG14AV8',direction:'LONG',state:'analysis-evidence-complete'}],incomplete:0};
 const env={BobSession:{expired:()=>false},
  fetch:(path,options)=>{
   requests++;
   assert.equal(path,'/api/degiro/audit');
   assert.equal(options.credentials,'same-origin');
   assert.equal(options.cache,'no-store');
   assert(options.signal);
   return new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>sample});});
  }};
 const pool=createAuditReadPool(env,{cacheMs:3000,retryMs:0});
 const r1=pool.read(),r2=pool.read();
 assert.equal(requests,1,'Two views must share one in-flight GET');
 finish();
 const [a,b]=await Promise.all([r1,r2]);
 assert.equal(a.lastCheckedAt,sample.lastCheckedAt,'Original source time unchanged');
 assert.equal(b.lastCheckedAt,sample.lastCheckedAt);
 assert.deepEqual(env.BobProductAuditReport,sample,'Every successful read publishes the verified shared report');
 assert.equal(pool.state().phase,'ready');
 assert.notStrictEqual(a,b);
 a.items[0].isin='CORRUPTED';
 assert.equal(b.items[0].isin,sample.items[0].isin,'Consumers must not mutate shared cache');
 const cached=await pool.read();
 assert.equal(requests,1,'Near-simultaneous reads do not request another GET');
 assert.equal(cached.items[0].isin,sample.items[0].isin);
 const force=pool.read({force:true});assert.equal(requests,2);finish();
 const f=await force;assert.equal(f.lastCheckedAt,sample.lastCheckedAt);
 assert.equal(pool.diagnostics().network,2);
 assert.equal(pool.diagnostics().shared,1);
 assert.equal(pool.diagnostics().cached,1);
 assert.equal(pool.diagnostics().readOnly,true);
 assert.equal(pool.diagnostics().tradeable,false);
 assert(!('items' in pool.diagnostics()),'No private ISINs in diagnostic counters');
 let rejectRequest;
 env.fetch=()=>{requests++;return Promise.resolve({ok:false,status:503})};
 pool.clear();
 await assert.rejects(pool.read({force:true}),/503/);
 assert.equal(pool.diagnostics().cacheAgeMs,null,'Do not hide source failure behind green cache');
 assert.equal(env.BobProductAuditReport,null,'No actionable data after failure');
 assert.equal(pool.state().error,'Prüfbericht HTTP 503');
 assert.equal(pool.state().lastReport.count,1,'Only historical summary, not prices or approvals, remains');
 env.fetch=()=>{requests++;return Promise.resolve({ok:true,json:async()=>({
   status:'ok',lastCheckedAt:new Date(Date.now()+10000).toISOString(),items:[]})})};
 await assert.rejects(pool.read({force:true}),/Originalzeit/,'Future timestamp must fail closed');
 env.BobSession.expired=()=>true;
 await assert.rejects(pool.read(),/Anmeldung/);
 assert.equal(requests,4,'Expired session must never fetch');
 // Multiple views cannot immediately hammer the upstream during an outage.
 let attempts=0;
 const coolingContext={fetch:async()=>{attempts++;return {ok:false,status:503};}};
 const cooling=createAuditReadPool(coolingContext,{retryMs:15000});
 await assert.rejects(cooling.read(),/503/);
 await assert.rejects(cooling.read({force:true}),/503/);
 assert.equal(attempts,1);
 assert.equal(cooling.state().phase,'failed');
 assert(cooling.state().retryAt>Date.now());
 // One view's callback throwing must not revoke a successful report.
 const recoveringContext={fetch:async()=>({ok:true,json:async()=>sample})};
 const recovering=createAuditReadPool(recoveringContext,{retryMs:0});
 recovering.subscribe(()=>{throw Error('synthetic view failure');});
 await recovering.read();
 assert.deepEqual(recoveringContext.BobProductAuditReport,sample);
 assert.equal(recovering.state().phase,'ready');
 // Real HTTP 200 may still be a login page, truncated JSON, or bad schema.
 const invalid={BobSession:{expired:()=>false},fetch:async()=>({
   ok:true,status:200,headers:{get:()=> 'application/json'},json:async()=>{throw SyntaxError('private payload fragment');}
 })};
 const classified=createAuditReadPool(invalid,{retryMs:0});
 await assert.rejects(classified.read(),/Antwort ungültig/);
 assert.equal(classified.state().error,'Prüfbericht-Antwort ungültig');
 assert(!classified.state().error.includes('private payload'));
 invalid.fetch=async()=>({ok:true,status:200,json:async()=>({status:'ok',items:[]})});
 await assert.rejects(classified.read(),/Datenformat/);
 invalid.fetch=async()=>({ok:true,status:200,redirected:true,url:'https://bob.test/login',json:async()=>sample});
 await assert.rejects(classified.read(),/Anmeldung/);
 assert.equal(classified.state().phase,'auth');
 invalid.fetch=async()=>({ok:true,status:200,headers:{get:()=> 'text/html'},json:async()=>sample});
 await assert.rejects(classified.read(),/Antwort ungültig/);
 invalid.fetch=async()=>{throw Error('network failure');};
 await assert.rejects(classified.read(),/Netzwerkverbindung/);
 const timing={fetch:(_path,{signal})=>new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(Error('aborted'))))};
 const timed=createAuditReadPool(timing,{timeoutMs:100,retryMs:0});
 await assert.rejects(timed.read(),/Zeitlimit/);
 assert.equal(timed.state().error,'Zeitlimit beim Berichtabruf');
 assert.equal(timing.BobProductAuditReport,null);
 invalid.fetch=async()=>({ok:true,status:200,headers:{get:()=> 'application/json; charset=utf-8'},json:async()=>sample});
 await classified.read();
 assert.equal(classified.state().phase,'ready');
 assert.equal(invalid.BobProductAuditReport.lastCheckedAt,sample.lastCheckedAt);
 // Assert the default browser budget leaves margin after the bounded shared relay.
 const originalTimer=global.setTimeout;
 let browserDeadline;
 try {
  global.setTimeout=(fn,delay)=>{browserDeadline=delay;return originalTimer(fn,delay);};
  const deadlinePool=createAuditReadPool({fetch:async()=>({ok:true,json:async()=>sample})});
  await deadlinePool.read();
 } finally {global.setTimeout=originalTimer;}
 assert.equal(browserDeadline,35000);
 const server=fs.readFileSync('server.py','utf8');
 const all=fs.readFileSync('degiro_all_products.js','utf8');
 const overview=fs.readFileSync('bob_unified_workspace.js','utf8');
 const panel=fs.readFileSync('degiro_product_audit_panel.py','utf8');
 assert(server.includes('BOB_AUDIT_READ_POOL_JS'));
 assert(server.includes('"/bob_audit_read_pool.js"'));
 assert(server.indexOf('src="/bob_audit_read_pool.js"')>server.indexOf('src="/product_evidence_contract.js"'));
 assert(server.indexOf('src="/bob_audit_read_pool.js"')<server.indexOf('src="/degiro_all_products.js"'));
 for(const source of [all,overview,panel])assert(source.includes('BobProductAuditReadPool?.read'),
  'All three views should use the shared read-only audit pool');
 console.log('Audit read pool: 3 views, 1 shared request, original times, clone isolation, rejected errors, expired session passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
