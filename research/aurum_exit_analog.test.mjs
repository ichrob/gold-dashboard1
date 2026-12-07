import assert from 'node:assert/strict';
import {MIN,DAY} from './aurum_shadow.mjs';
import {compareExitPolicies} from './aurum_exit.mjs';
import {observePosition,historicalCase,evaluateExitAnalogs,digestObservation,digestLabel} from './aurum_exit_analog.mjs';
const source="SYNTHETIC_TEST",sha=x=>x.repeat(64);
const c={source,modelSha:sha("a"),protocolSha:sha("b"),costBps:.1,slippageBps:.1,asOf:100*DAY+62*MIN};
function fixture(day,side="LONG",trend=.05){
  const raw=Array.from({length:110},(_,i)=>{
    const openTime=day*DAY+i*MIN,p=2000+Math.max(0,i-60)*trend*(side==="LONG"?1:-1);
    return {instrument:"XAU/USD",source,openTime,availableAt:openTime+MIN+1000,isOpen:false,open:p,high:p+.1,low:p-.1,close:p};
  });
  return {raw,o:{side,entryIndex:45,reviewIndex:60,holdMinutes:60,risk:1,recordedAt:day*DAY+62*MIN,asOf:(day+1)*DAY}};
}
function make(day,side="LONG",trend=.05){const {raw,o}=fixture(day,side,trend);return historicalCase(raw,o,c);}
const cases=Array.from({length:60},(_,i)=>make(i+1));
const {raw,o}=fixture(100),current=observePosition(raw.slice(0,61),o,c);
let n=0;function check(a,b){assert.deepEqual(a,b);n++;}
check(current.status,"observed_spot_proxy_position");check(current.productionEligible,false);
check(current.digest,digestObservation(current));
const orig=compareExitPolicies(raw,{...c,...o});
check(current.snapshot,orig.snapshot);
check(cases[0].labelSha,digestLabel(cases[0]));
check(historicalCase(raw,o,c).observation.digest,current.digest);
check(historicalCase(raw.map((b,i)=>i>60?{...b,open:b.open+1,high:b.high+1,low:b.low+1,close:b.close+1}:b),o,c).observation.digest,current.digest);
const result=await evaluateExitAnalogs(current,cases,c);
check(result.status,"experimental_exit_analog_only");check(result.action,"WAIT");check(result.productionEligible,false);check(result.distinctDays,48);
check(result.choices.length,4);check(result.shadowPolicy,"HOLD_FIXED");
check((await evaluateExitAnalogs(current,cases.slice(0,19),c)).status,"insufficient_distinct_exit_days");
check((await evaluateExitAnalogs(current,cases.map((_,i)=>make(i+1,"SHORT")),c)).distinctDays,0);
check((await evaluateExitAnalogs(current,[...cases,cases[0]],c)).status,"exit_analog_input_or_provenance_invalid");
let bad=structuredClone(cases);bad[0].outcomes[0].netBps+=1;
check((await evaluateExitAnalogs(current,bad,c)).status,"exit_analog_input_or_provenance_invalid");
bad=structuredClone(cases);bad[0].matureAt=current.decisionAt;bad[0].labelSha=digestLabel(bad[0]);
check((await evaluateExitAnalogs(current,bad,c)).status,"exit_analog_input_or_provenance_invalid");
bad=structuredClone(cases);bad[0].observation.vector[0]=.8;
check((await evaluateExitAnalogs(current,bad,c)).status,"exit_analog_input_or_provenance_invalid");
assert.throws(()=>observePosition(raw.slice(0,61),{...o,recordedAt:o.recordedAt+MIN},c));n++;
const closed=raw.slice(0,61);closed[60]={...closed[60],low:1998};
check(observePosition(closed,o,c).status,"position_not_open_at_observed_review");
const short=fixture(100,"SHORT");
check(observePosition(short.raw.slice(0,61),short.o,c).side,"SHORT");
check((await evaluateExitAnalogs(current,cases,{...c,costBps:.2})).status,"exit_analog_input_or_provenance_invalid");
async function* stream(){yield* cases;}
check(await evaluateExitAnalogs(current,stream(),c),result);
check((await evaluateExitAnalogs(current,cases,{...c,asOf:c.asOf-1})).status,"exit_analog_input_or_provenance_invalid");
check((await evaluateExitAnalogs(current,cases,{...c,asOf:c.asOf+MIN})).status,"exit_analog_input_or_provenance_invalid");
bad=structuredClone(cases);bad[0].observation.snapshot.nextStop+=1;
check((await evaluateExitAnalogs(current,bad,c)).status,"exit_analog_input_or_provenance_invalid");
console.log("AURUM exit analog assertions passed:",n);
