import assert from 'node:assert/strict';
import {reserveR2Budget} from './reserve.mjs';
let calls=0;
const make=(result,throws=false)=>({prepare(sql){assert.match(sql,/INSERT INTO bob_r2_budget_reservations_v1/);assert.match(sql,/RETURNING reservation_id/);return {bind(...args){assert.equal(args[0],'id');assert.equal(args[2],1);return {async all(){calls++;if(throws)throw Error('response lost');return result}}}}}});
const valid={bytes:1,classA:1,classB:1};
const ack={success:true,meta:{changes:2},results:[{reservation_id:'id'}]};
assert.equal(await reserveR2Budget(make(ack),'id',valid),true);
for(const bad of [
  {...ack,meta:{changes:1}},{...ack,meta:{changes:0}},
  {...ack,results:[]},{...ack,results:[{reservation_id:'other'}]},
  {...ack,results:[{reservation_id:'id'},{reservation_id:'id'}]},
  {...ack,success:false}, {...ack,meta:undefined},
]) assert.equal(await reserveR2Budget(make(bad),'id',valid),false);
assert.equal(await reserveR2Budget(make(null,true),'id',valid),false);
assert.equal(await reserveR2Budget(make(ack),'id',{...valid,bytes:-1}),false);
assert.equal(await reserveR2Budget(make(ack),'../id',valid),false);
assert.equal(calls,9);console.log('11 JS checks passed');
