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

test('late-minute provider triggers keep half-minute spacing across window boundaries',async()=>{
  let t=326000;
  const values=[];
  const get=async()=>{values.push(t);return new Response(null,{status:204});};
  const sleep=async ms=>{t+=ms;};
  await sourceWindow(t,'test',get,()=>t,sleep);
  t=626000;
  await sourceWindow(t,'test',get,()=>t,sleep);
  assert.equal(values.length,20);
  assert.ok(values.slice(1).every((value,i)=>value-values[i]===30000));
});
