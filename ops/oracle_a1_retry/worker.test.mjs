import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import worker, {validate,run,retryToken,verifyPlan,diagnose,planOnly,planQuotaReadOnly} from './worker.js';
const keys=await webcrypto.subtle.generateKey({name:'RSASSA-PKCS1-v1_5',modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:'SHA-256'},true,['sign','verify']);
const der=new Uint8Array(await webcrypto.subtle.exportKey('pkcs8',keys.privateKey));
const pem='-----BEGIN PRIVATE KEY-----\n'+Buffer.from(der).toString('base64')+'\n-----END PRIVATE KEY-----';
const e={ENABLED:'true',ALLOW_APPLY:'true',PLAN_VERIFIED_ALWAYS_FREE:'true',OCI_TENANCY_OCID:'ocid1.tenancy.oc1..test',OCI_USER_OCID:'ocid1.user.oc1..test',OCI_API_FINGERPRINT:'00:00:00:00:00:00:00:00:00:00:00:00:00:00:00:00',OCI_PRIVATE_KEY_PEM:pem,OCI_STACK_OCID:'ocid1.ormstack.oc1..test',OCI_PLAN_JOB_OCID:'ocid1.ormjob.oc1..plan'};
assert.equal(validate({}).status,'disabled');
assert.equal(validate({...e,OCI_PRIVATE_KEY_PEM:''}).status,'configuration_required');
const failed={id:'ocid1.ormjob.oc1..last',operation:'APPLY',lifecycleState:'FAILED',timeCreated:new Date(Date.now()-7200000).toISOString(),timeFinished:new Date(Date.now()-3600000).toISOString()};
let writes=0, tokens=[];
const networkState={version:4,resources:[
  {mode:'managed',type:'oci_core_vcn',name:'bob',instances:[{attributes:{id:'vcn',compartment_id:'ocid1.compartment.oc1..bobtest'}}]},
  {mode:'managed',type:'oci_core_subnet',name:'test',instances:[{attributes:{id:'subnet',vcn_id:'vcn',compartment_id:'ocid1.compartment.oc1..bobtest',prohibit_public_ip_on_vnic:true}}]},
  {mode:'managed',type:'oci_core_security_list',name:'isolated',instances:[{attributes:{id:'acl',vcn_id:'vcn',ingress_security_rules:[],egress_security_rules:[]}}]}
]};
const goodPlan={resource_changes:[{
  address:'oci_core_instance.bob',mode:'managed',type:'oci_core_instance',
  change:{actions:['create'],after:{
    display_name:'bob-ocr-zurich',compartment_id:'ocid1.compartment.oc1..bobtest',availability_domain:'JJTG:EU-ZURICH-1-AD-1',
    shape:'VM.Standard.A1.Flex',shape_config:[{ocpus:1,memory_in_gbs:4}],
    source_details:[{source_type:'image',source_id:'ocid1.image.oc1.eu-zurich-1.aaaaaaaadk22jaklt42vd4entg5pfsn5jfwbakrs7nsrawqvv5ya7iefhgiq',boot_volume_size_in_gbs:50,boot_volume_vpus_per_gb:10}],
    create_vnic_details:[{subnet_id:'subnet',assign_public_ip:false}],
    instance_options:[{are_legacy_imds_endpoints_disabled:true}]
  }}
}]};
assert.equal(verifyPlan(goodPlan,networkState),true);
for(const value of ['false','true',null,undefined,0,'']){
  const plan=structuredClone(goodPlan);
  plan.resource_changes[0].change.after.create_vnic_details[0].assign_public_ip=value;
  assert.equal(verifyPlan(plan,networkState),value==='false');
}
for (const bad of [
  {...goodPlan,resource_changes:[...goodPlan.resource_changes,{address:'oci_core_vcn.extra',mode:'managed',type:'oci_core_vcn',change:{actions:['create'],after:{}}}]},
  {...goodPlan,resource_changes:[{...goodPlan.resource_changes[0],change:{...goodPlan.resource_changes[0].change,after:{...goodPlan.resource_changes[0].change.after,shape_config:[{ocpus:2,memory_in_gbs:8}]}}}]},
  {...goodPlan,resource_changes:[{...goodPlan.resource_changes[0],change:{...goodPlan.resource_changes[0].change,after:{...goodPlan.resource_changes[0].change.after,create_vnic_details:[{subnet_id:'subnet',assign_public_ip:true}]}}}]},
  {...goodPlan,resource_changes:[{...goodPlan.resource_changes[0],change:{...goodPlan.resource_changes[0].change,after:{...goodPlan.resource_changes[0].change.after,source_details:[{...goodPlan.resource_changes[0].change.after.source_details[0],source_id:'unexpected'}]}}}]}
])assert.equal(verifyPlan(bad,networkState),false);
function mock(jobs,text='Out of host capacity',vmPresent=false,stateStatus=200,planFile=goodPlan,computeInstances=[],computeHttp=200,planFinished=new Date(Date.now()-4*3600000).toISOString()){
  writes=0; tokens=[];
  globalThis.fetch=async (url,opts)=>{
    const u=new URL(url),p=u.pathname;
    if(u.hostname.startsWith('iaas.')){
      if(computeHttp!==200)return new Response('unavailable',{status:computeHttp});
      return new Response(JSON.stringify(computeInstances),{headers:{'content-type':'application/json'}});
    }
    let result;
    if(opts.method==='POST'){writes++;tokens.push(opts.headers['opc-retry-token']);result={id:'ocid1.ormjob.oc1..created'};}
    else if(p.endsWith('/jobs'))result=jobs;
    else if(p.endsWith('/logs/content'))result=text;
    else if(p.endsWith('/tfState')){
      if(stateStatus!==200)return new Response('state unavailable',{status:stateStatus});
      result={...networkState,resources:[...networkState.resources,...(vmPresent?[{mode:'managed',type:'oci_core_instance',name:'bob',instances:[{attributes:{id:'ocid1.instance.oc1..test'}}]}]:[])]};
    }
    else if(p.endsWith('/tfPlan'))result=planFile;
    else result={id:e.OCI_PLAN_JOB_OCID,operation:'PLAN',lifecycleState:'SUCCEEDED',timeFinished:planFinished,stackId:e.OCI_STACK_OCID};
    return new Response(typeof result==='string'?result:JSON.stringify(result),{headers:{'content-type':typeof result==='string'?'text/plain':'application/json'}});
  };
}
mock([{...failed,lifecycleState:'SUCCEEDED'}]);assert.equal((await run(e)).status,'non_failed_last_apply');assert.equal(writes,0);
mock([{...failed,lifecycleState:'IN_PROGRESS'}]);assert.equal((await run(e)).status,'job_in_progress');assert.equal(writes,0);
mock([failed],'Unauthorized');assert.equal((await run(e)).status,'not_a_capacity_failure');assert.equal(writes,0);
mock([failed]);assert.equal((await run(e)).status,'apply_submitted');assert.equal(writes,1);
mock([failed],'Out of host capacity',false,200,{resource_changes:[...goodPlan.resource_changes,{address:'oci_core_vcn.other',mode:'managed',type:'oci_core_vcn',change:{actions:['create'],after:{}}}]});
assert.equal((await run(e)).status,'plan_not_allowlisted');assert.equal(writes,0);
// A historical network-only Apply must not mask a newer capacity failure.
const olderSuccess={...failed,id:'ocid1.ormjob.oc1..older',lifecycleState:'SUCCEEDED',timeCreated:new Date(Date.now()-10800000).toISOString()};
mock([olderSuccess,failed]);
assert.equal((await run(e)).status,'apply_submitted');assert.equal(writes,1);
// A server already recorded in stack state always blocks another Apply.
mock([failed],'Out of host capacity',true);
assert.equal((await run(e)).status,'instance_present');assert.equal(writes,0);
// State can omit an instance that Oracle Compute still lists.
mock([failed],'Out of host capacity',false,200,goodPlan,[{displayName:'bob-ocr-zurich',shape:'VM.Standard.A1.Flex',lifecycleState:'RUNNING'}]);
assert.equal((await run(e)).status,'compute_instance_present');assert.equal(writes,0);
mock([failed],'Out of host capacity',false,200,goodPlan,[{displayName:'another',shape:'VM.Standard.A1.Flex',lifecycleState:'STOPPED'}]);
assert.equal((await run(e)).status,'compute_instance_present');assert.equal(writes,0);
mock([failed],'Out of host capacity',false,200,goodPlan,[],403);
assert.equal((await run(e)).status,'compute_list_unavailable');assert.equal(writes,0);
// No readable/valid Terraform state means no authority to provision.
mock([failed],'Out of host capacity',false,403);
assert.equal((await run(e)).status,'state_unavailable');assert.equal(writes,0);
// Simulate two overlapping cron runs: OCI receives the SAME idempotency token.
mock([failed]);
const both=await Promise.all([run(e),run(e)]);
assert.deepEqual(both.map(r=>r.status),['apply_submitted','apply_submitted']);
assert.equal(writes,2); // Mock counts HTTP calls; OCI deduplicates equal retry tokens.
assert.equal(tokens.length,2);
assert.equal(tokens[0],tokens[1]);
assert.match(tokens[0],/^[0-9a-f]{64}$/);
assert.equal(await retryToken(failed.id,e.OCI_PLAN_JOB_OCID),tokens[0]);
assert.notEqual(await retryToken('ocid1.ormjob.oc1..other',e.OCI_PLAN_JOB_OCID),tokens[0]);
assert.notEqual(await retryToken(failed.id,'ocid1.ormjob.oc1..otherplan'),tokens[0]);
// Missing, invalid, and future Apply finish dates fail closed.
for(const timeFinished of [undefined,'invalid',new Date(Date.now()+3600000).toISOString()]){
  mock([{...failed,timeFinished}]);
  assert.equal((await run(e)).status,'cooldown');
  assert.equal(writes,0);
}
// A long Apply that failed 5 minutes ago must not retry despite an old creation time.
mock([{...failed,timeCreated:new Date(Date.now()-7200000).toISOString(),timeFinished:new Date(Date.now()-300000).toISOString()}]);
assert.equal((await run(e)).status,'cooldown');
assert.equal(writes,0);
console.log('oracle-a1-retry: safety guards, signed retry, idempotency and timestamps OK');

for(const finish of ['invalid',new Date(Date.now()-86400000).toISOString(),new Date(Date.now()+3600000).toISOString()]){
  mock([failed],'Out of host capacity',false,200,goodPlan,[],200,finish);
  assert.equal((await run(e)).status,'plan_retry_window_closed');
  assert.equal(writes,0);
}
for(const count of [2,3,4]){
  mock(Array.from({length:count},(_,i)=>({...failed,id:failed.id+i})));
  assert.equal((await run(e)).status,count<3?'apply_submitted':'apply_budget_exhausted');
  assert.equal(writes,count<3?1:0);
}
mock([failed,{...failed,id:failed.id+'bad',timeCreated:'invalid'}]);
assert.equal((await run(e)).status,'apply_history_uncertain');
assert.equal(writes,0);

for(const [payload,oracleCode] of [[{code:'NotAuthorizedOrNotFound',message:'private'},'NotAuthorizedOrNotFound'],['unstructured private error','unknown']]){
  mock([failed]);
  const previousFetch=globalThis.fetch;
  globalThis.fetch=(url,options)=>options.method==='POST'
    ? new Response(JSON.stringify(payload),{status:404,headers:{'opc-request-id':'a/b/c'}})
    : previousFetch(url,options);
  assert.deepEqual(await run(e),{status:'apply_rejected',http:404,oracleCode,requestId:'a/b/c'});
}

const now=Date.now;
const start=now();
try{
  let current=start;
  Date.now=()=>current;
  mock([failed],'Out of host capacity',false,200,goodPlan,[],200,new Date(start-86400000+1000).toISOString());
  const previousFetch=globalThis.fetch;
  globalThis.fetch=(url,options)=>{
    if(new URL(url).pathname.endsWith('/tfPlan'))current+=1000;
    return previousFetch(url,options);
  };
  assert.equal((await run(e)).status,'plan_retry_window_closed');
  assert.equal(writes,0);
}finally{Date.now=now;}

const diagnostic={...e,DIAGNOSTICS_ONLY:'true',ENABLED:'false',ALLOW_APPLY:'false',PLAN_VERIFIED_ALWAYS_FREE:'false',OCI_PLAN_JOB_OCID:''};
const planCandidate={id:e.OCI_PLAN_JOB_OCID,operation:'PLAN',lifecycleState:'SUCCEEDED',timeFinished:new Date(Date.now()-3600000).toISOString()};
mock([failed,planCandidate]);
const readOnly=await diagnose(diagnostic);
assert.equal(readOnly.status,'diagnostic_read_only');
assert.equal(readOnly.planPinned,false);
assert.equal(readOnly.compute,'compute_instance_absent');
assert.equal(readOnly.plan,'fresh');
assert.equal(readOnly.planContent,'allowlisted');
assert.equal(writes,0);
mock([failed,planCandidate],'Out of host capacity',false,200,goodPlan,[],404);
assert.equal((await diagnose(diagnostic)).computeHttp,404);
assert.equal(writes,0);
for(const override of [{ALLOW_APPLY:'true'},{ENABLED:'true'},{PLAN_VERIFIED_ALWAYS_FREE:'true'},{DIAGNOSTICS_ONLY:'false'}]){
  globalThis.fetch=()=>{throw Error('unexpected network call');};
  assert.equal((await diagnose({...diagnostic,...override})).status,'diagnostic_disabled');
}

const planSlot=Math.floor(Date.now()/1800000)*1800000;
const originalNow=Date.now;
try{
 Date.now=()=>planSlot+1000;
 const planEnv={...diagnostic,PLAN_ONLY_REQUEST_AT:new Date(planSlot).toISOString()};
 const event={scheduledTime:planSlot};
 let submitted=[],allCalls=[];
 function planMock({jobs=[],premium=0,available=1,limitsHttp=200,freeHttp=200,postHttp=200,next=null}={}){
  submitted=[];allCalls=[];
  globalThis.fetch=async(url,o)=>{
   const u=new URL(url);allCalls.push([o.method,u.hostname,u.pathname]);
   if(o.method==='POST'){
    submitted.push({body:JSON.parse(o.body),token:o.headers['opc-retry-token']});
    return new Response(JSON.stringify(postHttp===200?{id:'ocid1.ormjob.oc1..mock'}:{code:'NotAuthorizedOrNotFound'}),
      {status:postHttp,headers:{'content-type':'application/json','opc-request-id':'mock'}});
   }
   if(u.pathname==='/20190729/limitValues'&&u.searchParams.get('serviceName')==='resource-manager'&&u.searchParams.get('name')==='premium-job-submission-count'&&u.searchParams.get('scopeType')==='REGION')return new Response(JSON.stringify(limitsHttp===200?[{name:'premium-job-submission-count',scopeType:'REGION',value:premium}]:{code:'NotAuthorizedOrNotFound',message:'private mock details'}),
       {status:limitsHttp,headers:{'content-type':'application/json','opc-request-id':'mock-limit',...(next?{'opc-next-page':next}:{})}});
   if(u.pathname==='/20190729/services/resource-manager/limits/concurrent-job-count/resourceAvailability'&&u.searchParams.get('compartmentId')===e.OCI_TENANCY_OCID&&!u.searchParams.has('limitName'))return new Response(JSON.stringify(freeHttp===200?{available}:{code:'NotAuthorized',message:'private mock details'}),
       {status:freeHttp,headers:{'content-type':'application/json','opc-request-id':'mock-free'}});
   assert.equal(u.pathname,'/20180917/jobs');
   return new Response(JSON.stringify(jobs),{headers:{'content-type':'application/json'}});
  };
 }
 for(const [override,eventOverride] of [[{ALLOW_APPLY:'true'},event],[{ENABLED:'true'},event],[{PLAN_VERIFIED_ALWAYS_FREE:'true'},event],[{DIAGNOSTICS_ONLY:'false'},event],[{}, {scheduledTime:planSlot+1800000}],[{PLAN_ONLY_REQUEST_AT:''},event]]){
  planMock();
  const out=await planOnly({...planEnv,...override},eventOverride);
  assert.match(out.status,/disabled|not_due/);assert.equal(allCalls.length,0);
 }
 for(const [mockOptions,expected] of [
  [{jobs:[{displayName:'Bob PLAN only '+planEnv.PLAN_ONLY_REQUEST_AT,lifecycleState:'FAILED'}]},'plan_only_already_requested'],
  [{jobs:[{lifecycleState:'IN_PROGRESS'}]},'plan_only_job_active_or_unknown'],
  [{jobs:[{lifecycleState:'unknown'}]},'plan_only_job_active_or_unknown'],
  [{jobs:[{operation:'PLAN',lifecycleState:'SUCCEEDED',timeFinished:new Date(planSlot).toISOString()}]},'plan_only_fresh_plan_exists'],
  [{limitsHttp:403},'plan_only_premium_limit_unavailable'],[{next:'page'},'plan_only_premium_limit_unavailable'],
  [{premium:1},'plan_only_premium_not_zero'],[{premium:'0'},'plan_only_premium_not_zero'],
  [{available:0},'plan_only_free_slot_unavailable'],[{freeHttp:403},'plan_only_free_slot_unavailable']
 ]){
  planMock(mockOptions);assert.equal((await planOnly(planEnv,event)).status,expected);assert.equal(submitted.length,0);
 }
 planMock();
 assert.equal((await planOnly(planEnv,event)).status,'plan_only_submitted');
 assert.equal(submitted.length,1);
 assert.deepEqual(submitted[0].body,{stackId:e.OCI_STACK_OCID,displayName:'Bob PLAN only '+planEnv.PLAN_ONLY_REQUEST_AT,jobOperationDetails:{operation:'PLAN',isProviderUpgradeRequired:false}});
 const token=submitted[0].token;
 planMock({postHttp:404});
 assert.deepEqual(await planOnly(planEnv,event),{status:'plan_only_rejected',http:404,oracleCode:'NotAuthorizedOrNotFound',requestId:'mock'});
 assert.equal(submitted.length,1);assert.equal(submitted[0].token,token);
 // Conflicting switches may never fall through to legacy Apply outside the slot.
 planMock();
 let completed;await worker.scheduled({scheduledTime:planSlot+1800000},{...e,DIAGNOSTICS_ONLY:'true',PLAN_ONLY_REQUEST_AT:planEnv.PLAN_ONLY_REQUEST_AT},{waitUntil(p){completed=p;}});await completed;assert.equal(allCalls.length,0);
 planMock();await worker.scheduled({scheduledTime:planSlot+1800000},{...e,DIAGNOSTICS_ONLY:'false',PLAN_ONLY_REQUEST_AT:'invalid'},{waitUntil(p){completed=p;}});await completed;assert.equal(allCalls.length,0);
 // Preflight calls only the official two GET endpoints, even without a PLAN.
 const quotaEnv={...diagnostic,PLAN_QUOTA_CHECK_AT:new Date(planSlot).toISOString()};
 planMock();assert.equal((await planQuotaReadOnly(quotaEnv,event)).status,'plan_quota_free_slot_verified');
 assert.equal(submitted.length,0);assert.equal(allCalls.length,2);assert.ok(allCalls.every(x=>x[0]==='GET'));
 planMock({limitsHttp:404});assert.deepEqual(await planQuotaReadOnly(quotaEnv,event),{status:'plan_only_premium_limit_unavailable',http:404,oracleCode:'NotAuthorizedOrNotFound',requestId:'mock-limit'});assert.equal(submitted.length,0);assert.equal(allCalls.length,1);
 planMock({freeHttp:403});assert.deepEqual(await planQuotaReadOnly(quotaEnv,event),{status:'plan_only_free_slot_unavailable',http:403,oracleCode:'NotAuthorized',requestId:'mock-free'});assert.equal(submitted.length,0);assert.equal(allCalls.length,2);
 planMock();assert.equal((await planQuotaReadOnly({...quotaEnv,PLAN_ONLY_REQUEST_AT:planEnv.PLAN_ONLY_REQUEST_AT},event)).status,'plan_quota_diagnostic_disabled');assert.equal(allCalls.length,0);
 planMock();await worker.scheduled(event,{...quotaEnv,PLAN_ONLY_REQUEST_AT:planEnv.PLAN_ONLY_REQUEST_AT},{waitUntil(p){completed=p;}});await completed;assert.equal(allCalls.length,0);
 // Natural cron dispatch was 36 seconds late; both explicitly authorized slots tolerate it.
 Date.now=()=>planSlot+39000;
 planMock();assert.equal((await planQuotaReadOnly(quotaEnv,{scheduledTime:planSlot+36000})).status,'plan_quota_free_slot_verified');
 assert.equal(allCalls.length,2);assert.ok(allCalls.every(x=>x[0]==='GET'));
 planMock();await worker.scheduled({scheduledTime:planSlot+36000},quotaEnv,{waitUntil(p){completed=p;}});await completed;
 assert.equal(allCalls.length,2);assert.ok(allCalls.every(x=>x[0]==='GET'));
 for(const ts of [undefined,NaN,'invalid',planSlot-1,planSlot+40000,planSlot+1800000]){
  planMock();assert.equal((await planQuotaReadOnly(quotaEnv,{scheduledTime:ts})).status,'plan_quota_diagnostic_not_due');
  assert.equal(allCalls.length,0);
 }
 // PLAN keeps the original slot name and retry token, even with late dispatch.
 for(const ts of [planSlot+36000,(planSlot+36000)/1000]){
  planMock();assert.equal((await planOnly(planEnv,{scheduledTime:ts})).status,'plan_only_submitted');
  assert.equal(submitted.length,1);assert.equal(submitted[0].token,token);
  assert.equal(submitted[0].body.displayName,'Bob PLAN only '+planEnv.PLAN_ONLY_REQUEST_AT);
  assert.equal(submitted[0].body.jobOperationDetails.operation,'PLAN');
 }
 planMock();await worker.scheduled({scheduledTime:planSlot+36000},planEnv,{waitUntil(p){completed=p;}});await completed;
 assert.equal(submitted.length,1);assert.equal(submitted[0].token,token);
 planMock();await worker.scheduled({scheduledTime:(planSlot+36000)/1000},planEnv,{waitUntil(p){completed=p;}});await completed;
 assert.equal(submitted.length,1);assert.equal(submitted[0].token,token);
 for(const ts of [undefined,NaN,'invalid',String(planSlot),planSlot-1,planSlot/1000-1,planSlot+40000,(planSlot+40000)/1000,planSlot+1800000,planSlot/1000+1800]){
  planMock();assert.equal((await planOnly(planEnv,{scheduledTime:ts})).status,'plan_only_not_due');assert.equal(allCalls.length,0);
 }
 planMock({jobs:[{displayName:'Bob PLAN only '+planEnv.PLAN_ONLY_REQUEST_AT,lifecycleState:'FAILED'}]});
 assert.equal((await planOnly(planEnv,{scheduledTime:planSlot+36000})).status,'plan_only_already_requested');assert.equal(submitted.length,0);
 // Crossing the original deadline during provider reads must prevent POST.
 planMock();const originalFetch=globalThis.fetch;globalThis.fetch=async(...args)=>{
   const result=await originalFetch(...args);
   if(new URL(args[0]).pathname.endsWith('/resourceAvailability'))Date.now=()=>planSlot+600000;
   return result;
 };
 assert.equal((await planOnly(planEnv,{scheduledTime:planSlot+36000})).status,'plan_only_not_due');assert.equal(submitted.length,0);
 Date.now=()=>planSlot+39000;
 // Expiry during asynchronous signing must also prohibit the outbound POST.
 planMock();
 const originalSign=crypto.subtle.sign;
 try{
   crypto.subtle.sign=async function(...args){
     const result=await originalSign.apply(this,args);
     if(allCalls.length===3)Date.now=()=>planSlot+600000;
     return result;
   };
   assert.equal((await planOnly(planEnv,{scheduledTime:planSlot+36000})).status,'plan_only_not_due');
   assert.equal(allCalls.length,3);assert.equal(submitted.length,0);
 }finally{crypto.subtle.sign=originalSign;}
 Date.now=()=>planSlot+600000;
 planMock();assert.equal((await planQuotaReadOnly(quotaEnv,{scheduledTime:planSlot+36000})).status,'plan_quota_diagnostic_not_due');assert.equal(allCalls.length,0);
 planMock();assert.equal((await planOnly(planEnv,event)).status,'plan_only_not_due');assert.equal(allCalls.length,0);
}finally{Date.now=originalNow;}
console.log('oracle PLAN-only: bounded fixed slot, zero premium, free slot, no apply, duplicate and denial guards OK');
