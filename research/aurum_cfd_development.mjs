/* Development-only CFD bid experiment; no observed timestamps, network, order, DB or Render. */
import {MIN,DAY,HORIZONS,HOLDS,ACTIONS,state,simulate,summarizeNeighbors} from './aurum_shadow.mjs';
const VERSION="aurum-cfd-modeled-time-development-v1",SOURCE="sepaul-otc-cfd-bid-cc-by-4.0",START=1640995200000,SPLIT=1656633600000,END=1672531200000,CLOCK=43200000;
const COSTS=[8,24],WINDOW=363,MAX_ROWS=600000,MAX_TRAIN=182;
function validateRow(b,previous){
  if(!b||b.instrument!=="XAU/USD"||b.source!==SOURCE||b.isOpen!==false||b.estimated===true||
    Object.hasOwn(b,"availableAt")||Object.hasOwn(b,"recordedAt")||!Number.isSafeInteger(b.openTime)||
    b.openTime<START||b.openTime>=END||b.openTime%MIN||b.openTime<=previous||
    ![b.open,b.high,b.low,b.close].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)||
    b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close))throw Error("invalid modeled-time CFD input");
}

function buildCase(window){
  if(window.length!==WINDOW||window[60].openTime%DAY!==CLOCK)throw Error("not the frozen clock window");
  const s=state(window,60);
  if(!s)return null;
  // Hypothetical decision two minutes after anchor open, entry at the following
  // minute open; no fabricated observed timestamp or observed-mode record.
  const modeledDecision=window[60].openTime+2*MIN;
  const modeledLabelReady=window[362].openTime+2*MIN;
  const changes=HORIZONS.map(h=>(window[61+h].close/window[60].close-1)*10000);
  const outcomes=COSTS.map(cost=>HOLDS.map(hold=>ACTIONS.map(a=>simulate(window,60,s.atr,a,hold,cost))));
  return {kind:VERSION,modeledDecision,modeledLabelReady,vector:s.vector,changes,outcomes,maturity:s.maturity};
}

function distance(a,b){return Math.sqrt(a.reduce((sum,x,i)=>sum+(x-b[i])**2,0)/a.length);}

function selectPrior(train,current){
  return train.filter(r=>r.kind===VERSION&&r.modeledLabelReady<current.modeledDecision&&r.modeledLabelReady<SPLIT)
    .map(r=>({r,d:distance(r.vector,current.vector)})).filter(x=>x.d<=.35)
    .sort((a,b)=>a.d-b.d||a.r.modeledDecision-b.r.modeledDecision).slice(0,48).map(x=>x.r);
}

function aggregate(){return {entries:0,wins:0,netBps:0,stressBps:0,peakBps:0,maxDrawdownBps:0};}

function addOutcome(stats,o,cost){
  stats.netBps+=o.net;stats.stressBps+=o.net-(o.entered?2*cost:0);
  if(o.entered){stats.entries++;stats.wins+=Number(o.net>0);}
  stats.peakBps=Math.max(stats.peakBps,stats.netBps);
  stats.maxDrawdownBps=Math.max(stats.maxDrawdownBps,stats.peakBps-stats.netBps);
}

function scoreOutcome(choice,outcomes){
  if(!choice||choice.scoreBps<=0||choice.side==="NONE")return {net:0,entered:false};
  const h=HOLDS.indexOf(choice.holdMinutes),a=ACTIONS.findIndex(x=>x.side===choice.side&&x.mode===choice.mode);
  if(h<0||a<0)throw Error("unrecognized modeled action");
  return outcomes[h][a];
}

function reportGroup(costBps){
  return {costBps,paired:0,all:aggregate(),nowOnly:aggregate(),noTrade:aggregate(),
    path:HORIZONS.map(minutes=>({minutes,brierSum:0,absMedianSum:0,coverageCount:0}))};
}

function evaluateCase(current,neighbors,report,idx){
  if(neighbors.length<20)return;
  const g=report[idx];
  const result=summarizeNeighbors({maturity:current.maturity},neighbors.map(r=>({changes:r.changes,outcomes:r.outcomes[idx]})),current.modeledDecision,g.costBps);
  if(result.productionEligible!==false||result.alternatives.length!==52)throw Error("shared scoring mismatch");
  g.paired++;
  const immediate=result.alternatives.find(a=>a.mode==="NOW"||a.mode==="NO_TRADE");
  // Identical candidate pool, cost assumptions, decision dates and future labels.
  addOutcome(g.all,scoreOutcome(result.bestAlternative,current.outcomes[idx]),g.costBps);
  addOutcome(g.nowOnly,scoreOutcome(immediate,current.outcomes[idx]),g.costBps);
  addOutcome(g.noTrade,{net:0,entered:false},g.costBps);
  result.paths.forEach((p,i)=>{
    const x=current.changes[i],a=g.path[i];a.brierSum+=(p.upFraction-Number(x>0))**2;
    a.absMedianSum+=Math.abs(x-p.medianBps);a.coverageCount+=Number(x>=p.p10Bps&&x<=p.p90Bps);
  });
}

async function runModeledPilot(rows){
  let previous=-1,count=0,gaps=0,buffer=[],train=[],observedTrain=0,observedTest=0,insufficient=0,flat=0,lastDay=-1;
  const report=COSTS.map(reportGroup);
  for await(const b of rows){
    validateRow(b,previous);
    if(++count>MAX_ROWS)throw Error("development input budget");
    if(previous>=0&&b.openTime!==previous+MIN){gaps++;buffer=[];}
    previous=b.openTime;buffer.push(b);if(buffer.length>WINDOW)buffer.shift();
    if(buffer.length!==WINDOW||buffer[60].openTime%DAY!==CLOCK)continue;
    const day=Math.floor(buffer[60].openTime/DAY);
    if(day<=lastDay)throw Error("repeated clock slot");
    lastDay=day;
    const current=buildCase(buffer);
    if(!current){flat++;continue;}
    if(current.modeledDecision<SPLIT){
      observedTrain++;
      if(current.modeledLabelReady<SPLIT){train.push(current);if(train.length>MAX_TRAIN)throw Error("training budget");}
    }else{
      observedTest++;
      const neighbors=selectPrior(train,current);
      if(neighbors.length<20){insufficient++;continue;}
      for(let i=0;i<COSTS.length;i++)evaluateCase(current,neighbors,report,i);
    }
  }
  if(!count)throw Error("empty development source");
  const final=report.map(g=>{
    const {path,...v}=g,n=g.paired;
    return {...v,allMinusNowBps:n?g.all.netBps-g.nowOnly.netBps:null,
      paths:path.map(p=>({minutes:p.minutes,brier:n?p.brierSum/n:null,meanAbsoluteMedianErrorBps:n?p.absMedianSum/n:null,empiricalCoverage:n?p.coverageCount/n:null}))};
  });
  return {version:VERSION,status:"development_cfd_bid_modeled_timing_only",source:SOURCE,action:"WAIT",productionEligible:false,
    observedAvailabilityVerified:false,originalSpotVerified:false,independentCalendarVerified:false,productNetVerified:false,
    calibrated:false,holdoutScored:false,sourceRowsRead:count,observedGapTransitions:gaps,
    start:START,split:SPLIT,endExclusive:END,anchorUtcHour:12,trainFrozen:true,trainingWindows:train.length,
    observedTrain,observedTest,insufficientNeighborDays:insufficient,zeroVolatilityWindows:flat,
    assumptions:{decisionMinutesAfterAnchorOpen:2,minimumExecutionMinutesAfterAnchorOpen:3,modeledLabelDelayMinutes:2,
      costsBpsPerSide:COSTS,coverage:"only fully contiguous 363-minute windows; missing calendar not measured",
      returns:"sum of unleveraged normalized bid-OHLC proxy basis points, not compounded or risk-budgeted capital returns"},groups:final};
}
export {VERSION,SOURCE,START,SPLIT,END,runModeledPilot,buildCase,selectPrior};
