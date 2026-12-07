import {MIN,DAY} from './aurum_shadow.mjs';
import {SOURCE,START,FREEZE,DEV_END,END,fit,predict,observe,labels,runRegularized} from './aurum_regularized.mjs';
const FEATURES=8;
async function selfTest(){
 let n=0;const check=(v,m)=>{if(!v)throw Error(m);n++;};
 function fixture(day,k=0){return Array.from({length:363},(_,i)=>{
  const d=.11*Math.sin(k*.43),base=1800+d*i+Math.sin(i*.15+k)*.11,close=base+d*.7;
  return {instrument:"XAU/USD",source:SOURCE,openTime:day+11*60*MIN+i*MIN,open:base,close,high:Math.max(base,close)+.04,low:Math.min(base,close)-.04,isOpen:false};
 });}
 const training=Array.from({length:80},(_,i)=>fixture(START+i*DAY,i)).flat(),dev=Array.from({length:4},(_,i)=>fixture(FREEZE+i*DAY,i+1)).flat(),valid=Array.from({length:3},(_,i)=>fixture(DEV_END+i*DAY,i+8)).flat(),data=[...training,...dev,...valid];
 const r=await runRegularized(data);
 check(r.trainingDays===80&&r.development.observed===4&&r.validation.observed===3,"time split");
 check(r.action==="WAIT"&&!r.productionEligible&&!r.holdoutScored&&!r.protocol.tradeEvaluation,"research only");
 check(r.development.paths.length===7&&r.validation.paths.length===7,"all horizons");
 check(r.development.paths.every(x=>x.all.ridgeBrier>=0&&x.all.ridgeBrier<=1&&x.all.halfBrier===.25),"proper scores");
 check(r.validation.paths.every(x=>x.all.ridgeMAE>=0&&x.all.coverage>=0&&x.all.coverage<=1&&x.all.width>=0),"interval metrics");
 check(r.development.paired<=r.development.observed,"paired coverage");
 const r2=await runRegularized([...training,...dev.map((b,i)=>i%363>100?{...b,open:b.open+100,close:b.close+100,high:b.high+100,low:b.low+100}:b),...valid]);
 check(JSON.stringify(r.validation)===JSON.stringify(r2.validation),"development outcomes cannot change frozen validation");
 check(JSON.stringify(r)===JSON.stringify(await runRegularized(data)),"determinism");
 const gap=await runRegularized([...training,...dev.filter((_,i)=>i!==100),...valid]);check(gap.development.observed===3,"gap discarded");
 const rows=Array.from({length:80},(_,i)=>{const w=fixture(START+i*DAY,i);return {...observe(w.slice(0,61)),ready:w[362].openTime+2*MIN,changes:labels(w)};});
 const model=fit(rows),o=observe(fixture(FREEZE,3).slice(0,61)),pred=predict(model,o);
 check(pred.every(p=>p.p>=.05&&p.p<=.95),"bounded probability");
 const far=predict(model,{...o,vector:Array(FEATURES).fill(1)});
 check(far.every(p=>p.outside&&p.pointBps===0),"extrapolation fallback");
 for(const bad of [[],[...data,data[0]],[...data,fixture(END)[0]],data.map((b,i)=>i===0?{...b,availableAt:b.openTime+MIN}:b),data.map((b,i)=>i===0?{...b,source:"OTHER"}:b),[...training.slice(0,59*363),...dev,...valid]]){let failed=false;try{await runRegularized(bad)}catch(e){failed=true}check(failed,"invalid input rejected");}
 let failed=false;try{fit([...rows,{...rows.at(-1),decision:FREEZE,ready:FREEZE+302*MIN}])}catch(e){failed=true}check(failed,"future label rejected");
 return n;
}
console.log('AURUM regularized assertions passed: '+await selfTest());
