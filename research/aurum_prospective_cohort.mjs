/* Bounded predeclared prospective paired-cohort audit.
 * No network, acquisition, signer creation, market orders, Render, or accounts.
 * The caller must independently authenticate the acceptance and pre-outcome
 * publication of the frozen plan. A SHA alone does not establish trusted time.
 */
import {createHash} from 'node:crypto';
import {MIN,DAY,HORIZONS} from './aurum_shadow.mjs';
import {evaluateProspective} from './aurum_prospective.mjs';
const VERSION="aurum-prospective-cohort-v1",MAX_DAYS=366;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const t=x=>Number.isSafeInteger(x)&&x>=0;
const same=(x,ks)=>x&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).length===ks.length&&ks.every(k=>Object.hasOwn(x,k));
const planFields=["version","protocolSha","modelSha","sourceSetSha","acceptanceSha","source","frozenAt","decisions"];
const blocked=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false,validated:false,calibrated:false,holdoutPermitted:false});
function planBytes(plan){
 if(!same(plan,planFields)||plan.version!==VERSION||![plan.protocolSha,plan.modelSha,plan.sourceSetSha,plan.acceptanceSha].every(sha)||
  typeof plan.source!=="string"||!/^[A-Za-z0-9_.-]{1,80}$/.test(plan.source)||!t(plan.frozenAt)||
  !Array.isArray(plan.decisions)||!plan.decisions.length||plan.decisions.length>MAX_DAYS)throw Error("invalid frozen plan");
 let prev=-1;
 for(const x of plan.decisions){
  if(!t(x)||x%MIN||x<=plan.frozenAt||x>Number.MAX_SAFE_INTEGER-303*MIN||
   (prev>=0&&(x-prev<303*MIN||Math.floor(x/DAY)<=Math.floor(prev/DAY))))throw Error("one non-overlapping decision per UTC day required");
  prev=x;
 }
 return Buffer.from(JSON.stringify(planFields.map(k=>plan[k])),"utf8");
}
function planDigest(p){return createHash("sha256").update(planBytes(p)).digest("hex");}
function means(){return HORIZONS.map(minutes=>({minutes,spot:{brier:0,absoluteErrorBps:0,covered:0,widthBps:0},joint:{brier:0,absoluteErrorBps:0,covered:0,widthBps:0},halfBrier:0,noChangeErrorBps:0,jointBetterBrier:0,jointBetterError:0}));}
function add(a,r){
 for(let i=0;i<a.length;i++){
  const m=a[i],p=r.paths[i];
  for(const arm of ["spot","joint"])for(const k of ["brier","absoluteErrorBps","covered","widthBps"]){
   const v=k==="covered"?Number(p[arm][k]):p[arm][k];
   if(!Number.isFinite(v)||!Number.isFinite(m[arm][k]+v))throw Error("invalid aggregate");
   m[arm][k]+=v;
  }
  m.halfBrier+=p.halfBrier;m.noChangeErrorBps+=p.noChangeErrorBps;
  m.jointBetterBrier+=Number(p.joint.brier<p.spot.brier);
  m.jointBetterError+=Number(p.joint.absoluteErrorBps<p.spot.absoluteErrorBps);
 }
}
function finish(a,n){
 return a.map(m=>({minutes:m.minutes,
  spot:n?Object.fromEntries(Object.entries(m.spot).map(([k,v])=>[k,v/n])):null,
  joint:n?Object.fromEntries(Object.entries(m.joint).map(([k,v])=>[k,v/n])):null,
  halfBrier:n?m.halfBrier/n:null,noChangeErrorBps:n?m.noChangeErrorBps/n:null,
  jointBetterBrier:m.jointBetterBrier,jointBetterError:m.jointBetterError}));
}
function auditProspectiveCohort(plan,rows,c,asOf){
 try{
  const digest=planDigest(plan);
  if(!c||c.independentAcceptanceVerified!==true||c.independentPlanAcceptanceVerified!==true||
    !sha(c.planAcceptanceSha)||c.planSha!==digest||!t(asOf)||asOf<plan.frozenAt||
    ["protocolSha","modelSha","sourceSetSha","acceptanceSha","source"].some(k=>plan[k]!==c[k])||
    !Array.isArray(rows)||rows.length>plan.decisions.length)throw Error("independent frozen plan required");
  const byDate=new Map(),allowed=new Set(plan.decisions);
  for(const row of rows){
   if(!same(row,["decisionAt","forecast","observation"])||!allowed.has(row.decisionAt)||byDate.has(row.decisionAt))
    throw Error("duplicate or non-plan receipt");
   if(row.forecast!==null&&row.forecast?.payload?.decisionAt!==row.decisionAt)throw Error("forecast row time mismatch");
   byDate.set(row.decisionAt,row);
  }
  const counts={future:0,pendingOutcome:0,expectedMatured:0,missingForecast:0,missingObservation:0,invalidPair:0,paired:0};
  const accum=means(),caseDigests=[];
  for(const decisionAt of plan.decisions){
   const row=byDate.get(decisionAt);
   if(asOf<decisionAt){counts.future++;if(row)throw Error("future receipt row");continue;}
   // Allow the complete 300-minute outcome and its bounded observed recording delay.
   if(asOf<decisionAt+303*MIN){counts.pendingOutcome++;continue;}
   counts.expectedMatured++;
   if(!row||row.forecast===null){counts.missingForecast++;continue;}
   if(row.observation===null){counts.missingObservation++;continue;}
   const result=evaluateProspective(row.forecast,row.observation,c,asOf);
   if(result.status!=="paired_prospective_research_only"){counts.invalidPair++;continue;}
   counts.paired++;
   caseDigests.push([decisionAt,result.forecastSha,result.observationSha]);
   add(accum,result);
  }
  const expected=counts.expectedMatured;
  const resultSha=createHash("sha256").update(JSON.stringify([VERSION,digest,asOf,counts,caseDigests])).digest("hex");
  return {...blocked("prospective_cohort_research_only"),planSha:digest,planAcceptanceSha:c.planAcceptanceSha,
    sourceSetSha:c.sourceSetSha,asOf,scheduled:plan.decisions.length,counts,
    maturedPairCoverage:expected?counts.paired/expected:null,
    completePairedCohort:expected===plan.decisions.length&&counts.paired===expected,
    missingOrInvalidMatured:expected-counts.paired,paths:finish(accum,counts.paired),caseDigests,resultSha,
    metricScope:"paired authenticated post-publication outcomes only; absent slots are not no-signal or zero-return",
    independentlyCalibrated:false,productReturnsVerified:false,marketTruthEstablished:false};
 }catch(e){return blocked("invalid_plan_or_cohort_receipts");}
}
export {VERSION,planBytes,planDigest,auditProspectiveCohort};
