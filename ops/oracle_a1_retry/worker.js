// Bob Oracle A1: guarded 30-minute retry independent of Cloud Shell.
// No public execution endpoint; all OCI secrets belong in Worker secrets.
const HOST='resourcemanager.eu-zurich-1.oraclecloud.com';
const COMPUTE_HOST='iaas.eu-zurich-1.oraclecloud.com';
const CAPACITY=/out.of.host.capacity|outofhostcapacity|no.capacity.for.shape|shape.*capacity.*not.available|capacity.*not.available/i;
const ACTIVE=new Set(['ACCEPTED','IN_PROGRESS','CANCELING','WAITING']);
const REVIEWED_IMAGE='ocid1.image.oc1.eu-zurich-1.aaaaaaaadk22jaklt42vd4entg5pfsn5jfwbakrs7nsrawqvv5ya7iefhgiq';
const single=x=>Array.isArray(x)&&x.length===1?x[0]:null;
// A pre-existing successful network Apply does not certify a safe VM plan.
// The only permitted change is creating the previously reviewed private A1.
function verifyPlan(plan,state){
  if(!plan||!Array.isArray(plan.resource_changes)||!state||!Array.isArray(state.resources))return false;
  const find=(type,name)=>{
    const r=state.resources.filter(x=>x.mode==='managed'&&x.type===type&&x.name===name);
    return r.length===1?single(r[0].instances)?.attributes:null;
  };
  const vcn=find('oci_core_vcn','bob');
  const subnet=find('oci_core_subnet','test');
  const acl=find('oci_core_security_list','isolated');
  if(!vcn||!subnet||!acl||subnet.prohibit_public_ip_on_vnic!==true||
     subnet.vcn_id!==vcn.id||acl.vcn_id!==vcn.id||subnet.compartment_id!==vcn.compartment_id||
     !Array.isArray(acl.ingress_security_rules)||acl.ingress_security_rules.length!==0||
     !Array.isArray(acl.egress_security_rules)||acl.egress_security_rules.length!==0)return false;
  const altered=plan.resource_changes.filter(r=>{
    const a=r?.change?.actions;
    return !(Array.isArray(a)&&a.length===1&&(a[0]==='no-op'||a[0]==='read'));
  });
  if(altered.length!==1)return false;
  const r=altered[0];
  if(r.address!=='oci_core_instance.bob'||r.mode!=='managed'||r.type!=='oci_core_instance'||
     JSON.stringify(r.change?.actions)!=='["create"]')return false;
  const a=r.change?.after;
  if(!a||a.display_name!=='bob-ocr-zurich'||a.compartment_id!==subnet.compartment_id||
     typeof a.availability_domain!=='string'||
     !a.availability_domain.toUpperCase().endsWith(':EU-ZURICH-1-AD-1')||
     a.shape!=='VM.Standard.A1.Flex')return false;
  const shape=single(a.shape_config),src=single(a.source_details),nic=single(a.create_vnic_details),opts=single(a.instance_options);
  return Boolean(shape&&src&&nic&&opts&&Number(shape.ocpus)===1&&Number(shape.memory_in_gbs)===4&&
    src.source_type==='image'&&src.source_id===REVIEWED_IMAGE&&
    Number(src.boot_volume_size_in_gbs)===50&&Number(src.boot_volume_vpus_per_gb)===10&&
    nic.subnet_id===subnet.id&&(nic.assign_public_ip===false||nic.assign_public_ip==='false')&&
    opts.are_legacy_imds_endpoints_disabled===true);
}

const trim=x=>typeof x==='string'?x.trim():'';
function isOcid(v,t){return new RegExp('^ocid1\\.'+t+'\\.oc1[.a-z0-9_-]*$','i').test(trim(v));}
function validate(e){
  if(e.ENABLED!=='true'||e.ALLOW_APPLY!=='true'||e.PLAN_VERIFIED_ALWAYS_FREE!=='true')return {status:'disabled'};
  const required=['OCI_TENANCY_OCID','OCI_USER_OCID','OCI_API_FINGERPRINT','OCI_PRIVATE_KEY_PEM','OCI_STACK_OCID','OCI_PLAN_JOB_OCID'];
  if(required.some(k=>!trim(e[k])))return {status:'configuration_required'};
  if(!isOcid(e.OCI_TENANCY_OCID,'tenancy')||!isOcid(e.OCI_USER_OCID,'user')||!isOcid(e.OCI_STACK_OCID,'ormstack')||!isOcid(e.OCI_PLAN_JOB_OCID,'ormjob'))return {status:'invalid_configuration'};
  if(!/^([a-f0-9]{2}:){15}[a-f0-9]{2}$/i.test(e.OCI_API_FINGERPRINT))return {status:'invalid_fingerprint'};
  return null;
}
function b64(bytes){let s='';for(const x of bytes)s+=String.fromCharCode(x);return btoa(s);}
function unb64(s){return Uint8Array.from(atob(s),x=>x.charCodeAt(0));}
let cachedKey;
async function key(env){
  if(cachedKey)return cachedKey;
  const pem=env.OCI_PRIVATE_KEY_PEM.replace(/\\n/g,'\n');
  const data=pem.replace(/-----BEGIN (RSA )?PRIVATE KEY-----|-----END (RSA )?PRIVATE KEY-----|\s/g,'');
  if(!data)throw Error('bad_private_key');
  cachedKey=await crypto.subtle.importKey('pkcs8',unb64(data),{name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'},false,['sign']);
  return cachedKey;
}
async function request(env,method,path,obj,extra={},host=HOST){
  const date=new Date().toUTCString();
  const body=obj===undefined?undefined:JSON.stringify(obj);
  const headers={'x-date':date};
  const signed=['(request-target)','host','x-date'];
  const lines=['(request-target): '+method.toLowerCase()+' '+path,'host: '+host,'x-date: '+date];
  if(body!==undefined){
    const bytes=new TextEncoder().encode(body);
    const sha=b64(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)));
    headers['x-content-sha256']=sha;
    headers['content-type']='application/json';
    headers['content-length']=String(bytes.byteLength);
    signed.push('x-content-sha256','content-type','content-length');
    lines.push('x-content-sha256: '+sha,'content-type: application/json','content-length: '+bytes.byteLength);
  }
  const sig=b64(new Uint8Array(await crypto.subtle.sign('RSASSA-PKCS1-v1_5',await key(env),new TextEncoder().encode(lines.join('\n')))));
  const id=[env.OCI_TENANCY_OCID,env.OCI_USER_OCID,env.OCI_API_FINGERPRINT].map(trim).join('/');
  headers.authorization='Signature version="1",keyId="'+id+'",algorithm="rsa-sha256",headers="'+signed.join(' ')+'",signature="'+sig+'"';
  Object.assign(headers,extra);
  const r=await fetch('https://'+host+path,{method,headers,body,redirect:'manual'});
  if(!r.ok){
    const failure={ok:false,status:r.status};
    if(method==='POST'){
      const id=r.headers.get('opc-request-id')||'';
      if(/^[A-Za-z0-9_./:-]{1,256}$/.test(id))failure.requestId=id;
      const body=await r.json().catch(()=>null);
      const known=['NotAuthorizedOrNotFound','NotAuthenticated','InvalidParameter','NotAuthorized','LimitExceeded','IncorrectState'];
      failure.oracleCode=known.includes(body?.code)?body.code:'unknown';
    }
    return failure;
  }
  const type=r.headers.get('content-type')||'';
  return {ok:true,status:r.status,data:type.includes('json')?await r.json():await r.text(),next:r.headers.get('opc-next-page')};
}
async function listJobs(env){
  let items=[],page='';
  for(let n=0;n<20;n++){
    const path='/20180917/jobs?stackId='+encodeURIComponent(trim(env.OCI_STACK_OCID))+'&limit=100'+(page?'&page='+encodeURIComponent(page):'');
    const r=await request(env,'GET',path);
    if(!r.ok||!Array.isArray(r.data))return {error:'list_failed',http:r.status};
    items.push(...r.data);
    if(!r.next)return {jobs:items};
    page=r.next;
  }
  return {error:'job_list_too_long'};
}
// Check OCI Compute too; Terraform state can omit an externally created VM.
// Any unreadable list or existing active A1 in the dedicated BobOCR compartment
// stops provisioning, so a historical Shell detection cannot be ignored.
async function inspectCompute(env,compartmentId,diagnostic=false){
  if(!isOcid(compartmentId,'compartment'))return {status:'compute_compartment_invalid'};
  let page='';
  for(let i=0;i<20;i++){
    const path='/20160918/instances?compartmentId='+encodeURIComponent(compartmentId)+'&limit=100'+(page?'&page='+encodeURIComponent(page):'');
    const res=await request(env,'GET',path,undefined,{},COMPUTE_HOST);
    if(!res.ok||!Array.isArray(res.data))return {status:'compute_list_unavailable',http:res.status};
    const active=res.data.filter(x=>String(x.lifecycleState||'').toUpperCase()!=='TERMINATED'&&(x.shape==='VM.Standard.A1.Flex'||x.displayName==='bob-ocr-zurich'));
    if(active.length){
      if(!diagnostic)return {status:'compute_instance_present'};
      // No identifiers, names, addresses, or full account inventory.
      const first=active[0], config=first.shapeConfig||{};
      const finite=v=>typeof v==='number'&&Number.isFinite(v)&&v>0?v:null;
      return {status:'compute_instance_present',instanceOnObservedPage:true,
        shape:first.shape==='VM.Standard.A1.Flex'?'A1':'other',
        memoryGB:finite(config.memoryInGBs),ocpus:finite(config.ocpus),
        lifecycle:['RUNNING','STOPPED','PROVISIONING','STARTING','STOPPING','TERMINATING'].includes(first.lifecycleState)?first.lifecycleState:'OTHER'};
    }
    if(!res.next)return {status:'compute_instance_absent'};
    page=res.next;
  }
  return {status:'compute_list_incomplete'};
}
// OCI retry tokens are idempotent for 24h. A stable token for the same failed
// Apply and reviewed plan prevents overlapping Cloudflare runs creating two jobs.
async function retryToken(failedJobId,planJobId){
  const data=new TextEncoder().encode('bob-oracle-a1-retry|'+failedJobId+'|'+planJobId);
  const bytes=new Uint8Array(await crypto.subtle.digest('SHA-256',data));
  return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
}
const state=j=>String(j.lifecycleState||'').toUpperCase();
// A missing pinned Apply plan must not prevent GET-only fault diagnosis.
// The existing Cron is reused; every creation flag must remain explicitly false.
async function diagnose(env){
  const result={status:'diagnostic_only',region:'eu-zurich-1',applyAllowed:false};
  if(env.ENABLED!=='false'||env.ALLOW_APPLY!=='false'||env.PLAN_VERIFIED_ALWAYS_FREE!=='false')
    return {...result,status:'diagnostic_flag_conflict'};
  const required=['OCI_TENANCY_OCID','OCI_USER_OCID','OCI_API_FINGERPRINT','OCI_PRIVATE_KEY_PEM','OCI_STACK_OCID'];
  if(required.some(k=>!trim(env[k])))return {...result,status:'diagnostic_configuration_required'};
  if(!isOcid(env.OCI_TENANCY_OCID,'tenancy')||!isOcid(env.OCI_USER_OCID,'user')||
     !isOcid(env.OCI_STACK_OCID,'ormstack')||!/^([a-f0-9]{2}:){15}[a-f0-9]{2}$/i.test(env.OCI_API_FINGERPRINT))
    return {...result,status:'diagnostic_invalid_configuration'};
  const stackId=trim(env.OCI_STACK_OCID);
  const stack=await request(env,'GET','/20180917/stacks/'+encodeURIComponent(stackId));
  result.stack={status:stack.ok&&stack.data?.id===stackId?'verified':'unavailable',http:stack.status};
  const compartment=stack.ok&&stack.data?.id===stackId?stack.data?.compartmentId:null;
  if(isOcid(compartment,'compartment'))result.compute=await inspectCompute(env,compartment,true);
  else result.compute={status:'compute_compartment_unverified'};
  const snapshot=await request(env,'GET','/20180917/stacks/'+encodeURIComponent(stackId)+'/tfState');
  let tfState=snapshot.data;
  try{if(typeof tfState==='string')tfState=JSON.parse(tfState);}catch{tfState=null;}
  const validState=snapshot.ok&&Array.isArray(tfState?.resources);
  const managed=validState?tfState.resources.filter(x=>x.mode==='managed'&&x.type==='oci_core_instance'):[];
  result.terraform={status:!validState||managed.some(x=>!Array.isArray(x.instances))?'unavailable':
    managed.some(x=>x.instances.length>0)?'instance_present':'instance_absent',http:snapshot.status};
  const listing=await listJobs(env);
  if(listing.error)return {...result,jobs:{status:listing.error,http:listing.http}};
  const jobs=listing.jobs;
  const operation=j=>String(j.operation||j.jobOperationDetails?.operation||'').toUpperCase();
  const newest=items=>items.slice().sort((a,b)=>Date.parse(b.timeCreated||'')-Date.parse(a.timeCreated||''))[0];
  const last=newest(jobs.filter(j=>operation(j)==='APPLY'));
  const safeState=j=>['ACCEPTED','IN_PROGRESS','CANCELING','WAITING','FAILED','SUCCEEDED','CANCELED'].includes(state(j))?state(j):'UNKNOWN';
  result.jobs={status:'observed',count:jobs.length,active:jobs.some(j=>ACTIVE.has(state(j))),latestApply:last?safeState(last):'NONE'};
  if(last&&state(last)==='FAILED'&&isOcid(last.id,'ormjob')){
    const log=await request(env,'GET','/20180917/jobs/'+encodeURIComponent(last.id)+'/logs/content');
    result.jobs.lastFailure=!log.ok||typeof log.data!=='string'?'unavailable':
      CAPACITY.test(log.data.slice(-150000))?'host_capacity':'other_or_unknown';
  }
  const pinned=trim(env.OCI_PLAN_JOB_OCID);
  result.plan={pinnedConfigured:Boolean(pinned),status:'none'};
  const candidate=newest(jobs.filter(j=>operation(j)==='PLAN'&&state(j)==='SUCCEEDED'&&(!pinned||j.id===pinned)));
  if(candidate&&isOcid(candidate.id,'ormjob')){
    const age=Date.now()-Date.parse(candidate.timeFinished||'');
    result.plan.status=!Number.isFinite(age)||age<0?'time_unknown':age>=86400000?'expired':'within_window';
    if(Number.isFinite(age)&&age>=0)result.plan.ageHours=Math.round(age/360000)/10;
    if(result.plan.status==='within_window'&&validState){
      const file=await request(env,'GET','/20180917/jobs/'+encodeURIComponent(candidate.id)+'/tfPlan?tfPlanFormat=JSON');
      let content=file.data;
      try{if(typeof content==='string')content=JSON.parse(content);}catch{content=null;}
      result.plan.configuration=file.ok&&verifyPlan(content,tfState)?'matches_reviewed_configuration':'unverified';
    }
  }
  return result;
}
async function run(env){
  if(env.DIAGNOSTICS_ONLY==='true')return diagnose(env);
  const invalid=validate(env);if(invalid)return invalid;
  const listing=await listJobs(env);
  if(listing.error)return {status:listing.error,http:listing.http};
  const jobs=listing.jobs;
  if(jobs.some(j=>ACTIVE.has(state(j))))return {status:'job_in_progress'};
  const applies=jobs.filter(j=>String(j.operation||j.jobOperationDetails?.operation||'').toUpperCase()==='APPLY');
  // An older successful Apply may only have created VCN/subnet/security resources.
  // Terraform state, not the historical existence of a successful job, decides
  // whether a managed compute instance already exists. Missing state fails closed.
  const snapshot=await request(env,'GET','/20180917/stacks/'+encodeURIComponent(trim(env.OCI_STACK_OCID))+'/tfState');
  if(!snapshot.ok)return {status:'state_unavailable',http:snapshot.status};
  let tfState=snapshot.data;
  try{if(typeof tfState==='string')tfState=JSON.parse(tfState);}
  catch{return {status:'state_invalid'};}
  if(!tfState||!Array.isArray(tfState.resources))return {status:'state_invalid'};
  const instanceResources=tfState.resources.filter(x=>x.mode==='managed'&&x.type==='oci_core_instance');
  if(instanceResources.some(x=>!Array.isArray(x.instances)))return {status:'state_invalid'};
  if(instanceResources.some(x=>x.instances.length>0))return {status:'instance_present'};
  const subnets=tfState.resources.filter(x=>x.mode==='managed'&&x.type==='oci_core_subnet'&&x.name==='test');
  if(subnets.length!==1||!Array.isArray(subnets[0].instances)||subnets[0].instances.length!==1)return {status:'state_invalid'};
  const observed=await inspectCompute(env,subnets[0].instances[0]?.attributes?.compartment_id);
  if(observed.status!=='compute_instance_absent')return observed;
  applies.sort((a,b)=>new Date(b.timeCreated||0)-new Date(a.timeCreated||0));
  const last=applies[0];
  if(!last)return {status:'no_previous_apply'};
  if(state(last)!=='FAILED')return {status:'non_failed_last_apply'};
  // The cooldown begins when Oracle marked the FAILED job finished, not when it started.
  const finishedAt=Date.parse(last.timeFinished||'');
  const age=Date.now()-finishedAt;
  // Missing/invalid/future finish timestamps must never authorize a new Apply.
  if(!Number.isFinite(finishedAt)||finishedAt<=0||!Number.isFinite(age)||age<25*60*1000)return {status:'cooldown'};
  if(!isOcid(last.id,'ormjob'))return {status:'invalid_last_job'};
  const log=await request(env,'GET','/20180917/jobs/'+encodeURIComponent(last.id)+'/logs/content');
  if(!log.ok||typeof log.data!=='string')return {status:'logs_unavailable',http:log.status};
  if(!CAPACITY.test(log.data.slice(-150000)))return {status:'not_a_capacity_failure'};
  const plan=await request(env,'GET','/20180917/jobs/'+encodeURIComponent(trim(env.OCI_PLAN_JOB_OCID)));
  if(!plan.ok||plan.data?.operation!=='PLAN'||plan.data?.lifecycleState!=='SUCCEEDED'||plan.data?.stackId!==trim(env.OCI_STACK_OCID))return {status:'plan_not_valid'};
  // Oracle returns a downloadable Terraform JSON plan stream. Never trust a
  // completed PLAN status alone, especially if it predates network creation.
  // A reviewed plan is a finite campaign. Count manual and automatic Applies
  // from the complete stack job history, even after a Worker restart.
  const planFinished=Date.parse(plan.data.timeFinished);
  const insideWindow=()=>{
    const age=Date.now()-planFinished;
    return Number.isFinite(age)&&age>=0&&age<24*60*60*1000;
  };
  if(!insideWindow())return {status:'plan_retry_window_closed'};
  const applyTimes=applies.map(job=>Date.parse(job.timeCreated));
  if(applyTimes.some(time=>!Number.isFinite(time)))return {status:'apply_history_uncertain'};
  if(applyTimes.filter(time=>time>=planFinished).length>=3)return {status:'apply_budget_exhausted'};
  const planFile=await request(env,'GET','/20180917/jobs/'+encodeURIComponent(trim(env.OCI_PLAN_JOB_OCID))+'/tfPlan?tfPlanFormat=JSON');
  if(!planFile.ok)return {status:'plan_content_unavailable',http:planFile.status};
  let content=planFile.data;
  try{if(typeof content==='string')content=JSON.parse(content);}
  catch{return {status:'plan_content_invalid'};}
  if(!verifyPlan(content,tfState))return {status:'plan_not_allowlisted'};
  const details={stackId:trim(env.OCI_STACK_OCID),displayName:'Bob A1 capacity retry',jobOperationDetails:{operation:'APPLY',executionPlanStrategy:'FROM_PLAN_JOB_ID',executionPlanJobId:trim(env.OCI_PLAN_JOB_OCID)}};
  if(!insideWindow())return {status:'plan_retry_window_closed'};
  const created=await request(env,'POST','/20180917/jobs',details,{'opc-retry-token':await retryToken(last.id,trim(env.OCI_PLAN_JOB_OCID))});
  if(!created.ok)return {status:'apply_rejected',http:created.status,oracleCode:created.oracleCode,requestId:created.requestId};
  return {status:'apply_submitted',jobId:created.data?.id||null};
}
export default {
  async fetch(){return new Response('Not found',{status:404});},
  async scheduled(event,env,ctx){ctx.waitUntil(run(env).then(x=>console.log('bob_oracle_a1',JSON.stringify(x))).catch(()=>console.error('bob_oracle_a1','request_or_key_failed')));}
};
export {validate,run,retryToken,verifyPlan,inspectCompute,diagnose};
