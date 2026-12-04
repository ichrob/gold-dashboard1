const assert=require('assert');
const NativeDate=Date, now=Date.parse('2026-10-06T09:12:00Z');
global.Date=class extends NativeDate{constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}};
const {evaluate}=require('./background_analysis');
const plain=x=>JSON.parse(JSON.stringify(x));
for(const slope of [.1,-.1,0]){
 const bars={};
 for(const [tf,step] of Object.entries({'5m':300000,'15m':900000,'1h':3600000,'4h':14400000})){
  const end=Math.floor(now/step)*step;
  bars[tf]=Array.from({length:240},(_,i)=>({openTime:end-(240-i)*step,open:4100+i*slope,high:4104+i*slope,low:4096+i*slope,close:4100+i*slope+Math.sin(i/8),isOpen:false,instrument:'XAU/USD'}));
 }
 const bundle={spots:{xaus:4124,is_genuine_xauusd_spot:true,spot_price_as_of:new Date(now).toISOString()},history:{bars_by_tf:bars}};
 for(const timeframe of ['5m','15m','1h']){
  const input={bundle,timeframe,learningPolicy:{campaign:'entry-filter-v1-20261009',base:'intraday-trend-follow-v7',variant:'baseline',version:'baseline',issuedAt:now,expiresAt:now+120000},trade:{active:true,dir:slope<0?'SHORT':'LONG'}};
  const checked=evaluate(input);
  assert.equal(checked.analysisSnapshot.closedInputBars,240);
  assert.equal(checked.analysisSnapshot.firstInputOpenTime,bars[timeframe][0].openTime);
  assert.equal(checked.analysisSnapshot.lastInputOpenTime,bars[timeframe].at(-1).openTime);
  if(timeframe==='15m'){
   const mixed=[...bars[timeframe].slice(1),{...bars[timeframe].at(-1),isOpen:true}];
   const observed=evaluate({...input,bundle:{...bundle,history:{bars_by_tf:{...bars,[timeframe]:mixed}}}}).analysisSnapshot;
   assert.equal(observed.closedInputBars,239);
   assert.equal(observed.firstInputOpenTime,mixed[0].openTime);
   assert.equal(observed.lastInputOpenTime,mixed.at(-2).openTime);
  }
  assert.equal(checked.relaxedPaper.paperOnly,true);
  assert.equal(checked.relaxedPaper.gate.maxDeviationAtr,2.5);
  assert.equal(checked.relaxedPaper.plan,null,'active monitor never becomes paper entry');
  assert.equal(checked.entryTimingGate.maxDeviationAtr,1.5);
  if(slope<0)assert.equal(checked.direction,'SHORT');
  assert.deepStrictEqual(plain(evaluate(input)),plain(evaluate(input,{render:true})),timeframe+' slope '+slope);
 }
 for(const side of ['LONG','SHORT']){
  const result=evaluate({bundle,timeframe:'15m',monitorDirection:side});
  assert(result.monitorPlan,'An existing purchase needs a monitor plan independent of new entry direction');
  assert.equal(result.monitorPlan.direction,side);
  assert(side==='LONG'?result.monitorPlan.stop<result.monitorPlan.entry:result.monitorPlan.stop>result.monitorPlan.entry);
 }
 bundle.spots.spot_error='offline';
 assert(!evaluate({bundle,monitorDirection:'LONG'}).monitorPlan,'No monitoring start from stale source data');
 assert.deepStrictEqual(plain(evaluate({bundle})),plain(evaluate({bundle},{render:true})));
}
console.log('Worker and dashboard outputs match for LONG/SHORT/neutral paths, all timeframes, stop/target and spot outages.');
