import {MIN,DAY} from './aurum_shadow.mjs';
import {VERSION,SOURCE,START,SPLIT,END,runModeledPilot,buildCase,selectPrior} from './aurum_cfd_development.mjs';
async function selfTest(){
  let n=0;const check=(v,m)=>{if(!v)throw Error(m);n++;};
  function fixture(day,delta=.05){
    const start=day+11*60*MIN;
    return Array.from({length:363},(_,i)=>{
      const open=1800+i*delta,close=open+delta;
      return {instrument:"XAU/USD",source:SOURCE,openTime:start+i*MIN,open,close,high:Math.max(open,close)+.015,low:Math.min(open,close)-.015,isOpen:false};
    });
  }
  const training=Array.from({length:25},(_,i)=>fixture(START+i*DAY)).flat();
  const evaluation=Array.from({length:3},(_,i)=>fixture(SPLIT+i*DAY)).flat();
  const r=await runModeledPilot([...training,...evaluation]);
  check(r.trainingWindows===25&&r.observedTest===3&&r.groups.every(g=>g.paired===3),"frozen train and paired test");
  check(r.action==="WAIT"&&!r.productionEligible&&!r.observedAvailabilityVerified&&!r.holdoutScored,"separate modeled-only results");
  check(r.groups.every(g=>g.noTrade.netBps===0&&g.noTrade.entries===0),"no trade benchmark");
  check(r.groups.every(g=>g.paths.length===7&&g.paths.every(p=>p.brier===0)),"synthetic direction evaluation");
  check(r.groups[0].costBps===8&&r.groups[1].costBps===24,"fixed shared costs");
  check(r.groups.every(g=>g.allMinusNowBps===g.all.netBps-g.nowOnly.netBps),"paired waiting difference");
  check(r.observedGapTransitions===27,"separate sessions not joined");
  const emptyTrain=await runModeledPilot(evaluation);
  check(emptyTrain.insufficientNeighborDays===3&&emptyTrain.groups.every(g=>g.paired===0&&g.paths[0].brier===null),"no future learning");
  const gap=await runModeledPilot([...training,...evaluation.filter((_,i)=>i!==100)]);
  check(gap.observedTest===2,"gap window discarded");
  const c=buildCase(fixture(START));
  check(c.kind===VERSION&&!Object.hasOwn(c,"availableAt")&&!Object.hasOwn(c,"matureAt"),"no observed record forged");
  check(selectPrior([buildCase(fixture(SPLIT))],buildCase(fixture(SPLIT+DAY))).length===0,"holdout data never trains");
  for(const rows of [[],[...training,training[0]],training.map((b,i)=>i===2?{...b,availableAt:b.openTime+MIN}:b),training.map((b,i)=>i===2?{...b,source:"OTHER"}:b),training.map((b,i)=>i===2?{...b,low:b.high+1}:b),[fixture(END)[0]]]){
    let rejected=false;try{await runModeledPilot(rows)}catch(e){rejected=true}check(rejected,"invalid modeled input rejected");
  }
  check(JSON.stringify(r)===JSON.stringify(await runModeledPilot([...training,...evaluation])),"determinism");
  return n;
}
console.log('AURUM modeled CFD development assertions passed: '+await selfTest());
