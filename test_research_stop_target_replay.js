'use strict';
const assert=require('node:assert/strict');
const {pairedStopReplay}=require('./research_stop_target_replay');
function fixture(direction='LONG'){
 const at=1800000000000,minute=60000;
 const history=Array.from({length:80},(_,i)=>({openTime:at-(80-i)*minute,open:3600,high:3601,low:3599,close:3600,instrument:'XAU/USD',source:'fixture-bars',estimated:false,isOpen:false}));
 const entry={at,price:3600,direction,instrument:'XAU/USD',source:'fixture-spot',estimated:false};
 const sign=direction==='LONG'?1:-1;
 const observations=Array.from({length:10},(_,i)=>({...entry,at:at+(i+1)*minute,price:3600+sign*(i+1)*.9}));
 return {entry,history,observations,control:{stop:3600-sign*10,target:3600+sign*20},horizonMinutes:10};
}
for(const direction of ['LONG','SHORT']){
 const r=pairedStopReplay(fixture(direction));
 assert.equal(r.pairedComplete,true);
 assert.equal(r.arms.control.exitReason,'horizon');
 assert.equal(r.arms.structure1m.exitReason,'target');
 assert.equal(r.arms.structure5m.exitReason,'target');
 assert.ok(r.arms.structure1m.grossSpotMove>=6);
 assert.equal(r.realOrders,false);
 assert.equal(r.productNetResult,null);
}
const f=fixture();
assert.equal(pairedStopReplay({...f,history:f.history.slice(1)}).available,false);
assert.equal(pairedStopReplay({...f,history:f.history.map((b,i)=>i===2?{...b,estimated:true}:b)}).available,false);
assert.equal(pairedStopReplay({...f,history:f.history.map((b,i)=>i===2?{...b,source:'other'}:b)}).available,false);
assert.equal(pairedStopReplay({...f,control:{stop:3610,target:3620}}).available,false);
assert.equal(pairedStopReplay({...f,horizonMinutes:301}).available,false);
const gap=pairedStopReplay({...f,observations:f.observations.slice(2)});
assert.equal(gap.pairedComplete,false);
assert.equal(gap.arms.control.status,'inconclusive');
const future={...f.history.at(-1),openTime:f.entry.at,high:9999};
assert.equal(pairedStopReplay({...f,history:[...f.history,future]}).arms.structure1m.stop,pairedStopReplay(f).arms.structure1m.stop);
const stop=pairedStopReplay({...f,observations:[{...f.entry,at:f.entry.at+60000,price:3590}]});
assert.equal(stop.arms.structure1m.exitObservedSpot,3590);
assert.equal(stop.arms.structure1m.giveback,10);
assert.equal(pairedStopReplay({...f,observations:[]}).pairedComplete,false);
console.log('Paired stop replay: LONG/SHORT, original bars, no lookahead, gaps, observed exits, no broker results');
