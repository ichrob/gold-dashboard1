import {MIN,DAY,KEYS,observedSnapshot,fitReaction} from './aurum_reaction.mjs';
function selfTest(){
  let count=0;
  const check=(v,msg)=>{if(!v)throw Error(msg);count++;};
  const specs={gold:{instrument:"XAU/USD",source:"SYNTHETIC_GOLD",unit:"price"},dollar:{instrument:"DXY_TEST",source:"SYNTHETIC_USD",unit:"price"},yield:{instrument:"US10Y_TEST",source:"SYNTHETIC_YIELD",unit:"percent"},silver:{instrument:"XAG/USD_TEST",source:"SYNTHETIC_SILVER",unit:"price"},futures:{instrument:"GC_TEST",source:"SYNTHETIC_GC",unit:"price"}};
  function fixture(day,extra=0){
    const decisionAt=day*DAY+12*60*MIN,anchor=decisionAt-2*MIN;
    const movements={dollar:4*Math.sin(day*.41),yield:3*Math.cos(day*.65),silver:5*Math.sin(day*.93),futures:4*Math.cos(day*.27)};
    movements.gold=-.7*movements.dollar-.8*movements.yield+.4*movements.silver+.8*movements.futures+.25*Math.sin(day*1.39)+extra;
    const series=Object.fromEntries(KEYS.map(key=>[key,Array.from({length:31},(_,i)=>{
      const openTime=anchor-(30-i)*MIN,base=key==="yield"?4:key==="dollar"?100:key==="silver"?25:2000;
      const f=i/30,close=key==="yield"?base+movements[key]*f/100:base*(1+movements[key]*f/10000);
      return {...specs[key],openTime,availableAt:openTime+MIN+1000,close,isOpen:false,...(key==="futures"?{contract:"GC_TEST_CONTRACT"}:{})};
    })]));
    return {series,decisionAt};
  }
  const past=Array.from({length:60},(_,i)=>{const f=fixture(i+1);return observedSnapshot(f.series,specs,f.decisionAt);});
  const f=fixture(70,3),current=observedSnapshot(f.series,specs,f.decisionAt),r=fitReaction(current,past,specs);
  check(current.values.gold.length===3&&current.provenance.futures.contract==="GC_TEST_CONTRACT","observed horizons and contract");
  check(Math.abs(current.values.yield[2]-3*Math.cos(70*.65))<1e-8,"yield percentage point converted to bps");
  check(r.status==="descriptive_observed_reaction"&&r.results.length===3,"fit");
  check(r.action==="WAIT"&&!r.productionEligible&&!r.calibrated,"no live decision");
  check(r.distinctDays===60&&r.news==="not_included","explicit limits");
  check(r.results.every(v=>v.residualBps>0&&v.reaction==="STRONGER_THAN_CONTEXT"),"synthetic unexpected strength");
  check(r.results[2].coefficientsBpsPerSD.dollar<0&&r.results[2].coefficientsBpsPerSD.yield<0&&r.results[2].coefficientsBpsPerSD.silver>0,"learn signs from data");
  check(fitReaction(current,past.slice(0,29),specs).status==="insufficient_aligned_days","minimum days");
  check(fitReaction(current,[...past,past[0]],specs).status==="reaction_input_or_fit_invalid","duplicate day");
  check(fitReaction(current,[...past,current],specs).status==="reaction_input_or_fit_invalid","no current day training");
  const wrong={...past[0],provenance:{...past[0].provenance,dollar:{...past[0].provenance.dollar,source:"OTHER"}}};
  check(fitReaction(current,[wrong,...past.slice(1)],specs).status==="reaction_input_or_fit_invalid","mixed source rejected");
  for(const bad of [
    {...f.series,silver:undefined},
    {...f.series,dollar:f.series.dollar.slice(1)},
    {...f.series,yield:f.series.yield.map((v,i)=>i===30?{...v,availableAt:v.openTime+3*MIN}:v)},
    {...f.series,futures:f.series.futures.map((v,i)=>i===10?{...v,contract:"OTHER"}:v)},
    {...f.series,gold:f.series.gold.map((v,i)=>i===15?{...v,openTime:v.openTime+MIN}:v)},
    {...f.series,silver:f.series.silver.map((v,i)=>i===30?{...v,estimated:true}:v)},
    {...f.series,yield:f.series.yield.map((v,i)=>i===30?{...v,unit:"price"}:v)}
  ]){let rejected=false;try{observedSnapshot(bad,specs,f.decisionAt)}catch(e){rejected=true}check(rejected,"invalid input rejected");}
  const constant=past.map(p=>({...p,values:{...p.values,dollar:[0,0,0]}}));
  check(fitReaction(current,constant,specs).status==="reaction_input_or_fit_invalid","no fabricated fit with constant factor");
  const distant=fixture(70,0);distant.series.dollar=distant.series.dollar.map((v,i)=>({...v,close:100*(1+i/30*.01)}));
  const outside=fitReaction(observedSnapshot(distant.series,specs,distant.decisionAt),past,specs);
  check(outside.results.every(x=>x.extrapolated&&x.reaction==="OUT_OF_RANGE")&&outside.fingerprint.every(x=>x===null),"out-of-range gate");
  check(JSON.stringify(r)===JSON.stringify(fitReaction(current,past,specs)),"determinism");
  return count;
}
console.log('AURUM reaction assertions passed: '+selfTest());
