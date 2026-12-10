import assert from 'node:assert/strict';
import test from 'node:test';
import {dispatchClassicTick,classicTradingMinute,classicCronMinute} from './classic-dispatch.mjs';
const minute=Date.parse('2026-12-09T10:00:00Z');

test('classic dispatch stays off without an explicit opt-in',async()=>{
  let calls=0;
  const out=await dispatchClassicTick({CLASSIC_WRITER:{fetch(){calls++;}}},1800000);
  assert.deepEqual(out,{status:'disabled'});
  assert.equal(calls,0);
});

test('classic dispatch sends only the scheduled clock to the private service',async()=>{
  let seen;
  const token='s'.repeat(32);
  const env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_DISPATCH_TOKEN:token,CLASSIC_WRITER:{
    async fetch(url,options){seen={url,options,body:JSON.parse(options.body)};
      return Response.json({campaign:'classic-cloudflare-20261209',slot:minute/30000,status:'booked'});}
  }};
  assert.equal((await dispatchClassicTick(env,minute)).status,'booked');
  assert.equal(seen.url,'https://classic.internal/v1/tick');
  assert.deepEqual(seen.body,{scheduledTime:minute});
  assert.equal(seen.options.headers.Authorization,'Bearer '+token);
});

test('classic dispatch rejects provider failures and malformed receipts',async()=>{
  for (const response of [new Response('{}',{status:503}),Response.json({status:'booked',slot:1}),
      Response.json({campaign:'classic-cloudflare-20261209',status:'blocked',slot:1})]) {
    const env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_DISPATCH_TOKEN:'s'.repeat(32),CLASSIC_WRITER:{fetch:async()=>response}};
    await assert.rejects(dispatchClassicTick(env,minute),/classic dispatch/);
  }
});

test('no classic provider call outside the original Zurich session or cohort closure dates',async()=>{
  let calls=0;
  const env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_DISPATCH_TOKEN:'s'.repeat(32),
    CLASSIC_WRITER:{fetch:()=>{calls++;throw Error('unexpected provider call');}}};
  for(const stamp of ['2026-12-09T06:59:00Z','2026-12-09T21:00:00Z',
    '2026-12-12T12:00:00Z','2026-12-24T12:00:00Z','2026-12-31T12:00:00Z','2027-01-01T12:00:00Z',
    '2026-07-01T05:59:00Z']){
    const clock=Date.parse(stamp);
    assert.equal(classicTradingMinute(clock),false);
    assert.deepEqual(await dispatchClassicTick(env,clock),{status:'outside-session'});
  }
  for(const stamp of ['2026-12-09T07:00:00Z','2026-12-09T20:59:00Z','2026-07-01T06:00:00Z'])
    assert.equal(classicTradingMinute(Date.parse(stamp)),true);
  await assert.rejects(dispatchClassicTick(env,minute+1),/clock/);
  assert.equal(calls,0);
});

test('waiting for original products never issues a slot receipt',async()=>{
 const packet={campaign:'classic-cloudflare-20261209',scheduledTime:minute,status:'waiting-for-original-products',booked:false};
 const dispatch=(p)=>dispatchClassicTick({CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_DISPATCH_TOKEN:'x'.repeat(32),CLASSIC_WRITER:{fetch:async()=>Response.json(p,{status:503})}},minute);
 assert.deepEqual(await dispatch(packet),packet);
 for(const p of [{...packet,slot:1},{...packet,booked:true},{...packet,scheduledTime:minute-60000}])
   await assert.rejects(dispatch(p));
});

test('provider seconds preserve the one source minute and reject invalid timestamps',()=>{
  const t=1796889120000;
  for(const offset of [0,1,2000,59999])assert.equal(classicCronMinute(t+offset),t);
  assert.equal(classicCronMinute(t+60000),t+60000);
  for(const x of [null,NaN,0,123.5,-1])assert.throws(()=>classicCronMinute(x));
});
