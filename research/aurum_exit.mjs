/* AURUM experimental historical spot-only position exit comparisons. No network, broker, Render or order access. */
const MIN=60000, MAX_HOLD=300, POLICIES=["EXIT_NOW","HOLD_FIXED","HOLD_TRAIL","HOLD_INVALIDATE"];
function validateInput(raw,opts){
  const {source,asOf,entryIndex,reviewIndex,holdMinutes,side,risk,costBps,slippageBps}=opts;
  if(!Array.isArray(raw)||raw.length<61||raw.length>2000||typeof source!=="string"||!source||!Number.isSafeInteger(asOf))throw Error("invalid bounded input");
  if(!["LONG","SHORT"].includes(side)||!Number.isFinite(risk)||risk<=0||![costBps,slippageBps].every(x=>Number.isFinite(x)&&x>=0&&x<=100))throw Error("invalid risk or costs");
  if(!Number.isSafeInteger(entryIndex)||entryIndex<0||!Number.isSafeInteger(reviewIndex)||reviewIndex<entryIndex||!Number.isSafeInteger(holdMinutes)||holdMinutes<30||holdMinutes>MAX_HOLD||reviewIndex+3>entryIndex+holdMinutes-1||entryIndex+holdMinutes>raw.length)throw Error("invalid study indices");
  for(let i=0;i<raw.length;i++){
    const b=raw[i],t=b?.openTime;
    if(b?.instrument!=="XAU/USD"||b.source!==source||b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||!Number.isSafeInteger(t)||t<0||t%MIN||!Number.isSafeInteger(b.availableAt)||b.availableAt<t+MIN||b.availableAt>t+2*MIN||b.availableAt>asOf||![b.open,b.high,b.low,b.close].every(v=>Number.isFinite(v)&&typeof v==="number"&&v>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)||i&&t!==raw[i-1].openTime+MIN)throw Error("invalid original OHLC, observed time, or gap");
  }
}

function stopTarget(b,d,stop,target){
  const adverse=d===1?b.low:b.high,favorable=d===1?b.high:b.low;
  if(d*(adverse-stop)<=0)return {quote:d===1?Math.min(stop,b.open):Math.max(stop,b.open),reason:"stop"};
  if(d*(favorable-target)>=0)return {quote:target,reason:"target"};
  return null;
}

function reviewRules({d,entry,risk,stop,best,current,prior5,prior1,observedMinutes}){
  const favorable=Math.max(0,d*(best-entry)),gain=d*(current-entry);
  let candidate=stop;
  if(favorable>=risk)candidate=d===1?Math.max(stop,entry):Math.min(stop,entry);
  if(favorable>=1.5*risk){
    const trailing=best-d*.75*risk;
    candidate=d===1?Math.max(candidate,trailing):Math.min(candidate,trailing);
  }
  const reversed=Number.isFinite(prior5)&&Number.isFinite(prior1)&&
    favorable-gain>=.75*risk&&d*(current-prior5)<=-.5*risk&&d*(current-prior1)<0;
  const stalled=observedMinutes>=15&&favorable<.25*risk&&gain<0;
  return {nextStop:candidate,invalidate:reversed||stalled,reason:reversed?"giveback_and_reversal":stalled?"stalled_and_adverse":null,observedFavorableR:favorable/risk};
}

function compareExitPolicies(raw,opts){
  validateInput(raw,opts);
  const {entryIndex:e,reviewIndex:r,holdMinutes,side,risk,costBps,slippageBps}=opts;
  const d=side==="LONG"?1:-1,slip=slippageBps/10000,entry=raw[e].open*(1+d*slip),initialStop=entry-d*risk,target=entry+d*2*risk,end=e+holdMinutes-1;
  if(entry<=0||initialStop<=0||target<=0)throw Error("nonpositive model boundary");
  let best=entry;
  for(let j=e;j<=r;j++){
    // This pre-review control uses the same fixed bracket for every arm.
    if(stopTarget(raw[j],d,initialStop,target))return {status:"position_not_open_at_observed_review",productionEligible:false,action:"WAIT",spotOnly:true};
    best=d===1?Math.max(best,raw[j].close):Math.min(best,raw[j].close);
  }
  const snapshot=reviewRules({d,entry,risk,stop:initialStop,best,current:raw[r].close,prior5:r-5>=e?raw[r-5].close:null,prior1:r-1>=e?raw[r-1].close:null,observedMinutes:r-e+1});
  const common={entryPrice:entry,initialStop,target,decisionAt:raw[r].openTime+2*MIN,firstEligibleExecutionAt:raw[r+3].openTime,terminalAt:raw[end].openTime+MIN,snapshot};
  function replay(policy){
    let stop=initialStop,knownBest=best,observed=r-1,previousStop=stop,exit=null,stopUpdates=0;
    for(let j=r+1;j<=end;j++){
      const b=raw[j];
      // Earlier order protection still applies at the open, including gaps.
      if(d*(b.open-stop)<=0){exit={quote:b.open,reason:"gap_stop",j};break;}
      if(d*(b.open-target)>=0){exit={quote:target,reason:"target",j};break;}
      // Deliberately wait until the open one minute after the maximum
      // admitted observed availability timestamp. Never use this bar's close.
      const k=j-3;
      if(k>=r&&policy==="EXIT_NOW"){exit={quote:b.open,reason:"review_exit",j};break;}
      if(k>=r&&(policy==="HOLD_TRAIL"||policy==="HOLD_INVALIDATE")){
        while(observed<k){
          observed++;
          knownBest=d===1?Math.max(knownBest,raw[observed].close):Math.min(knownBest,raw[observed].close);
        }
        const q=reviewRules({d,entry,risk,stop,best:knownBest,current:raw[k].close,prior5:k-5>=e?raw[k-5].close:null,prior1:k-1>=e?raw[k-1].close:null,observedMinutes:k-e+1});
        if(d*(q.nextStop-stop)<0)throw Error("stop loosened");
        if(q.nextStop!==stop){stop=q.nextStop;stopUpdates++;}
        if(d*(stop-previousStop)<0)throw Error("nonmonotone stop");
        previousStop=stop;
        if(d*(b.open-stop)<=0){exit={quote:b.open,reason:"tightened_stop_at_open",j};break;}
        if(policy==="HOLD_INVALIDATE"&&q.invalidate){exit={quote:b.open,reason:q.reason,j};break;}
      }
      const bracket=stopTarget(b,d,stop,target);
      if(bracket){exit={...bracket,j};break;}
      if(j===end)exit={quote:b.close,reason:"time_close_proxy",j};
    }
    if(!exit)throw Error("unsettled virtual position");
    const fill=exit.quote*(1-d*slip);
    const netBps=d*(fill-entry)/entry*10000-costBps*(1+fill/entry);
    return {policy,reason:exit.reason,exitOpenTime:raw[exit.j].openTime,exitPrice:fill,netBps,finalStop:stop,stopUpdates};
  }
  const outcomes=POLICIES.map(replay);
  const now=outcomes[0].netBps;
  return {status:"completed_historical_spot_proxy",action:"WAIT",productionEligible:false,spotOnly:true,...common,outcomes:outcomes.map(x=>({...x,deltaVsExitNowBps:x.netBps-now}))};
}

function summarizePaired(cases){
  if(!Array.isArray(cases)||cases.length>50000)throw Error("bounded paired cases required");
  const days=new Map();
  let skipped=0;
  for(const c of cases){
    if(c?.status==="position_not_open_at_observed_review"){skipped++;continue;}
    if(c?.status!=="completed_historical_spot_proxy"||c.productionEligible!==false||c.spotOnly!==true||!Number.isSafeInteger(c.decisionAt)||!Array.isArray(c.outcomes)||c.outcomes.length!==POLICIES.length||c.outcomes.some((o,i)=>o.policy!==POLICIES[i]||!Number.isFinite(o.netBps)))throw Error("invalid paired case");
    const day=Math.floor(c.decisionAt/86400000);
    if(days.has(day))throw Error("preselect at most one paired case per UTC day");
    days.set(day,c.outcomes.map(o=>o.netBps-c.outcomes[0].netBps));
  }
  const n=days.size;
  if(n<20)return {status:"insufficient_distinct_days",distinctDays:n,skipped,action:"WAIT",productionEligible:false};
  const values=[...days.values()];
  const results=POLICIES.map((policy,i)=>{
    const a=values.map(v=>v[i]),mean=a.reduce((s,x)=>s+x,0)/n,sd=Math.sqrt(a.reduce((s,x)=>s+(x-mean)**2,0)/(n-1));
    const lowerScore=mean-2*sd/Math.sqrt(n);
    return {policy,meanDeltaBps:mean,conservativeScoreBps:lowerScore,betterThanExitFraction:a.filter(x=>x>0).length/n};
  });
  return {status:"descriptive_paired_historical_proxy",distinctDays:n,skipped,results,action:"WAIT",productionEligible:false,calibrated:false};
}
export {MIN,POLICIES,reviewRules,compareExitPolicies,summarizePaired};
