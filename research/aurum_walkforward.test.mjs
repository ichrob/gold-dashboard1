import assert from 'node:assert/strict';
import {MIN,DAY,sessionRecords} from './aurum_shadow.mjs';
import {stateDigest,spotRevisionDigest,receiptDigest} from './aurum_joint.mjs';
import {walkForward,scheduleDigest} from './aurum_walkforward.mjs';
const sha=x=>x.repeat(64),source="SYNTHETIC_TEST",clockMinute=122,at=day=>day*DAY+clockMinute*MIN;
const schedule=Array.from({length:65},(_,i)=>at(i+30));
const c={source,costBps:.1,asOf:100*DAY,sourceSetSha:sha("a"),protocolSha:sha("b"),modelSha:sha("c"),
  developmentStart:30*DAY,holdoutStart:60*DAY,holdoutEnd:95*DAY,clockMinute,expectedDecisionAts:schedule,scheduleSha:scheduleDigest(schedule)};
function event(day){
  const raw=Array.from({length:423},(_,i)=>{
    const openTime=day*DAY+i*MIN,open=2000+i*.2;
    return {instrument:"XAU/USD",source,openTime,availableAt:openTime+MIN+1000,isOpen:false,open,high:open+.23,low:open-.03,close:open+.2};
  });
  const record=sessionRecords(raw,c).find(x=>x.decisionAt===at(day)),prefix=raw.slice(60,121);
  const r={version:"aurum-reaction-receipt-v1",decisionAt:at(day),recordedAt:at(day),
    stateSha:stateDigest(source,at(day),record.vector),spotRevisionSha:spotRevisionDigest(prefix),
    factorSnapshotSha:sha("d"),fitHistorySha:sha("e"),sourceSetSha:c.sourceSetSha,
    protocolSha:c.protocolSha,modelSha:c.modelSha,futuresContract:"TEST",fingerprint:[0,0,0]};
  return {record,raw:prefix,reaction:{...r,receiptSha:receiptDigest(r)}};
}
const events=Array.from({length:94},(_,i)=>event(i+1));
let n=0; const check=(a,b)=>{assert.deepEqual(a,b);n++;};
const result=await walkForward(events,c);
check(result.status,"descriptive_walkforward_only");check(result.productionEligible,false);check(result.holdoutFrozen,true);
check(result.development.expected,30);check(result.development.paired,30);check(result.holdout.expected,35);check(result.holdout.paired,35);
check(result.holdout.paths.length,7);check(result.holdout.spot,result.holdout.joint);
check(result.holdout.paths[0].spotBrier,0);check(result.holdout.missing,0);
check(result.productReturnsVerified,false);
let cfg={...c,expectedDecisionAts:schedule.filter(t=>t!==at(60))};cfg.scheduleSha=scheduleDigest(cfg.expectedDecisionAts);
const a=await walkForward(events,cfg),changed=structuredClone(events);
// Omitted first holdout event's outcomes cannot change any later holdout forecast.
changed[59].record.changes=changed[59].record.changes.map(()=>-9999);
changed[59].record.outcomes=changed[59].record.outcomes.map(row=>row.map(o=>({...o,net:o.entered?-9999:0})));
check(await walkForward(changed,cfg),a);
const missing=events.filter(x=>x.record.decisionAt!==at(61));
check((await walkForward(missing,c)).holdout.missing,1);
let bad=structuredClone(events);bad[61].reaction=null;
check((await walkForward(bad,c)).holdout.unavailableReaction,1);
check((await walkForward(bad,c)).holdout.paired,34);
bad=structuredClone(events);bad[61].reaction.fingerprint=[1,1,1];
check((await walkForward(bad,c)).holdout.invalid,1);
check((await walkForward([...events,events[0]],c)).status,"walkforward_inputs_or_provenance_invalid");
bad=structuredClone(events);bad[61].raw[60].close-=.1;
check((await walkForward(bad,c)).status,"walkforward_inputs_or_provenance_invalid");
bad=structuredClone(events);bad[61].record.matureAt=c.asOf;
check((await walkForward(bad,c)).status,"walkforward_inputs_or_provenance_invalid");
check((await walkForward(events,{...c,scheduleSha:sha("f")})).status,"walkforward_inputs_or_provenance_invalid");
check((await walkForward(events,{...c,asOf:c.holdoutEnd-DAY})).status,"walkforward_inputs_or_provenance_invalid");
const small=await walkForward(events.filter(e=>e.record.decisionAt>=at(58)),c);
check(small.holdout.paired,0);check(small.holdout.spot.totalSpotProxyBps,null);
async function* seq(){yield*events;}
check(await walkForward(seq(),c),result);
console.log("AURUM walkforward assertions passed:",n);
