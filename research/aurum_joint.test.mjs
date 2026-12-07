import assert from 'node:assert/strict';
import {MIN,DAY,sessionRecords,state,evaluate} from './aurum_shadow.mjs';
import {KEYS,observedSnapshot} from './aurum_reaction.mjs';
import {compareJoint,makeReactionReceipt,stateDigest,spotRevisionDigest,sourceSetDigest,receiptDigest} from './aurum_joint.mjs';
const sha=x=>x.repeat(64),source="SYNTHETIC_TEST";
function raw(day,n=780){return Array.from({length:n},(_,i)=>{
  const openTime=day*DAY+i*MIN,open=2000+i*.2;
  return {instrument:"XAU/USD",source,openTime,availableAt:openTime+MIN+1000,isOpen:false,open,high:open+.23,low:open-.03,close:open+.2};
});}
const currentRaw=raw(100,121),at=currentRaw.at(-1).openTime+2*MIN;
const c={source,costBps:.1,asOf:at,sourceSetSha:sha("a"),protocolSha:sha("b"),modelSha:sha("c")};
function receipt(decisionAt,vector,fingerprint,revision,contract="TEST"){
  const r={version:"aurum-reaction-receipt-v1",decisionAt,recordedAt:decisionAt,
    stateSha:stateDigest(source,decisionAt,vector),spotRevisionSha:revision,factorSnapshotSha:sha("d"),fitHistorySha:sha("e"),
    sourceSetSha:c.sourceSetSha,protocolSha:c.protocolSha,modelSha:c.modelSha,futuresContract:contract,fingerprint};
  return {...r,receiptSha:receiptDigest(r)};
}
const curr=receipt(at,state(currentRaw,120).vector,[0,0,0],spotRevisionDigest(currentRaw));
const rows=Array.from({length:60},(_,i)=>{
  const r=raw(i+1);const records=sessionRecords(r,{source,costBps:.1,asOf:at});
  const record=records.find(v=>v.decisionAt===(i+1)*DAY+122*MIN);
  const revision=spotRevisionDigest(r.slice(60,121));
  return {record,spotRevisionSha:revision,reaction:receipt(record.decisionAt,record.vector,i<25?[0,0,0]:[1,1,1],revision)};
});
let n=0;function check(a,b){assert.deepEqual(a,b);n++;}
const result=await compareJoint(currentRaw,rows,curr,c);
check(result.status,"experimental_joint_comparison_only");
check(result.productionEligible,false);check(result.action,"WAIT");
check(result.baselineDays,48);check(result.jointDays,25);
check(result.spotOnly,evaluate(currentRaw,rows.map(r=>r.record),c));
check(result.spotAndReaction,evaluate(currentRaw,rows.slice(0,25).map(r=>r.record),c));
const missing=rows.map((r,i)=>i===0?{...r,reaction:null}:r);
check((await compareJoint(currentRaw,missing,curr,c)).missing,1);
check((await compareJoint(currentRaw,missing,curr,c)).jointDays,24);
check((await compareJoint(currentRaw,rows.slice(0,19),curr,c)).status,"insufficient_paired_analog_days");
check((await compareJoint(currentRaw,[...rows,rows[0]],curr,c)).status,"joint_input_or_provenance_invalid");
let bad=structuredClone(rows);bad[2].reaction.fingerprint=[0,1,0];
check((await compareJoint(currentRaw,bad,curr,c)).status,"joint_input_or_provenance_invalid");
bad=structuredClone(rows);bad[2].spotRevisionSha=sha("f");
check((await compareJoint(currentRaw,bad,curr,c)).status,"joint_input_or_provenance_invalid");
bad=structuredClone(rows);bad[2].reaction.recordedAt+=MIN;bad[2].reaction.receiptSha=receiptDigest(bad[2].reaction);
check((await compareJoint(currentRaw,bad,curr,c)).status,"joint_input_or_provenance_invalid");
bad=structuredClone(rows);bad[2].record.matureAt=at;
check((await compareJoint(currentRaw,bad,curr,c)).status,"joint_input_or_provenance_invalid");
bad=structuredClone(rows);bad[2].reaction.futuresContract="OTHER";bad[2].reaction.receiptSha=receiptDigest(bad[2].reaction);
check((await compareJoint(currentRaw,bad,curr,c)).otherContract,1);
const amended=currentRaw.map((b,i)=>i===20?{...b,high:b.high+.01}:b);
// Modification within the independently digested last 61 bars.
amended[70]={...amended[70],high:amended[70].high+.01};
check((await compareJoint(amended,rows,curr,c)).status,"current_spot_revision_mismatch");
const late={...curr,recordedAt:at+1};late.receiptSha=receiptDigest(late);
check((await compareJoint(currentRaw,rows,late,c)).status,"current_reaction_not_observed");
async function* stream(){yield*rows;}
check(await compareJoint(currentRaw,stream(),curr,c),result);

// Integration of the actual observed factor fit and raw gold window, all synthetic.
const specs={gold:{instrument:"XAU/USD",source,unit:"price"},dollar:{instrument:"DXY_TEST",source:"USD",unit:"price"},
  yield:{instrument:"US10Y_TEST",source:"YIELD",unit:"percent"},silver:{instrument:"XAG_TEST",source:"SILVER",unit:"price"},
  futures:{instrument:"GC_TEST",source:"GC",unit:"price"}};
function fixture(day){
  const anchor=day*DAY+120*MIN,decision=anchor+2*MIN;
  const m={dollar:4*Math.sin(day*.41),yield:3*Math.cos(day*.65),silver:5*Math.sin(day*.93),futures:4*Math.cos(day*.27)};
  m.gold=-.7*m.dollar-.8*m.yield+.4*m.silver+.8*m.futures+.25*Math.sin(day*1.39);
  const series=Object.fromEntries(KEYS.map(key=>[key,Array.from({length:31},(_,i)=>{
    const openTime=anchor-(30-i)*MIN,base=key==="yield"?4:key==="dollar"?100:key==="silver"?25:2000;
    const close=key==="yield"?base+m[key]*(i/30)/100:base*(1+m[key]*(i/30)/10000);
    return {...specs[key],openTime,availableAt:openTime+MIN+1000,close,isOpen:false,...(key==="futures"?{contract:"TEST"}:{})};
  })]));
  const gold=Array.from({length:61},(_,i)=>{
    const openTime=anchor-(60-i)*MIN,close=2000*(1+m.gold*((i-30)/30)/10000);
    return {...specs.gold,openTime,availableAt:openTime+MIN+1000,open:close,high:close+.1,low:close-.1,close,isOpen:false};
  });
  return {gold,snapshot:observedSnapshot(series,specs,decision),decision};
}
const historical=Array.from({length:60},(_,i)=>fixture(i+1).snapshot),f=fixture(70);
const fitConfig={...c,sourceSetSha:sourceSetDigest(specs)};
const fitted=makeReactionReceipt(f.gold,f.snapshot,historical,specs,fitConfig,f.decision);
check(fitted.spotRevisionSha,spotRevisionDigest(f.gold));check(fitted.receiptSha,receiptDigest(fitted));
check(fitted.fingerprint.length,3);
assert.throws(()=>makeReactionReceipt(f.gold,f.snapshot,historical.slice(0,29),specs,fitConfig,f.decision));n++;
assert.throws(()=>makeReactionReceipt(f.gold,{...f.snapshot,values:{...f.snapshot.values,gold:[1,2,3]}},historical,specs,fitConfig,f.decision));n++;
const mixedHistory=historical.map((x,i)=>i===0?{...x,provenance:{...x.provenance,futures:{...x.provenance.futures,contract:"OTHER"}}}:x);
assert.throws(()=>makeReactionReceipt(f.gold,f.snapshot,mixedHistory,specs,fitConfig,f.decision));n++;
console.log("AURUM joint assertions passed:",n);
