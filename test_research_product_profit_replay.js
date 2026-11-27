'use strict';
const assert=require('node:assert/strict');
const {pairedProductProfitReplay}=require('./research_product_profit_replay');
function productFixture(direction='SHORT'){
 const at=1800000000000,entry={at,isin:'DE000TEST123',direction,source:'synthetic-fixture',currency:'EUR',quantity:10,bid:4.9,ask:5,estimated:false,delayed:false,productStatus:'active'};
 const observations=[5.2,5.5,6,5.8,5.45,5.1,5.0,4.9,4.8,4.7].map((bid,i)=>({...entry,at:at+(i+1)*60000,bid,ask:bid+.1}));
 return {entry,observations,control:{stop:4,target:8},costs:{currency:'EUR',source:'synthetic fixed cost',entryFee:.2,exitFee:.2,financing:.05,fxCost:.05},horizonMinutes:10};
}
const f=productFixture(),r=pairedProductProfitReplay(f);
assert.equal(r.pairedComplete,true);
assert.equal(r.totalCost,.5);
assert.equal(r.arms.control.exitReason,'horizon');
assert.equal(r.arms.retain75.exitReason,'stop');
assert.equal(r.arms.retain50.exitReason,'stop');
assert.equal(r.arms.retain75.exitObservedBid,5.45);
assert.ok(r.arms.retain75.exitObservedBid<r.arms.retain75.stop);
assert.ok(r.arms.retain75.stop>=r.arms.retain75.initialStop);
assert.equal(r.realOrders,false);
assert.equal(r.executionVerified,false);
assert.equal(pairedProductProfitReplay(productFixture('LONG')).arms.retain75.exitObservedBid,5.45);
assert.equal(pairedProductProfitReplay({...f,costs:{...f.costs,financing:undefined}}).available,false);
assert.equal(pairedProductProfitReplay({...f,costs:{...f.costs,currency:'CHF'}}).available,false);
assert.equal(pairedProductProfitReplay({...f,entry:{...f.entry,estimated:true}}).available,false);
assert.equal(pairedProductProfitReplay({...f,observations:f.observations.slice(2)}).pairedComplete,false);
assert.equal(pairedProductProfitReplay({...f,observations:[{...f.observations[0],productStatus:'knocked-out'}]}).pairedComplete,false);
assert.equal(pairedProductProfitReplay({...f,observations:[{...f.observations[0],isin:'DE000TEST124'}]}).pairedComplete,false);
console.log('Product profit replay: fixed explicit costs, both product directions, observed exit, missing evidence and no live orders');
