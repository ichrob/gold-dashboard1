/* Fixed 2022 CFD development diagnostics; not independent holdout. */
import {MIN,DAY,HORIZONS,HOLDS,ACTIONS,state,simulate,summarizeNeighbors} from './aurum_shadow.mjs';
import {SOURCE,START,SPLIT,END} from './aurum_cfd_development.mjs';
const VERSION="aurum-cfd-diagnostics-v1",COSTS=[0,1,2,4,8,24],WINDOW=363,MAX_ROWS=600000,MAX_DAYS=182,CLOCK=12*60*MIN;
const sum=a=>a.reduce((s,x)=>s+x,0);
const distance=(a,b)=>Math.sqrt(a.reduce((s,x,i)=>s+(x-b[i])**2,0)/a.length);
function validate(b,prev){
 if(!b||b.instrument!=="XAU/USD"||b.source!==SOURCE||b.isOpen!==false||b.estimated===true||Object.hasOwn(b,"availableAt")||Object.hasOwn(b,"recordedAt")||!Number.isSafeInteger(b.openTime)||b.openTime<START||b.openTime>=END||b.openTime%MIN||b.openTime<=prev||![b.open,b.high,b.low,b.close].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close))throw Error("invalid modeled CFD row");
}

function label(w){
 const s=state(w,60);if(!s)return null;
 return {decision:w[60].openTime+2*MIN,ready:w[362].openTime+2*MIN,vector:s.vector,maturity:s.maturity,changes:HORIZONS.map(h=>(w[61+h].close/w[60].close-1)*10000),outcomes:COSTS.map(c=>HOLDS.map(h=>ACTIONS.map(a=>simulate(w,60,s.atr,a,h,c))))};
}

function arm(){return {positiveScoreDecisions:0,filled:0,unfilled:0,positiveFills:0,netBps:0,stressBps:0};}

function group(costBps){return {costBps,any:arm(),immediate:arm(),noTrade:arm(),nonpositiveAllTradeScores:0,rawPositiveTradeScoreWindows:0,meanBestTradeScoreSum:0};}

function rawScore(v){const m=sum(v)/v.length,sd=Math.sqrt(sum(v.map(x=>(x-m)**2))/(v.length-1)),tail=[...v].sort((a,b)=>a-b)[Math.floor((v.length-1)*.1)];return m-2*sd/Math.sqrt(v.length)-.25*Math.max(0,-tail);}

function updateArm(s,choice,labels,cost){
 if(!choice||choice.scoreBps<=0||choice.side==="NONE")return;
 s.positiveScoreDecisions++;
 const h=HOLDS.indexOf(choice.holdMinutes),a=ACTIONS.findIndex(x=>x.side===choice.side&&x.mode===choice.mode);
 if(h<0||a<0)throw Error("unknown action");
 const o=labels[h][a];if(o.entered){s.filled++;s.positiveFills+=Number(o.net>0);}else{s.unfilled++;}
 s.netBps+=o.net;s.stressBps+=o.net-(o.entered?2*cost:0);
}

async function diagnose(rows){
 let count=0,prev=-1,buf=[],train=[],test=0,paired=0,gaps=0,insufficient=0,zeroVol=0,lastDay=-1;
 const support={lt5:0,from5to9:0,from10to19:0,from20to47:0,atLeast48:0};
 const forecast=HORIZONS.map(minutes=>({minutes,analogBrier:0,priorFrequencyBrier:0,halfBrier:0,analogMedianMAE:0,noChangeMAE:0}));
 const groups=COSTS.map(group);
 for await(const row of rows){
  validate(row,prev);if(++count>MAX_ROWS)throw Error("row budget");
  if(prev>=0&&row.openTime!==prev+MIN){buf=[];gaps++;}
  prev=row.openTime;buf.push(row);if(buf.length>WINDOW)buf.shift();
  if(buf.length!==WINDOW||buf[60].openTime%DAY!==CLOCK)continue;
  const day=Math.floor(buf[60].openTime/DAY);if(day<=lastDay)throw Error("duplicate decision day");lastDay=day;
  const current=label(buf);if(!current){zeroVol++;continue;}
  if(current.decision<SPLIT){if(current.ready<SPLIT){train.push(current);if(train.length>MAX_DAYS)throw Error("training budget");}continue;}
  test++;
  const old=train.filter(r=>r.ready<SPLIT&&r.ready<current.decision);
  const eligible=old.map(r=>({r,d:distance(r.vector,current.vector)})).filter(v=>v.d<=.35).sort((a,b)=>a.d-b.d||a.r.decision-b.r.decision),n=eligible.length;
  support[n<5?"lt5":n<10?"from5to9":n<20?"from10to19":n<48?"from20to47":"atLeast48"]++;
  if(n<20){insufficient++;continue;}
  paired++;const neighbors=eligible.slice(0,48).map(v=>v.r);
  for(let i=0;i<COSTS.length;i++){
   const g=groups[i],c=COSTS[i],r=summarizeNeighbors({maturity:current.maturity},neighbors.map(x=>({changes:x.changes,outcomes:x.outcomes[i]})),current.decision,c);
   if(r.productionEligible!==false||r.alternatives.length!==52)throw Error("scoring mismatch");
   const best=r.alternatives.find(a=>a.side!=="NONE");g.meanBestTradeScoreSum+=best.scoreBps;if(best.scoreBps<=0)g.nonpositiveAllTradeScores++;
   let rawBest=-Infinity;for(let h=0;h<HOLDS.length;h++)for(let a=0;a<ACTIONS.length;a++)if(ACTIONS[a].side!=="NONE")rawBest=Math.max(rawBest,rawScore(neighbors.map(x=>x.outcomes[i][h][a].net)));
   if(rawBest>0)g.rawPositiveTradeScoreWindows++;
   updateArm(g.any,r.bestAlternative,current.outcomes[i],c);
   updateArm(g.immediate,r.alternatives.find(a=>a.mode==="NOW"||a.mode==="NO_TRADE"),current.outcomes[i],c);
   if(i===0)r.paths.forEach((p,k)=>{const actual=current.changes[k],up=Number(actual>0),q=old.filter(x=>x.changes[k]>0).length/old.length,f=forecast[k];f.analogBrier+=(p.upFraction-up)**2;f.priorFrequencyBrier+=(q-up)**2;f.halfBrier+=(.5-up)**2;f.analogMedianMAE+=Math.abs(actual-p.medianBps);f.noChangeMAE+=Math.abs(actual);});
  }
 }
 if(!count)throw Error("empty source");
 return {version:VERSION,status:"development_cfd_bid_diagnostics_only",source:SOURCE,action:"WAIT",productionEligible:false,holdoutScored:false,calibrated:false,observedAvailabilityVerified:false,productNetVerified:false,independentCalendarVerified:false,sourceRowsRead:count,trainingWindows:train.length,observedTest:test,paired,insufficient,zeroVol,gaps,support,trainFrozen:true,
 assumptions:{costsBpsPerSide:COSTS,cutoffDistance:.35,minAnalogDays:20,maxAnalogDays:48,zeroCost:"diagnostic upper bound, not realistic cost",sample:"already examined 2022 development, not independent holdout",stress:"unchanged v1 selection with doubled modeled cost stress",returns:"additive normalized CFD bid proxy bps, not capital returns"},
 groups:groups.map(({meanBestTradeScoreSum,...g})=>({...g,meanBestTradeScoreBps:paired?meanBestTradeScoreSum/paired:null})),
 forecasts:forecast.map(({minutes,...v})=>({minutes,...Object.fromEntries(Object.entries(v).map(([k,x])=>[k,paired?x/paired:null]))}))};
}
export {diagnose,VERSION};
