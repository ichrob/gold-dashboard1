import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {MIN,DAY,HORIZONS} from './aurum_shadow.mjs';
import {VERSION as RECEIPT,forecastBytes,observationBytes} from './aurum_prospective.mjs';
import {VERSION,planDigest,auditProspectiveCohort} from './aurum_prospective_cohort.mjs';
let n=0;
const check=(v,m)=>{assert.ok(v,m);n++;};
const hash=b=>createHash('sha256').update(b).digest('hex');
const key=()=>generateKeyPairSync('rsa',{modulusLength:2048});
const fkey=key(),okey=key(),pub=k=>k.publicKey.export({type:'spki',format:'pem'}).toString(),keySha=k=>hash(k.publicKey.export({type:'spki',format:'der'}));
const source='TEST_ONLY',first=Date.UTC(2026,0,2,12);
const ids={protocolSha:'1'.repeat(64),modelSha:'2'.repeat(64),sourceSetSha:'3'.repeat(64),acceptanceSha:'4'.repeat(64),source};
const plan={version:VERSION,...ids,frozenAt:first-DAY,decisions:[first,first+DAY,first+2*DAY,first+3*DAY,first+4*DAY]};
const c={...ids,forecastPublicKey:pub(fkey),observerPublicKey:pub(okey),forecastKeySha:keySha(fkey),observerKeySha:keySha(okey),
 independentAcceptanceVerified:true,independentPlanAcceptanceVerified:true,planAcceptanceSha:'7'.repeat(64),planSha:planDigest(plan)};
const paths=p=>HORIZONS.map(minutes=>({minutes,upFraction:p,medianBps:0,p10Bps:-20,p90Bps:20}));
function wrap(p,bytes,key){return {payload:p,payloadSha:hash(bytes),signature:sign('RSA-SHA256',bytes,key.privateKey).toString('base64')};}
// Synthetic test rows and ephemeral keys; not an accepted source or actual forecast.
function row(at){
 const start=at+MIN,end=start+300*MIN;
 const p={version:RECEIPT,protocolSha:c.protocolSha,modelSha:c.modelSha,sourceSetSha:c.sourceSetSha,source,
  decisionAt:at,issuedAt:at+1000,inputSha:'5'.repeat(64),factorSha:'6'.repeat(64),spot:paths(.5),joint:paths(.8),
  synthetic:false,proxy:false,renderUsed:false,productionEligible:false,action:'WAIT'};
 const forecast=wrap(p,forecastBytes(p,c),fkey);
 const bars=Array.from({length:300},(_,i)=>{const openTime=start+i*MIN,open=2000+i*.1,close=open+.1;return {instrument:'XAU/USD',source,openTime,availableAt:openTime+MIN+1000,open,close,high:close+.01,low:open-.01,isOpen:false};});
 const q={version:RECEIPT,protocolSha:c.protocolSha,source,forecastSha:forecast.payloadSha,recordedAt:end+1000,bars,synthetic:false,proxy:false,renderUsed:false};
 return {decisionAt:at,forecast,observation:wrap(q,observationBytes(q,c),okey)};
}
const a=row(first),b=row(first+DAY),d=row(first+3*DAY);
const invalid={...d,observation:{...d.observation,signature:'AAAA'}};
const missing={...b,observation:null};
const run=(rows,at=first+5*DAY,p=plan,conf=c)=>auditProspectiveCohort(p,rows,conf,at);
const r=run([a,missing,invalid]);
check(r.status==='prospective_cohort_research_only'&&!r.productionEligible&&!r.holdoutPermitted,'no activation');
check(r.scheduled===5&&r.counts.paired===1&&r.counts.expectedMatured===5,'all expected');
check(r.counts.missingForecast===2&&r.counts.missingObservation===1&&r.counts.invalidPair===1,'distinct reasons');
check(r.missingOrInvalidMatured===4&&r.maturedPairCoverage===.2&&!r.completePairedCohort,'coverage all scheduled');
check(r.paths.length===7&&r.paths.every(p=>p.joint.brier<p.spot.brier&&p.halfBrier===.25),'paired metrics only');
check(r.caseDigests.length===1&&r.caseDigests[0][1]===a.forecast.payloadSha,'case binding');
check(JSON.stringify(r)===JSON.stringify(run([invalid,missing,a])),'order invariant');
const empty=run([]);
check(empty.counts.missingForecast===5&&empty.paths.every(p=>p.spot===null&&p.joint===null),'no invented zero metrics');
const partial=run([a],first+DAY+MIN);
check(partial.counts.expectedMatured===1&&partial.counts.paired===1&&partial.counts.pendingOutcome===1&&partial.counts.future===3,'pending future separated');
check(!partial.completePairedCohort,'partial not complete');
const whole=run(plan.decisions.map(row));
check(whole.completePairedCohort&&whole.maturedPairCoverage===1&&whole.counts.paired===5&&!whole.productionEligible,'complete still research only');
const reject=(rows,at=first+5*DAY,p=plan,conf=c)=>check(run(rows,at,p,conf).status==='invalid_plan_or_cohort_receipts','invalid cohort rejected');
reject([a,a]);reject([{...a,decisionAt:first+2*DAY}]);reject([a,b],first+MIN);
reject([a],first+5*DAY,plan,{...c,independentPlanAcceptanceVerified:false});
reject([a],first+5*DAY,plan,{...c,planSha:'0'.repeat(64)});
reject([a],first+5*DAY,{...plan,frozenAt:first});
reject([a],first+5*DAY,{...plan,decisions:[first,first+5*MIN]});
reject([a],first+5*DAY,{...plan,decisions:[first+DAY,first]});
reject([a],first+5*DAY,{...plan,decisions:[first+123]});
reject([a],first+5*DAY,{...plan,source:'OTHER'});
reject([a],first-1);
check(!r.marketTruthEstablished&&!r.productReturnsVerified&&!r.independentlyCalibrated,'no false claims');
console.log('AURUM prospective cohort assertions passed: '+n);
