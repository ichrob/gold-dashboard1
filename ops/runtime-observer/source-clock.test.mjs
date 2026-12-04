import assert from 'node:assert/strict';
import test from 'node:test';
import {sourceWindow} from './source-clock.mjs';
test('ten source slots continue after a timeout without replaying the late slot',async()=>{
  let t=301100, slots=[];
  const get=async (url,init)=>{
    slots.push(+init.headers['X-Bob-Source-Slot']);
    if(slots.length===3)throw Error('timeout');
    return new Response(null,{status:204});
  };
  await assert.rejects(sourceWindow(301000,'test',get,()=>t,async ms=>{t+=ms}));
  assert.deepEqual(slots,Array.from({length:10},(_,i)=>300+i*30));
});
