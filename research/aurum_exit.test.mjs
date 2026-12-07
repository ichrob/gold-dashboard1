import {MIN,compareExitPolicies,summarizePaired} from './aurum_exit.mjs';
function selfTest(){
  let count=0;
  const check=(value,msg)=>{if(!value)throw Error(msg);count++;};
  function fixture(day=1,d=1){
    return Array.from({length:100},(_,i)=>{
      let delta=i<20?0:i<30?(i-20)*.16:i<42?1.6-(i-30)*.07:.76+(i-42)*.008;
      const close=2000+d*delta,open=i===0?close:2000+d*(i-1<20?0:i-1<30?(i-21)*.16:i-1<42?1.6-(i-31)*.07:.76+(i-43)*.008);
      const t=day*86400000+i*MIN;
      return {instrument:"XAU/USD",source:"SYNTHETIC_TEST",openTime:t,availableAt:t+MIN+1000,isOpen:false,open,close,high:Math.max(open,close)+.015,low:Math.min(open,close)-.015};
    });
  }
  const raw=fixture(),opts={source:"SYNTHETIC_TEST",entryIndex:20,reviewIndex:29,holdMinutes:60,side:"LONG",risk:1,costBps:.1,slippageBps:0,asOf:2*86400000};
  const a=compareExitPolicies(raw,opts);
  check(a.status==="completed_historical_spot_proxy"&&a.action==="WAIT"&&!a.productionEligible,"shadow only");
  check(a.outcomes.length===4&&a.outcomes[0].deltaVsExitNowBps===0,"four paired arms");
  check(a.firstEligibleExecutionAt===raw[32].openTime,"causal delayed execution");
  check(a.outcomes[0].exitOpenTime===raw[32].openTime,"exit not earlier");
  check(a.outcomes[2].finalStop>=a.initialStop&&a.outcomes[2].stopUpdates>0,"long tightening");
  const short=compareExitPolicies(fixture(1,-1),{...opts,side:"SHORT"});
  check(short.outcomes[2].finalStop<=short.initialStop&&short.outcomes[2].stopUpdates>0,"short tightening");
  check(a.outcomes[3].reason==="giveback_and_reversal"||a.outcomes[3].reason==="stop"||a.outcomes[3].reason==="tightened_stop_at_open","dynamic protective exit");
  const later=raw.map((b,i)=>i===50?{...b,high:b.high+15}:b);
  check(JSON.stringify(a.snapshot)===JSON.stringify(compareExitPolicies(later,opts).snapshot),"future changes cannot alter review");
  const gap=raw.map((b,i)=>i===30?{...b,open:1995,close:1995,low:1994,high:1996}:b);
  const g=compareExitPolicies(gap,opts);
  check(g.outcomes.every(o=>o.reason==="gap_stop"&&o.exitPrice===1995),"gap stop overrides delayed actions");
  const ambiguous=raw.map((b,i)=>i===30?{...b,low:1998,high:2003}:b);
  check(compareExitPolicies(ambiguous,opts).outcomes.every(o=>o.reason==="stop"),"same-bar ambiguity stop first");
  const stopped=raw.map((b,i)=>i===25?{...b,low:1998}:b);
  check(compareExitPolicies(stopped,opts).status==="position_not_open_at_observed_review","cannot resurrect closed trade");
  check(compareExitPolicies(raw,{...opts,costBps:1}).outcomes[0].netBps<a.outcomes[0].netBps,"fees deducted");
  check(compareExitPolicies(raw,{...opts,slippageBps:.1}).outcomes[0].netBps<a.outcomes[0].netBps,"adverse slippage");
  for(const [rows,parameters] of [[raw.filter((_,i)=>i!==10),opts],[raw,{...opts,asOf:raw.at(-1).openTime}],[raw,{...opts,reviewIndex:79}],[raw.map((b,i)=>i===30?{...b,availableAt:b.openTime+3*MIN}:b),opts]]){
    let failed=false;try{compareExitPolicies(rows,parameters)}catch(e){failed=true}check(failed,"fail closed");
  }
  check(summarizePaired([a]).status==="insufficient_distinct_days","minimum sample");
  let failed=false;try{summarizePaired([a,a])}catch(e){failed=true}check(failed,"duplicate UTC day");
  const sample=Array.from({length:20},(_,i)=>compareExitPolicies(fixture(i+1),{...opts,asOf:22*86400000}));
  const summary=summarizePaired(sample);
  check(summary.distinctDays===20&&summary.calibrated===false&&summary.results[0].meanDeltaBps===0,"paired descriptive only");
  check(JSON.stringify(a)===JSON.stringify(compareExitPolicies(raw,opts)),"deterministic replay");
  return count;
}
console.log('AURUM exit assertions passed: '+selfTest());
