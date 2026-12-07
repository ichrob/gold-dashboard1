/* Isolated spot-proxy exit analog experiment, never manages live positions. */
import {createHash} from 'node:crypto';
import {MIN,DAY,validateSession} from './aurum_shadow.mjs';
import {POLICIES,reviewRules,compareExitPolicies} from './aurum_exit.mjs';
const VERSION="aurum-exit-analog-v1",MAX_CASES=50000,MAX_DAYS=48,MIN_DAYS=20;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const hash=x=>createHash("sha256").update(JSON.stringify(x),"utf8").digest("hex");
const stop=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false,spotOnly:true});
const digestObservation=o=>hash([VERSION,o.source,o.modelSha,o.protocolSha,o.inputSha,o.decisionAt,o.recordedAt,
  o.entryAt,o.terminalAt,o.side,o.holdMinutes,o.costBps,o.slippageBps,o.vector,o.snapshot]);
const digestLabel=r=>hash([VERSION,r.observation.digest,r.matureAt,r.outcomes.map(x=>[x.policy,x.netBps])]);
function modelConfig(c){
  if(!c||typeof c.source!=="string"||!c.source||!sha(c.modelSha)||!sha(c.protocolSha)||
    ![c.costBps,c.slippageBps].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>=0&&v<=100))
    throw Error("frozen original research configuration required");
}
function observePosition(prefix,o,c){
  modelConfig(c);validateSession(prefix,c.source);
  const r=prefix.length-1,e=o.entryIndex,d=o.side==="LONG"?1:-1;
  if(!["LONG","SHORT"].includes(o.side)||!Number.isFinite(o.risk)||o.risk<=0||
    !Number.isSafeInteger(e)||e<0||e>r||!Number.isSafeInteger(o.holdMinutes)||o.holdMinutes<30||o.holdMinutes>300||
    r+3>e+o.holdMinutes-1)throw Error("invalid observed position");
  const at=prefix[r].openTime+2*MIN;
  if(!Number.isSafeInteger(o.recordedAt)||o.recordedAt<at||o.recordedAt>=at+MIN||
     prefix.some(b=>b.availableAt>o.recordedAt))throw Error("original position observation unavailable");
  const entry=prefix[e].open*(1+d*c.slippageBps/10000),risk=o.risk;
  const initialStop=entry-d*risk,target=entry+d*2*risk;
  if(Math.min(entry,initialStop,target)<=0)throw Error("invalid model bracket");
  let best=entry;
  for(let i=e;i<=r;i++){
    const b=prefix[i],adverse=d===1?b.low:b.high,favorable=d===1?b.high:b.low;
    if(d*(adverse-initialStop)<=0||d*(favorable-target)>=0)return stop("position_not_open_at_observed_review");
    best=d===1?Math.max(best,b.close):Math.min(best,b.close);
  }
  const current=prefix[r].close,prior5=r-5>=e?prefix[r-5].close:null,prior1=r-1>=e?prefix[r-1].close:null;
  const favorable=Math.max(0,d*(best-entry)),gain=d*(current-entry);
  const snapshot=reviewRules({d,entry,risk,stop:initialStop,best,current,prior5,prior1,observedMinutes:r-e+1});
  // Not enough observed position history for these features is not imputed.
  if(prior5===null||prior1===null)return stop("insufficient_position_warmup");
  const vector=[Math.tanh(gain/risk),Math.tanh(favorable/risk),Math.tanh((favorable-gain)/risk),
    (r-e+1)/o.holdMinutes,Math.tanh(d*(current-prior1)/risk),Math.tanh(d*(current-prior5)/risk),
    Math.tanh(1000*risk/entry)];
  const inputSha=hash([VERSION,e,o.side,o.risk,o.holdMinutes,prefix.map(b=>[b.instrument,b.source,b.openTime,b.availableAt,b.open,b.high,b.low,b.close])]);
  const observation={version:VERSION,status:"observed_spot_proxy_position",productionEligible:false,spotOnly:true,
    source:c.source,modelSha:c.modelSha,protocolSha:c.protocolSha,inputSha,decisionAt:at,recordedAt:o.recordedAt,
    entryAt:prefix[e].openTime,terminalAt:prefix[e].openTime+o.holdMinutes*MIN,side:o.side,
    holdMinutes:o.holdMinutes,costBps:c.costBps,slippageBps:c.slippageBps,vector,snapshot};
  observation.digest=digestObservation(observation);
  return observation;
}
function validateObservation(o,c){
  modelConfig(c);
  if(!o||o.version!==VERSION||o.status!=="observed_spot_proxy_position"||o.productionEligible!==false||o.spotOnly!==true||
    o.source!==c.source||o.modelSha!==c.modelSha||o.protocolSha!==c.protocolSha||o.costBps!==c.costBps||o.slippageBps!==c.slippageBps||
    !sha(o.inputSha)||!sha(o.digest)||!["LONG","SHORT"].includes(o.side)||
    ![o.decisionAt,o.recordedAt,o.entryAt,o.terminalAt,o.holdMinutes].every(Number.isSafeInteger)||
    o.entryAt<0||o.entryAt%MIN||o.decisionAt%MIN||o.holdMinutes<30||o.holdMinutes>300||
    o.recordedAt<o.decisionAt||o.recordedAt>=o.decisionAt+MIN||o.decisionAt<o.entryAt+7*MIN||
    o.terminalAt!==o.entryAt+o.holdMinutes*MIN||o.decisionAt+2*MIN>o.terminalAt||
    !Array.isArray(o.vector)||o.vector.length!==7||o.vector.some(x=>!Number.isFinite(x)||Math.abs(x)>1)||
    o.digest!==digestObservation(o))throw Error("invalid observed position receipt");
}
function historicalCase(raw,o,c){
  const r=o.reviewIndex;
  if(!Number.isSafeInteger(r)||r<60||r>=raw.length)throw Error("invalid review prefix");
  const observation=observePosition(raw.slice(0,r+1),o,c);
  if(observation.status!=="observed_spot_proxy_position")return observation;
  const replay=compareExitPolicies(raw,{source:c.source,asOf:o.asOf,entryIndex:o.entryIndex,reviewIndex:r,
    holdMinutes:o.holdMinutes,side:o.side,risk:o.risk,costBps:c.costBps,slippageBps:c.slippageBps});
  if(replay.status!=="completed_historical_spot_proxy"||replay.decisionAt!==observation.decisionAt||
     replay.terminalAt!==observation.terminalAt||JSON.stringify(replay.snapshot)!==JSON.stringify(observation.snapshot))
    throw Error("original exit review disagreement");
  const matureAt=raw[o.entryIndex+o.holdMinutes-1].availableAt;
  const row={observation,matureAt,outcomes:replay.outcomes.map(x=>({policy:x.policy,netBps:x.netBps}))};
  return {...row,labelSha:digestLabel(row)};
}
function validCase(r,c,current){
  validateObservation(r?.observation,c);
  const o=r.observation;
  if(!Number.isSafeInteger(r.matureAt)||r.matureAt<o.terminalAt||r.matureAt>o.terminalAt+MIN||
    r.matureAt>=current.decisionAt||!Array.isArray(r.outcomes)||r.outcomes.length!==POLICIES.length||
    r.outcomes.some((x,i)=>x.policy!==POLICIES[i]||!Number.isFinite(x.netBps))||
    !sha(r.labelSha)||r.labelSha!==digestLabel(r))throw Error("unmatured or conflicting exit label");
}
const dist=(a,b)=>Math.sqrt(a.reduce((s,x,i)=>s+(x-b[i])**2,0)/a.length);
const quantile=(a,q)=>[...a].sort((a,b)=>a-b)[Math.floor((a.length-1)*q)];
async function evaluateExitAnalogs(current,rows,c){
  try{
    validateObservation(current,c);
    if(!Number.isSafeInteger(c.asOf)||c.asOf<current.recordedAt||c.asOf>=current.decisionAt+MIN)throw Error("current observation stale or not issued");
    const candidates=new Map();let prev=-1,count=0;
    const better=(a,b)=>a.distance<b.distance||a.distance===b.distance&&a.row.observation.decisionAt<b.row.observation.decisionAt;
    for await(const row of rows){
      if(++count>MAX_CASES)throw Error("bounded exit stream");
      validCase(row,c,current);
      const o=row.observation,day=Math.floor(o.decisionAt/DAY);
      if(o.decisionAt<=prev)throw Error("unordered or repeated historical position");
      prev=o.decisionAt;
      if(day>=Math.floor(current.decisionAt/DAY)||o.side!==current.side||o.holdMinutes!==current.holdMinutes)continue;
      const distance=dist(o.vector,current.vector);
      if(distance>.25)continue;
      const next={row,distance},old=candidates.get(day);
      if(old){if(better(next,old))candidates.set(day,next);continue;}
      if(candidates.size<MAX_DAYS){candidates.set(day,next);continue;}
      let worst;
      for(const x of candidates.values())if(!worst||better(worst,x))worst=x;
      if(better(next,worst)){candidates.delete(Math.floor(worst.row.observation.decisionAt/DAY));candidates.set(day,next);}
    }
    const samples=[...candidates.values()].map(x=>x.row),n=samples.length;
    if(n<MIN_DAYS)return {...stop("insufficient_distinct_exit_days"),distinctDays:n};
    const choices=POLICIES.map((policy,i)=>{
      const deltas=samples.map(x=>x.outcomes[i].netBps-x.outcomes[0].netBps);
      const mean=deltas.reduce((s,x)=>s+x,0)/n;
      const sd=Math.sqrt(deltas.reduce((s,x)=>s+(x-mean)**2,0)/(n-1));
      return {policy,meanDeltaBps:mean,p10DeltaBps:quantile(deltas,.1),medianDeltaBps:quantile(deltas,.5),
        p90DeltaBps:quantile(deltas,.9),betterThanExitFraction:deltas.filter(x=>x>0).length/n,
        conservativeScoreBps:mean-2*sd/Math.sqrt(n)-.25*Math.max(0,-quantile(deltas,.1))};
    });
    choices.sort((a,b)=>b.conservativeScoreBps-a.conservativeScoreBps||POLICIES.indexOf(a.policy)-POLICIES.indexOf(b.policy));
    return {...stop("experimental_exit_analog_only"),decisionAt:current.decisionAt,distinctDays:n,
      choices,shadowPolicy:choices[0].conservativeScoreBps>0?choices[0].policy:"EXIT_NOW",validated:false,calibrated:false};
  }catch(e){return stop("exit_analog_input_or_provenance_invalid");}
}
export {observePosition,historicalCase,evaluateExitAnalogs,digestObservation,digestLabel,validateObservation,validCase,VERSION};
