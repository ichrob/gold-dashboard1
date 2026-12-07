/* Fixed regularized path forecast, 2022 development / 2023–24 exploratory validation only. */
import {MIN,DAY,HORIZONS,state} from './aurum_shadow.mjs';
const VERSION="aurum-regularized-path-v2",SOURCE="sepaul-otc-cfd-bid-cc-by-4.0",START=1640995200000,FREEZE=1656633600000,DEV_END=1672531200000,END=1735689600000,WINDOW=363,MAX_ROWS=1500000,MAX_TRAIN=182,MIN_TRAIN=60,RIDGE=24,FEATURES=8;
const sum=a=>a.reduce((s,v)=>s+v,0);
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
const quantile=(a,q)=>[...a].sort((a,b)=>a-b)[Math.floor((a.length-1)*q)];
const dot=(a,b)=>sum(a.map((v,i)=>v*b[i]));
function validate(b,previous){
 if(!b||b.instrument!=="XAU/USD"||b.source!==SOURCE||b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||Object.hasOwn(b,"availableAt")||Object.hasOwn(b,"recordedAt")||
 !Number.isSafeInteger(b.openTime)||b.openTime<START||b.openTime>=END||b.openTime%MIN||b.openTime<=previous||
 ![b.open,b.high,b.low,b.close].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close))throw Error("invalid development CFD candle");
}

function observe(w){
 if(!Array.isArray(w)||w.length!==61)throw Error("exact causal prefix");
 const s=state(w,60);if(!s)return null;
 const volBps=s.atr/w[60].close*10000;
 if(!Number.isFinite(volBps)||volBps<=0)return null;
 return {decision:w[60].openTime+2*MIN,vector:s.vector.slice(0,FEATURES),volBps};
}

function labels(w){return HORIZONS.map(h=>(w[61+h].close/w[60].close-1)*10000);}

function solve(a,b){
 const n=b.length,m=a.map((v,i)=>[...v,b[i]]);
 for(let i=0;i<n;i++){
  let p=i;for(let j=i+1;j<n;j++)if(Math.abs(m[j][i])>Math.abs(m[p][i]))p=j;
  if(Math.abs(m[p][i])<1e-10)throw Error("singular fit");
  [m[p],m[i]]=[m[i],m[p]];const d=m[i][i];for(let k=i;k<=n;k++)m[i][k]/=d;
  for(let j=0;j<n;j++)if(j!==i){const c=m[j][i];for(let k=i;k<=n;k++)m[j][k]-=c*m[i][k];}
 }
 return m.map(v=>v[n]);
}

function fit(train){
 if(!Array.isArray(train)||train.length<MIN_TRAIN||train.length>MAX_TRAIN)throw Error("insufficient frozen training days");
 let prev=-1;
 for(const r of train){if(r.decision<=prev||r.decision<START||r.ready>=FREEZE||r.ready<r.decision+300*MIN||!Array.isArray(r.vector)||r.vector.length!==FEATURES||r.vector.some(x=>!Number.isFinite(x)||Math.abs(x)>1)||!Number.isFinite(r.volBps)||r.volBps<=0||!Array.isArray(r.changes)||r.changes.length!==7||r.changes.some(x=>!Number.isFinite(x)))throw Error("invalid training observation");prev=r.decision;}
 const n=train.length,stats=Array.from({length:FEATURES},(_,i)=>{const mean=sum(train.map(r=>r.vector[i]))/n;return {mean,sd:Math.max(.1,Math.sqrt(sum(train.map(r=>(r.vector[i]-mean)**2))/(n-1)))};});
 const transform=v=>[1,...v.map((x,i)=>clamp((x-stats[i].mean)/stats[i].sd,-3,3))];
 const xs=train.map(r=>transform(r.vector)),p=FEATURES+1;
 const a=Array.from({length:p},(_,i)=>Array.from({length:p},(_,j)=>sum(xs.map(v=>v[i]*v[j]))+(i===j&&i>0?RIDGE:0)));
 const rhs=y=>Array.from({length:p},(_,i)=>sum(xs.map((v,j)=>v[i]*y[j])));
 // Leave-one-out residuals of fixed linear fit: diagnostic intervals, not calibrated.
 const leverages=xs.map(x=>dot(x,solve(a,x)));
 const fits=HORIZONS.map((h,k)=>{
  const binary=train.map(r=>Number(r.changes[k]>0)),target=train.map(r=>clamp(r.changes[k]/(r.volBps*Math.sqrt(h)),-6,6));
  const prior=(sum(binary)+10)/(n+20),direction=solve(a,rhs(binary)),point=solve(a,rhs(target));
  const residuals=target.map((v,i)=>(v-dot(xs[i],point))/Math.max(.05,1-leverages[i]));
  return {minutes:h,prior,direction,point,residual:[.1,.5,.9].map(q=>quantile(residuals,q))};
 });
 return {stats,fits,trainingDays:n,lastTrainingDecision:prev,frozenAt:FREEZE};
}

function predict(model,o){
 if(!o||o.decision<FREEZE||o.decision>=END||!Array.isArray(o.vector)||o.vector.length!==FEATURES||o.vector.some(x=>!Number.isFinite(x)||Math.abs(x)>1)||!Number.isFinite(o.volBps)||o.volBps<=0||model.frozenAt!==FREEZE)throw Error("invalid frozen prediction");
 const z=o.vector.map((x,i)=>(x-model.stats[i].mean)/model.stats[i].sd),x=[1,...z.map(v=>clamp(v,-3,3))];
 const outside=z.some(v=>Math.abs(v)>3);
 return model.fits.map(f=>{
  // Fixed partial pooling toward the unconditional prior. Extrapolated
  // features fall back to the prior and no-change, never a trade signal.
  const p=outside?f.prior:clamp(f.prior+.5*(dot(x,f.direction)-f.prior),.05,.95);
  const scale=o.volBps*Math.sqrt(f.minutes),center=outside?0:dot(x,f.point);
  return {minutes:f.minutes,p,pointBps:outside?0:(center+f.residual[1])*scale,p10Bps:(center+f.residual[0])*scale,p90Bps:(center+f.residual[2])*scale,outside};
 });
}

function bucket(){
 return {observed:0,paired:0,outside:0,zeroVol:0,paths:HORIZONS.map(minutes=>({minutes,all:{ridgeBrier:0,priorBrier:0,halfBrier:0,ridgeMAE:0,noChangeMAE:0,coverage:0,width:0},paired:{ridgeBrier:0,analogBrier:0,priorBrier:0,halfBrier:0,ridgeMAE:0,analogMAE:0,noChangeMAE:0}}))};
}

function distance(a,b){return Math.sqrt(sum(a.map((v,i)=>(v-b[i])**2))/10);}

function record(s,o,y,p,train){
 s.observed++;s.outside+=Number(p[0].outside);
 // The original fixed clock contributed two constant time coordinates.
 // Their squared differences are zero, hence original denominator ten.
 const neighbors=train.map(r=>({r,d:distance(r.vector,o.vector)})).filter(v=>v.d<=.35).sort((a,b)=>a.d-b.d||a.r.decision-b.r.decision).slice(0,48).map(v=>v.r);
 if(neighbors.length>=20)s.paired++;
 p.forEach((f,k)=>{
  const yk=y[k],u=Number(yk>0),a=s.paths[k].all,b=s.paths[k].paired;
  const prior=(sum(train.map(r=>Number(r.changes[k]>0)))+10)/(train.length+20);
  const sq=v=>(v-u)**2,mae=Math.abs(yk-f.pointBps);
  a.ridgeBrier+=sq(f.p);a.priorBrier+=sq(prior);a.halfBrier+=sq(.5);a.ridgeMAE+=mae;a.noChangeMAE+=Math.abs(yk);
  a.coverage+=Number(yk>=f.p10Bps&&yk<=f.p90Bps);a.width+=f.p90Bps-f.p10Bps;
  if(neighbors.length>=20){
   const v=neighbors.map(r=>r.changes[k]),q=v.filter(x=>x>0).length/v.length;
   b.ridgeBrier+=sq(f.p);b.analogBrier+=sq(q);b.priorBrier+=sq(prior);b.halfBrier+=sq(.5);
   b.ridgeMAE+=mae;b.analogMAE+=Math.abs(yk-quantile(v,.5));b.noChangeMAE+=Math.abs(yk);
  }
 });
}

function finalize(s){return {...s,paths:s.paths.map(p=>({minutes:p.minutes,all:Object.fromEntries(Object.entries(p.all).map(([k,v])=>[k,s.observed?v/s.observed:null])),paired:Object.fromEntries(Object.entries(p.paired).map(([k,v])=>[k,s.paired?v/s.paired:null]))}))};}

async function runRegularized(rows){
 let last=-1,n=0,gaps=0,buf=[],train=[],model=null,lastDecision=-1;
 const dev=bucket(),validation=bucket();
 for await(const b of rows){
  validate(b,last);if(++n>MAX_ROWS)throw Error("row budget");
  if(last>=0&&b.openTime!==last+MIN){gaps++;buf=[];}last=b.openTime;
  buf.push(b);if(buf.length>WINDOW)buf.shift();
  if(buf.length!==WINDOW||buf[60].openTime%DAY!==12*60*MIN)continue;
  const at=buf[60].openTime+2*MIN;if(at<=lastDecision)throw Error("duplicate decision");lastDecision=at;
  const group=at<DEV_END?dev:validation,o=observe(buf.slice(0,61));
  if(!o){if(at>=FREEZE)group.zeroVol++;continue;}
  if(at<FREEZE){const ready=buf[362].openTime+2*MIN;if(ready<FREEZE){train.push({...o,ready,changes:labels(buf)});if(train.length>MAX_TRAIN)throw Error("training budget");}continue;}
  if(!model)model=fit(train);
  const forecast=predict(model,o);
  // Only after the frozen prediction is built read the target outcomes.
  record(group,o,labels(buf),forecast,train);
 }
 if(!n||!model)throw Error("no evaluable frozen development sample");
 return {version:VERSION,status:"development_cfd_bid_regularized_only",source:SOURCE,action:"WAIT",productionEligible:false,holdoutScored:false,observedAvailabilityVerified:false,productNetVerified:false,independentCalendarVerified:false,calibrated:false,
 sourceRowsRead:n,gaps,trainingDays:train.length,frozenAt:FREEZE,development:finalize(dev),validation:finalize(validation),
 protocol:{training:"2022 H1",development:"2022 H2 previously inspected",validation:"2023–2024 exploratory temporal validation, not independent holdout",fixedClockUTC:"12:00 anchor; modeled decision 12:02",ridge:RIDGE,features:FEATURES,directionShrinkage:.5,trainingTargetClip:6,tradeEvaluation:false,labels:"same modeled anchor-to-horizon returns as v1; not executable returns",holdout:"2025 onward excluded"}};
}
export {VERSION,SOURCE,START,FREEZE,DEV_END,END,fit,predict,observe,labels,runRegularized};
