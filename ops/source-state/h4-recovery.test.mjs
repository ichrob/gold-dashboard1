import assert from 'node:assert/strict';
import {h4Context} from './worker.mjs';
const H=3600000,T=Date.parse('2026-12-10T08:00Z');
const b=(openTime,i=0)=>JSON.stringify({openTime,open:4,high:10+i,low:2,close:5+i,
  instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5',isOpen:false});
const f={'4h':[b(T-4*H),b(T+4*H)],'1h':[],'15m':[]};
const run=()=>h4Context(f,T+8*H);
assert.equal(run().available,false);
f['15m']=Array.from({length:16},(_,i)=>b(T+i*H/4,i));
assert.equal(run().derived[0].close,20);
f['1h']=Array.from({length:4},(_,i)=>b(T+i*H,i));
assert.equal(run().derived[0].high,13);
f['15m'].pop();
f['1h'][2]=f['1h'][1];
assert.equal(run().available,false);
const w=h4Context({'4h':[b(1797019200000),b(1797192000000)],'1h':[],'15m':[]},1797206400000);
assert.equal(w.weekend.length,11);
assert.equal(w.available,false);
assert.deepEqual(w.derived,[]);
