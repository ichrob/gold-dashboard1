import assert from 'node:assert/strict';
import {reserveR2Budget} from './reserve.mjs';
import {refreshR2Budget} from './refresh.mjs';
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


// Snapshot refresh is a separate, conservative, same-period operation.
const snapshot={periodStartMs:1000,periodEndMs:5000,observedMs:2000,
  peakBytesUpper:100,classAUpper:2,classBUpper:3,
  coverageVerified:true,standardOnlyVerified:true};
const refreshAck={success:true,meta:{changes:1},results:[
  {observed_ms:2000,period_start_ms:1000,period_end_ms:5000}]};
let refreshCalls=0;
const refreshDb=(result,throws=false)=>({prepare(sql){
  assert.match(sql,/UPDATE bob_r2_budget_state_v1 SET/);
  assert.doesNotMatch(sql,/reserved_(bytes|a|b)\s*=/);
  assert.match(sql,/observed_ms < \?/);
  return {bind(...args){
    assert.deepEqual(args,[2000,100,2,3,1000,5000,2000,2000,2000]);
    return {async all(){refreshCalls++;if(throws)throw Error('lost ACK');return result}};
  }};
}});
assert.equal(await refreshR2Budget(refreshDb(refreshAck),snapshot),true);
for(const invalid of [
  {...snapshot,coverageVerified:false}, {...snapshot,standardOnlyVerified:false},
  {...snapshot,observedMs:5000}, {...snapshot,observedMs:999},
  {...snapshot,classAUpper:-1}, {...snapshot,classBUpper:1.5},
  {...snapshot,peakBytesUpper:Number.MAX_SAFE_INTEGER+1},
]) assert.equal(await refreshR2Budget(refreshDb(refreshAck),invalid),false);
for(const ack of [
  {...refreshAck,meta:{changes:0}}, {...refreshAck,meta:{changes:2}},
  {...refreshAck,results:[]}, {...refreshAck,results:[{...refreshAck.results[0],observed_ms:1999}]},
  {...refreshAck,results:[{...refreshAck.results[0],period_end_ms:6000}]},
  {...refreshAck,success:false},
]) assert.equal(await refreshR2Budget(refreshDb(ack),snapshot),false);
assert.equal(await refreshR2Budget(refreshDb(null,true),snapshot),false);
assert.equal(refreshCalls,8);
console.log('15 snapshot refresh validation and ACK checks passed');
