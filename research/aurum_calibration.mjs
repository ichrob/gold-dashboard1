/* Causal, paired calibration for research forecasts only. No acquisition, orders, storage or Render. */
import {createHash} from 'node:crypto';
import {MIN,DAY,HORIZONS,VERSION} from './aurum_shadow.mjs';
const REVISION="aurum-calibration-v1", MAX=2000, MIN_DAYS=30, MIN_BIN=10, COVERAGE=.8;
const sha=x=>typeof x==="string"&&/^[0-9a-f]{64}$/.test(x);
const finite=x=>typeof x==="number"&&Number.isFinite(x);
const time=x=>Number.isSafeInteger(x)&&x>=0;
const bin=p=>Math.min(4,Math.floor(p*5));
const blocked=reason=>({version:REVISION,status:reason,action:"WAIT",productionEligible:false});
const digest=v=>createHash("sha256").update(JSON.stringify(v),"utf8").digest("hex");
// Hash the explicitly versioned canonical projection, not an arbitrary object key order.
// Hashes establish integrity, not authenticity or independent timestamp evidence.
function forecastDigest(f){return digest(["aurum-forecast-receipt-v1",f.version,f.productionEligible,f.source,f.modelSha,f.protocolSha,f.decisionAt,f.recordedAt,f.inputSha,
  f.paths.map(p=>[p.minutes,p.upFraction,p.p10Bps,p.medianBps,p.p90Bps])]);}
function labelDigest(r){return digest(["aurum-label-receipt-v1",r.forecastSha,r.availability,
  r.labels.map(l=>[l.minutes,l.returnBps,l.availableAt])]);}
function configValid(c){
  if(!c||!sha(c.modelSha)||!sha(c.protocolSha)||typeof c.source!=="string"||!c.source||
    !time(c.calibrationStart)||!time(c.holdoutStart)||!time(c.holdoutEnd)||
    c.calibrationStart>=c.holdoutStart||c.holdoutStart>=c.holdoutEnd||
    [c.calibrationStart,c.holdoutStart,c.holdoutEnd].some(t=>t%DAY))throw Error("invalid frozen time split");
}
function validateForecast(f,c){
  if(!f||f.version!==VERSION||f.productionEligible!==false||f.source!==c.source||f.modelSha!==c.modelSha||
    f.protocolSha!==c.protocolSha||!sha(f.inputSha)||!sha(f.forecastSha)||!time(f.decisionAt)||f.decisionAt%MIN||
    !time(f.recordedAt)||f.recordedAt<f.decisionAt||f.recordedAt>=f.decisionAt+MIN||
    !Array.isArray(f.paths)||f.paths.length!==HORIZONS.length)throw Error("invalid frozen forecast");
  for(let i=0;i<HORIZONS.length;i++){
    const p=f.paths[i];
    if(!p||p.minutes!==HORIZONS[i]||!finite(p.upFraction)||p.upFraction<0||p.upFraction>1||
      ![p.p10Bps,p.medianBps,p.p90Bps].every(finite)||p.p10Bps>p.medianBps||p.medianBps>p.p90Bps)throw Error("invalid path");
  }
  if(forecastDigest(f)!==f.forecastSha)throw Error("forecast digest mismatch");
}
function validateRow(r,c){
  validateForecast(r?.forecast,c);
  const f=r.forecast;
  if(!sha(r.labelSha)||r.forecastSha!==f.forecastSha||r.availability!=="observed_only"||
    !Array.isArray(r.labels)||r.labels.length!==HORIZONS.length)throw Error("invalid observed label receipt");
  for(let i=0;i<HORIZONS.length;i++){
    const l=r.labels[i],h=HORIZONS[i],first=f.decisionAt+h*MIN;
    // Core evaluates close at index i+1+h: its minute closes at decision+h.
    if(!l||l.minutes!==h||!finite(l.returnBps)||!time(l.availableAt)||
      l.availableAt<first||l.availableAt>first+MIN)throw Error("invalid label availability");
  }
  if(labelDigest(r)!==r.labelSha)throw Error("label digest mismatch");
  return Math.max(...r.labels.map(l=>l.availableAt));
}
function validateRows(rows,c,start,end,asOf){
  if(!Array.isArray(rows)||rows.length>MAX)throw Error("receipt budget");
  let previous=-1;
  const days=new Set(),out=[];
  for(const r of rows){
    const mature=validateRow(r,c), t=r.forecast.decisionAt,d=Math.floor(t/DAY);
    if(t<start||t>=end||t<=previous||days.has(d)||mature>=end||mature>=asOf)
      throw Error("duplicate, unordered, overlapping or future observation");
    days.add(d);previous=t;out.push(r);
  }
  return out;
}
function fit(rows,c,asOf){
  configValid(c);
  if(!time(asOf)||asOf<c.holdoutStart||asOf>=c.holdoutEnd)throw Error("outside frozen holdout");
  const samples=validateRows(rows,c,c.calibrationStart,c.holdoutStart,asOf);
  if(samples.length<MIN_DAYS)return null;
  return HORIZONS.map((minutes,i)=>{
    const counts=Array.from({length:5},()=>({n:0,up:0}));
    const errors=[];
    for(const r of samples){
      const p=r.forecast.paths[i],y=r.labels[i].returnBps;
      const b=counts[bin(p.upFraction)];b.n++;b.up+=Number(y>0);
      errors.push(Math.max(0,p.p10Bps-y,y-p.p90Bps));
    }
    errors.sort((a,b)=>a-b);
    const rank=Math.ceil((errors.length+1)*COVERAGE);
    if(rank>errors.length)throw Error("insufficient conformal rank");
    return {minutes,counts,intervalExpansionBps:errors[rank-1]};
  });
}
function apply(f,model){
  return f.paths.map((p,i)=>{
    const m=model[i],b=m.counts[bin(p.upFraction)],e=m.intervalExpansionBps;
    return {minutes:p.minutes,rawUpFraction:p.upFraction,
      // Fixed bins with Beta(1,1) smoothing; no claim of reliable probability for sparse bins.
      calibratedUpFraction:b.n>=MIN_BIN?(b.up+1)/(b.n+2):null,binDays:b.n,
      lowerBps:p.p10Bps-e,upperBps:p.p90Bps+e,nominalCoverage:COVERAGE};
  });
}
function calibrate(f,rows,c){
  try{
    configValid(c);validateForecast(f,c);
    const model=fit(rows,c,f.decisionAt);
    if(!model)return blocked("insufficient_calibration_days");
    return {...blocked("experimental_calibration_only"),decisionAt:f.decisionAt,calibrationDays:rows.length,
      paths:apply(f,model),validated:false};
  }catch(e){return blocked("calibration_input_or_split_invalid");}
}
function assessHoldout(rows,holdout,c,asOf){
  try{
    configValid(c);
    // The calibration model is frozen at the split, and holdout outcomes cannot update it.
    const model=fit(rows,c,c.holdoutStart);
    if(!model||!time(asOf)||asOf<c.holdoutEnd)return blocked("holdout_not_mature_or_calibration_insufficient");
    const sample=validateRows(holdout,c,c.holdoutStart,c.holdoutEnd,asOf);
    if(sample.length<MIN_DAYS)return blocked("insufficient_holdout_days");
    const paths=HORIZONS.map((minutes,i)=>{
      let raw=0,cal=0,rawHit=0,hit=0,rawWidth=0,width=0,n=0;
      for(const r of sample){
        const p=r.forecast.paths[i],q=apply(r.forecast,model)[i],y=r.labels[i].returnBps;
        rawHit+=Number(y>=p.p10Bps&&y<=p.p90Bps);hit+=Number(y>=q.lowerBps&&y<=q.upperBps);
        rawWidth+=p.p90Bps-p.p10Bps;width+=q.upperBps-q.lowerBps;
        if(q.calibratedUpFraction===null)continue;
        const up=Number(y>0);raw+=(p.upFraction-up)**2;cal+=(q.calibratedUpFraction-up)**2;n++;
      }
      return {minutes,holdoutDays:sample.length,pairedProbabilityDays:n,
        pairedRawBrier:n?raw/n:null,pairedCalibratedBrier:n?cal/n:null,
        rawCoverage:rawHit/sample.length,expandedCoverage:hit/sample.length,
        rawMeanWidthBps:rawWidth/sample.length,expandedMeanWidthBps:width/sample.length};
    });
    return {...blocked("descriptive_holdout_only"),calibrationDays:rows.length,holdoutDays:sample.length,paths,validated:false};
  }catch(e){return blocked("holdout_input_or_split_invalid");}
}
export {calibrate,assessHoldout,REVISION,forecastDigest,labelDigest};
