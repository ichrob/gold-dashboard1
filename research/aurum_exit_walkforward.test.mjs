import assert from 'node:assert/strict';
import {MIN,DAY} from './aurum_shadow.mjs';
import {historicalCase,digestLabel} from './aurum_exit_analog.mjs';
import {exitWalkForward,scheduleDigest} from './aurum_exit_walkforward.mjs';
const source="SYNTHETIC_TEST",sha=x=>x.repeat(64),clockMinute=62,at=day=>day*DAY+clockMinute*MIN;
const expected=Array.from({length:65},(_,i)=>at(i+30));
const c={source,modelSha:sha("a"),protocolSha:sha("b"),costBps:.1,slippageBps:.1,
  developmentStart:30*DAY,holdoutStart:60*DAY,holdoutEnd:95*DAY,asOf:100*DAY,
  clockMinute,expectedDecisionAts:expected,scheduleSha:scheduleDigest(expected)};
function event(day){
  const raw=Array.from({length:110},(_,i)=>{
    const openTime=day*DAY+i*MIN,p=2000+Math.max(0,i-60)*.05;
    return {instrument:"XAU/USD",source,openTime,availableAt:openTime+MIN+1000,isOpen:false,open:p,high:p+.1,low:p-.1,close:p};
  });
  const row=historicalCase(raw,{side:"LONG",entryIndex:45,reviewIndex:60,holdMinutes:60,risk:1,
    recordedAt:at(day),asOf:(day+1)*DAY},c);
  return {decisionAt:at(day),status:"observed_spot_proxy_position",row};
}
const events=Array.from({length:94},(_,i)=>event(i+1));
let n=0;const check=(a,b)=>{assert.deepEqual(a,b);n++;};
const r=await exitWalkForward(events,c);
check(r.status,"descriptive_exit_walkforward_only");check(r.productionEligible,false);check(r.action,"WAIT");
check(r.development.paired,30);check(r.holdout.paired,35);check(r.holdout.selected.HOLD_FIXED,35);
check(r.holdout.betterFraction,1);check(r.holdoutFrozen,true);check(r.productReturnsVerified,false);
const cfg={...c,expectedDecisionAts:expected.filter(t=>t!==at(60))};cfg.scheduleSha=scheduleDigest(cfg.expectedDecisionAts);
const a=await exitWalkForward(events,cfg),changed=structuredClone(events);
changed[59].row.outcomes=changed[59].row.outcomes.map(o=>({...o,netBps:o.netBps-1000}));
changed[59].row.labelSha=digestLabel(changed[59].row);
check(await exitWalkForward(changed,cfg),a);
check((await exitWalkForward(events.filter(e=>e.decisionAt!==at(61)),c)).holdout.missing,1);
let bad=structuredClone(events);bad[61]={decisionAt:at(62),status:"position_not_open_at_observed_review",sourceProofSha:sha("d"),observedAt:at(62)};
check((await exitWalkForward(bad,c)).holdout.notOpen,1);check((await exitWalkForward(bad,c)).holdout.paired,34);
bad[61].status="insufficient_position_warmup";
check((await exitWalkForward(bad,c)).holdout.warmupInsufficient,1);
delete bad[61].sourceProofSha;
check((await exitWalkForward(bad,c)).status,"exit_walkforward_input_or_provenance_invalid");
bad=structuredClone(events);bad[61].row.outcomes[0].netBps+=1;
check((await exitWalkForward(bad,c)).status,"exit_walkforward_input_or_provenance_invalid");
check((await exitWalkForward([...events,events[0]],c)).status,"exit_walkforward_input_or_provenance_invalid");
check((await exitWalkForward(events,{...c,scheduleSha:sha("c")})).status,"exit_walkforward_input_or_provenance_invalid");
check((await exitWalkForward(events.filter(e=>e.decisionAt>=at(58)),c)).holdout.meanPairedDeltaBps,null);
async function* stream(){yield* events;}
check(await exitWalkForward(stream(),c),r);
console.log("AURUM exit walkforward assertions passed:",n);
