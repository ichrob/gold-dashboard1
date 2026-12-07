import {MIN,DAY,sessionRecords,evaluate,simulate} from './aurum_shadow.mjs';
function makeSynthetic(day,n=780){
  return Array.from({length:n},(_,i)=>{const openTime=day*DAY+i*MIN,open=2000+i*.2;return {instrument:"XAU/USD",source:"SYNTHETIC_TEST",openTime,availableAt:openTime+MIN+1000,isOpen:false,open,high:open+.23,low:open-.03,close:open+.2};});
}

function selfTest(){
  let count=0;const check=(v,msg)=>{if(!v)throw Error(msg);count++;};
  const source="SYNTHETIC_TEST",costBps=.1;
  const options={source,costBps,asOf:100*DAY};
  const sessions=Array.from({length:25},(_,i)=>makeSynthetic(i+1));
  const library=sessions.flatMap(raw=>sessionRecords(raw,options));
  const query=makeSynthetic(100,121),asOf=query.at(-1).openTime+2*MIN;
  const opts={source,costBps,asOf},res=evaluate(query,library,opts);
  check(library.length>25,"training windows");
  check(res.productionEligible===false&&res.action==="WAIT","no live action");
  check(res.distinctDays===25,"one neighbor per day");
  check(res.paths.length===7&&res.alternatives.length===52,"all paths and paired actions");
  check(res.paths.every(x=>x.upFraction===1),"synthetic rise direction");
  check(res.alternatives.some(x=>x.mode==="NO_TRADE"&&x.scoreBps===0),"no-trade control");
  check(res.bestAlternative.scoreBps>=0,"no forced negative trade");
  check(evaluate(query,[],opts).reason==="insufficient_distinct_similar_days","sample gate");
  check(evaluate(query,library,{...opts,asOf:asOf+MIN}).reason==="stale_or_unavailable","stale gate");
  check(evaluate(query,[...library,library[0]],opts).reason==="duplicate_training_decision","duplicate gate");
  check(evaluate(query,[...library,{...library[0],matureAt:asOf}],opts).reason==="training_provenance_or_time_invalid","future label gate");
  const gap=query.filter((_,i)=>i!==10);
  check(evaluate(gap,library,opts).reason==="invalid_market_input","gap gate");
  const bad=query.map((b,i)=>i===10?{...b,isOpen:true}:b);
  check(evaluate(bad,library,opts).reason==="invalid_market_input","open candle gate");
  const revised=query.map((b,i)=>i===10?{...b,availableAt:b.openTime+3*MIN}:b);
  check(evaluate(revised,library,opts).reason==="invalid_market_input","late revision gate");
  const mixed=query.map((b,i)=>i===10?{...b,source:"OTHER"}:b);
  check(evaluate(mixed,library,opts).reason==="invalid_market_input","source gate");
  const ambiguous=makeSynthetic(1,400);ambiguous[63]={...ambiguous[63],high:ambiguous[63].open+10,low:ambiguous[63].open-10};
  check(simulate(ambiguous,60,1,{side:"LONG",mode:"NOW"},30,0).exit==="stop","stop before target");
  check(simulate(ambiguous,60,1,{side:"SHORT",mode:"NOW"},30,0).exit==="stop","short stop before target");
  check(simulate(ambiguous,60,1,{side:"NONE",mode:"NO_TRADE"},30,0).net===0,"no trade zero");
  const cost0=simulate(sessions[0],60,1,{side:"LONG",mode:"NOW"},30,0),cost1=simulate(sessions[0],60,1,{side:"LONG",mode:"NOW"},30,1);
  check(cost1.net<cost0.net,"roundtrip costs");
  check(JSON.stringify(res)===JSON.stringify(evaluate(query,library,opts)),"determinism");
  return count;
}
console.log('AURUM synthetic assertions passed: '+selfTest());
