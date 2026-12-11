// Offline second computation. The caller supplies externally observed R2 metadata,
// the pinned checkpoint digest, and original pages. Never trust a receipt's own clock
// as evidence that it preceded a target. This is not a signed independent witness.
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import {inspectObservedWindow} from './aurum_r2_observed_window.mjs';
import {MIN,HORIZONS} from './aurum_shadow.mjs';
const hash=x=>createHash('sha256').update(x).digest('hex');
const limited={action:'WAIT',productionEligible:false,calibrated:false,independentAcceptance:false};
const fail=reason=>({...limited,status:'blocked',reason});
const time=x=>Number.isSafeInteger(x)&&x>0;
const max=524288;
export async function checkEarlyTargets({bytes,expectedSha,storedAt,head,loadPage,asOf}={}){
 try{
  if(!(bytes instanceof Uint8Array)||!bytes.length||bytes.length>max||hash(bytes)!==expectedSha)
    return fail('unbound_checkpoint');
  const r=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(gunzipSync(bytes,{maxOutputLength:max})));
  const f=r.forecast;
  if(r.model!=='aurum-observed-pilot-1'||r.realOrders!==false||r.productionEligible!==false||
     r.action!=='WAIT'||r.holdoutPermitted!==false||r.liveForecastVerified!==false||!f||
     !time(storedAt)||!time(asOf)||!time(r.issuedAt)||f.issuedAt!==r.issuedAt||
     f.proof!==r.input?.proof||!/^[0-9a-f]{64}$/.test(f.proof)||r.input.minutes!==61||
     !time(r.archive?.seenAt)||r.archive.seenAt>r.issuedAt||r.issuedAt-r.archive.seenAt>16*MIN||
     r.input.end!==Math.floor(r.archive.seenAt/MIN)*MIN-2*MIN||
     r.issuedAt>storedAt||storedAt>=f.start||f.start!==(Math.floor(r.issuedAt/MIN)+1)*MIN||
     !time(head?.after?.[0])||head.after[0]>asOf||asOf<storedAt)
    return fail('untrusted_chronology');
  if(!Array.isArray(f.paths)||!f.paths.length||f.paths.length>7||
     f.paths.some((p,i)=>p.minutes!==HORIZONS[i]||Object.hasOwn(p,'result')||
       ![p.benchmark.p,p.benchmark.median,p.benchmark.lo,p.benchmark.hi].every(Number.isFinite)||
       p.benchmark.p<0||p.benchmark.p>1||p.benchmark.lo>p.benchmark.median||p.benchmark.median>p.benchmark.hi))
    return fail('invalid_forecast');
  // Only the first 61 minutes can be inspected here. Later hours are settled by
  // the regular observer. Never use this early check to cherry-pick a cohort.
  const cut=head.after[0];
  if(cut<f.start+2*MIN)return {...limited,status:'pending',scores:[]};
  const w=await inspectObservedWindow({head,loadPage,asOf:cut});
  if(!w.bars||w.firstOpen>f.start)return fail(w.reason??'outside_early_window');
  const i=(f.start-w.firstOpen)/MIN;
  if(!Number.isInteger(i)||w.bars[i]?.openTime!==f.start)return fail('no_target_base');
  const scores=[];
  for(const {minutes:h,benchmark:b} of f.paths){
    if(i+h>w.bars.length)break;
    const last=w.bars[i+h-1],y=(last.close/w.bars[i].open-1)*10000;
    if(!Number.isFinite(y))return fail('invalid_target');
    scores.push({minutes:h,observedAt:last.availableAt,proof:hash(JSON.stringify(w.originalProofs.slice(i,i+h))),
      brier:(b.p-Number(y>0))**2,brier50:.25,mae:Math.abs(y-b.median),flat:Math.abs(y),
      covered:y>=b.lo&&y<=b.hi});
  }
  return {...limited,status:'early_reference_only',expectedSha,scores};
 }catch{return fail('verification_failed')}
}
