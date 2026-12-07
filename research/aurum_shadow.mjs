/* AURUM shadow-only experimental spot model. No network, no Render, no broker. */
const VERSION="aurum-shadow-v1", MIN=60000, DAY=86400000, HORIZONS=[1,5,15,30,60,120,300], HOLDS=[30,60,120,300], MAX_SESSION=2000, MAX_RECORDS=12000, MAX_NEIGHBORS=48, MIN_DAYS=20;
const ACTIONS=[{"side":"LONG","mode":"NOW"},{"side":"LONG","mode":"WAIT5"},{"side":"LONG","mode":"WAIT10"},{"side":"LONG","mode":"WAIT15"},{"side":"LONG","mode":"PULLBACK"},{"side":"LONG","mode":"BREAKOUT"},{"side":"SHORT","mode":"NOW"},{"side":"SHORT","mode":"WAIT5"},{"side":"SHORT","mode":"WAIT10"},{"side":"SHORT","mode":"WAIT15"},{"side":"SHORT","mode":"PULLBACK"},{"side":"SHORT","mode":"BREAKOUT"},{"side":"NONE","mode":"NO_TRADE"}];
function validateSession(raw,source) {
  if(!Array.isArray(raw)||raw.length<61||raw.length>MAX_SESSION||typeof source!=="string"||!source||source.length>100) throw Error("bounded single-source session required");
  for(let i=0;i<raw.length;i++){
    const b=raw[i],t=b?.openTime;
    if(b?.instrument!=="XAU/USD"||b.source!==source||b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||!Number.isSafeInteger(t)||t<0||t%MIN!==0||!Number.isSafeInteger(b.availableAt)||b.availableAt<t+MIN||b.availableAt>t+2*MIN||![b.open,b.high,b.low,b.close].every(p=>typeof p==="number"&&Number.isFinite(p)&&p>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)||i>0&&t!==raw[i-1].openTime+MIN)throw Error("invalid original/revision timing, mixed source, OHLC or gap");
  }
}

function state(raw,i){
  const c=raw[i].close;
  let atr=0;
  for(let j=i-13;j<=i;j++){const b=raw[j],p=raw[j-1].close;atr+=Math.max(b.high-b.low,Math.abs(b.high-p),Math.abs(b.low-p))/14;}
  if(!(atr>0))return null;
  const returns=[1,5,15,30,60].map(k=>Math.tanh((c-raw[i-k].close)/(atr*Math.sqrt(k))));
  const range=raw.slice(i-29,i+1);
  const low=Math.min(...range.map(b=>b.low)), high=Math.max(...range.map(b=>b.high));
  const location=high>low?2*(c-low)/(high-low)-1:0;
  let traveled=0;for(let j=i-29;j<=i;j++)traveled+=Math.abs(raw[j].close-raw[j-1].close);
  const efficiency=traveled?Math.abs(c-raw[i-30].close)/traveled:0;
  const phase=(raw[i].openTime%DAY)/DAY*2*Math.PI;
  return {atr,vector:[...returns,location,efficiency,Math.tanh(1000*atr/c),Math.sin(phase)*.25,Math.cos(phase)*.25],maturity:Math.abs(returns[3])>.85&&Math.abs(returns[0])<.2?"POSSIBLE_EXHAUSTION":efficiency>.55?"DIRECTIONAL":"UNCERTAIN"};
}

function simulate(raw,i,atr,action,hold,costBps){
  if(action.side==="NONE")return {net:0,entered:false,exit:"no_trade",mae:0,mfe:0};
  const d=action.side==="LONG"?1:-1,anchor=raw[i].close;
  let entry=i+3, end=i+2+hold;
  if(action.mode.startsWith("WAIT"))entry+=Number(action.mode.slice(4));
  if(action.mode==="PULLBACK"||action.mode==="BREAKOUT"){
    entry=-1;
    for(let j=i+2;j<=i+16;j++){
      const displacement=d*(raw[j].close-anchor)/atr;
      if(action.mode==="PULLBACK"?displacement<=-.5:displacement>=.5){entry=j+3;break;}
    }
  }
  // Same decision-to-terminal horizon for paired alternatives; a delayed trade
  // cannot use a longer future window. No entry means zero return, not a win.
  if(entry<0||entry>end)return {net:0,entered:false,exit:"unfilled",mae:0,mfe:0};
  const p=raw[entry].open,stop=p-d*atr,target=p+d*2*atr;
  let exit=raw[end].close,reason="time",mae=0,mfe=0;
  for(let j=entry;j<=end;j++){
    const b=raw[j],adverse=d===1?b.low:b.high,favorable=d===1?b.high:b.low;
    if(d*(adverse-stop)<=0){
      // Do not count unknown favorable excursion inside ambiguous stop bar.
      exit=d===1?Math.min(stop,b.open):Math.max(stop,b.open);
      mae=Math.min(mae,d*(exit-p)/p*10000);reason="stop";break;
    }
    mae=Math.min(mae,d*(adverse-p)/p*10000);
    if(d*(favorable-target)>=0){exit=target;mfe=Math.max(mfe,d*(target-p)/p*10000);reason="target";break;}
    mfe=Math.max(mfe,d*(favorable-p)/p*10000);
  }
  return {net:d*(exit-p)/p*10000-costBps*(1+exit/p),entered:true,exit:reason,mae,mfe};
}

function sessionRecords(raw,{source,asOf,costBps}){
  validateSession(raw,source);
  if(!Number.isSafeInteger(asOf)||raw[raw.length-1].availableAt>asOf||!Number.isFinite(costBps)||costBps<0||costBps>100)throw Error("historical as-of and per-side cost required");
  const records=[];
  for(let i=60;i+302<raw.length;i++){
    if(raw[i].openTime%(60*MIN)!==0)continue;
    const s=state(raw,i);if(!s)continue;
    const start=raw[i].openTime+2*MIN, mature=raw[i+302].availableAt;
    if(mature>asOf)continue;
    const changes=HORIZONS.map(h=>(raw[i+1+h].close/raw[i].close-1)*10000);
    const outcomes=HOLDS.map(h=>ACTIONS.map(a=>simulate(raw,i,s.atr,a,h,costBps)));
    records.push({version:VERSION,source,decisionAt:start,matureAt:mature,day:Math.floor(start/DAY),costBps,vector:s.vector,changes,outcomes});
  }
  return records;
}

function validateRecord(r,source,costBps,cutoff){
  if(r?.version!==VERSION||r.source!==source||r.costBps!==costBps||!Number.isSafeInteger(r.decisionAt)||r.decisionAt%MIN||r.day!==Math.floor(r.decisionAt/DAY)||!Number.isSafeInteger(r.matureAt)||r.matureAt<r.decisionAt+300*MIN||r.matureAt>=cutoff||!Array.isArray(r.vector)||r.vector.length!==10||!r.vector.every(x=>Number.isFinite(x)&&Math.abs(x)<=1)||!Array.isArray(r.changes)||r.changes.length!==HORIZONS.length||!r.changes.every(Number.isFinite)||!Array.isArray(r.outcomes)||r.outcomes.length!==HOLDS.length)throw Error("invalid or future training record");
  for(const row of r.outcomes){if(!Array.isArray(row)||row.length!==ACTIONS.length)throw Error("invalid action matrix");for(const o of row){if(!o||!Number.isFinite(o.net)||!Number.isFinite(o.mae)||!Number.isFinite(o.mfe)||typeof o.entered!=="boolean"||(!o.entered&&o.net!==0))throw Error("invalid outcome");}}
}

function quantile(values,q){const a=[...values].sort((a,b)=>a-b);return a[Math.floor((a.length-1)*q)];}

function evaluate(raw,records,{source,asOf,costBps}){
  // This module is deliberately shadow-only. No API, orders, database or network.
  const blocked=reason=>({version:VERSION,action:"WAIT",shadowAction:"WAIT",productionEligible:false,reason});
  if(!Number.isSafeInteger(asOf)||!Number.isFinite(costBps)||costBps<0||costBps>100||!Array.isArray(records)||records.length>MAX_RECORDS)return blocked("invalid_budget_or_clock");
  try{validateSession(raw,source);}catch(e){return blocked("invalid_market_input");}
  const i=raw.length-1,b=raw[i],decision=b.openTime+2*MIN;
  if(asOf<decision||asOf>=decision+MIN||b.availableAt>asOf)return blocked("stale_or_unavailable");
  const s=state(raw,i);if(!s)return blocked("zero_volatility");
  const byDay=new Map(),seen=new Set();
  for(const r of records){
    try{validateRecord(r,source,costBps,decision);}catch(e){return blocked("training_provenance_or_time_invalid");}
    if(seen.has(r.decisionAt))return blocked("duplicate_training_decision");
    seen.add(r.decisionAt);
    if(r.day>=Math.floor(decision/DAY))continue; // no overlapping current day
    const distance=Math.sqrt(r.vector.reduce((sum,x,j)=>sum+(x-s.vector[j])**2,0)/s.vector.length);
    if(distance>.35)continue;
    const old=byDay.get(r.day);
    if(!old||distance<old.distance||distance===old.distance&&r.decisionAt<old.r.decisionAt)byDay.set(r.day,{r,distance});
  }
  const neighbors=[...byDay.values()].sort((a,b)=>a.distance-b.distance||a.r.decisionAt-b.r.decisionAt).slice(0,MAX_NEIGHBORS).map(x=>x.r);
  return summarizeNeighbors(s,neighbors,decision,costBps);
}

// Shared descriptive scoring for already causally selected, independently validated neighbors.
function summarizeNeighbors(s,neighbors,decision,costBps){
  const blocked=reason=>({version:VERSION,action:"WAIT",shadowAction:"WAIT",productionEligible:false,reason});
  if(neighbors.length<MIN_DAYS)return {...blocked("insufficient_distinct_similar_days"),distinctDays:neighbors.length};
  const paths=HORIZONS.map((minutes,h)=>{const values=neighbors.map(r=>r.changes[h]);return {minutes,upFraction:values.filter(v=>v>0).length/values.length,p10Bps:quantile(values,.1),medianBps:quantile(values,.5),p90Bps:quantile(values,.9)};});
  const alternatives=[];
  for(let h=0;h<HOLDS.length;h++)for(let a=0;a<ACTIONS.length;a++){
    const outcomes=neighbors.map(r=>r.outcomes[h][a]);
    const stress=outcomes.map(o=>o.net-(o.entered?2*costBps:0));
    const mean=stress.reduce((sum,v)=>sum+v,0)/stress.length;
    const variance=stress.reduce((sum,v)=>sum+(v-mean)**2,0)/(stress.length-1);
    // Conservative ranking heuristic, NOT a calibrated confidence interval.
    const score=mean-2*Math.sqrt(variance/stress.length)-.25*Math.max(0,-quantile(stress,.1));
    alternatives.push({...ACTIONS[a],holdMinutes:HOLDS[h],scoreBps:score,stressMeanBps:mean,tailP10Bps:quantile(stress,.1),filledFraction:outcomes.filter(o=>o.entered).length/outcomes.length});
  }
  alternatives.sort((a,b)=>b.scoreBps-a.scoreBps||a.holdMinutes-b.holdMinutes||a.side.localeCompare(b.side)||a.mode.localeCompare(b.mode));
  const best=alternatives[0];
  return {version:VERSION,action:"WAIT",productionEligible:false,reason:"unvalidated_spot_shadow_only",shadowAction:best.scoreBps>0&&best.mode==="NOW"?best.side:"WAIT",decisionAt:decision,invalidAfter:decision+MIN,distinctDays:neighbors.length,paths,maturity:s.maturity,alternatives,bestAlternative:best,waitAdvantageBps:Math.max(0,...alternatives.filter(a=>a.mode!=="NOW").map(a=>a.scoreBps))-Math.max(0,...alternatives.filter(a=>a.mode==="NOW").map(a=>a.scoreBps))};
}
export {VERSION,MIN,DAY,HORIZONS,HOLDS,ACTIONS,sessionRecords,evaluate,simulate,validateSession,validateRecord,state,summarizeNeighbors};
