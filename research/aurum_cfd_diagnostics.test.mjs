import {MIN,DAY} from './aurum_shadow.mjs';
import {SOURCE,START,SPLIT,END,runModeledPilot} from './aurum_cfd_development.mjs';
import {diagnose} from './aurum_cfd_diagnostics.mjs';
async function selfTest(){
 let n=0;const check=(v,m)=>{if(!v)throw Error(m);n++;};
 function fixture(day,delta=.2){return Array.from({length:363},(_,i)=>{const open=1800+i*delta,close=open+delta;return {instrument:"XAU/USD",source:SOURCE,openTime:day+11*60*MIN+i*MIN,open,close,high:Math.max(open,close)+.02,low:Math.min(open,close)-.02,isOpen:false};});}
 const train=Array.from({length:25},(_,i)=>fixture(START+i*DAY)).flat(),test=Array.from({length:4},(_,i)=>fixture(SPLIT+i*DAY)).flat(),data=[...train,...test];
 const r=await diagnose(data);
 check(r.trainingWindows===25&&r.observedTest===4&&r.paired===4,"paired dates");
 check(r.action==="WAIT"&&!r.productionEligible&&!r.holdoutScored,"gates");
 check(r.groups.map(g=>g.costBps).join()==="0,1,2,4,8,24","fixed grid");
 check(r.groups.every(g=>g.noTrade.netBps===0&&g.noTrade.filled===0),"control");
 check(r.groups[0].any.filled>0,"zero-cost synthetic fills");
 check(r.groups[5].any.filled===0,"high-cost block");
 check(r.groups[0].meanBestTradeScoreBps>=r.groups[5].meanBestTradeScoreBps,"cost pressure");
 check(r.forecasts.length===7&&r.forecasts.every(f=>f.halfBrier===.25&&f.analogBrier===0&&f.priorFrequencyBrier===0),"paired forecasts");
 check(r.support.from20to47===4,"coverage");
 check(r.groups.every(g=>g.any.positiveScoreDecisions===g.any.filled+g.any.unfilled),"accounting");
 const empty=await diagnose(test);check(empty.paired===0&&empty.insufficient===4&&empty.forecasts[0].analogBrier===null,"no future fit");
 const gap=await diagnose([...train,...test.filter((_,i)=>i!==100)]);check(gap.observedTest===3,"gap");
 const control=await runModeledPilot(data);for(const c of [8,24]){const a=r.groups.find(g=>g.costBps===c),b=control.groups.find(g=>g.costBps===c);check(a.any.netBps===b.all.netBps&&a.any.filled===b.all.entries&&a.immediate.netBps===b.nowOnly.netBps,"v1 parity");}
 for(const bad of [[],[...train,train[0]],train.map((b,i)=>i===1?{...b,availableAt:b.openTime+MIN}:b),train.map((b,i)=>i===1?{...b,source:"OTHER"}:b),[fixture(END)[0]]]){let failed=false;try{await diagnose(bad)}catch(e){failed=true}check(failed,"fail closed");}
 check(JSON.stringify(r)===JSON.stringify(await diagnose(data)),"determinism");return n;
}
console.log('AURUM diagnostics assertions passed: '+await selfTest());
