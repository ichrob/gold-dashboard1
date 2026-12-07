/* Pure bounded external streaming; validates every record; no data acquisition or Render access. */
import {VERSION,MIN,DAY,validateSession,validateRecord,state,evaluate} from './aurum_shadow.mjs';
const MAX_STREAM=50000, MAX_SELECTED=48;
async function selectNearest(records,target,cutoff,validate){
  const selected=new Map();
  let previous=-1,count=0;
  const better=(a,b)=>a.distance<b.distance||a.distance===b.distance&&a.record.decisionAt<b.record.decisionAt;
  for await(const record of records){
    if(++count>MAX_STREAM)throw Error("stream record budget exceeded");
    validate(record);
    if(record.decisionAt<=previous)throw Error("unordered or duplicate training input");
    previous=record.decisionAt;
    if(record.day>=Math.floor(cutoff/DAY))continue;
    const distance=Math.sqrt(record.vector.reduce((sum,x,j)=>sum+(x-target[j])**2,0)/target.length);
    if(!Number.isFinite(distance)||distance>.35)continue;
    const candidate={record,distance},old=selected.get(record.day);
    if(old){if(better(candidate,old))selected.set(record.day,candidate);continue;}
    if(selected.size<MAX_SELECTED){selected.set(record.day,candidate);continue;}
    let worst;
    for(const e of selected.values())if(!worst||better(worst,e))worst=e;
    if(better(candidate,worst)){selected.delete(worst.record.day);selected.set(record.day,candidate);}
  }
  return [...selected.values()].sort((a,b)=>a.distance-b.distance||a.record.decisionAt-b.record.decisionAt).map(e=>e.record);
}

async function evaluateStream(raw,records,{source,asOf,costBps}){
  const blocked=reason=>({version:VERSION,action:"WAIT",shadowAction:"WAIT",productionEligible:false,reason});
  try{
    validateSession(raw,source);
    const decision=raw.at(-1).openTime+2*MIN;
    if(!Number.isSafeInteger(asOf)||asOf<decision||asOf>=decision+MIN||!Number.isFinite(costBps)||costBps<0||costBps>100)return blocked("invalid_clock_or_cost");
    const s=state(raw,raw.length-1);if(!s)return blocked("zero_volatility");
    const nearest=await selectNearest(records,s.vector,decision,r=>validateRecord(r,source,costBps,decision));
    return evaluate(raw,nearest,{source,asOf,costBps});
  }catch(e){return blocked("training_stream_or_market_invalid");}
}
export {selectNearest,evaluateStream};
