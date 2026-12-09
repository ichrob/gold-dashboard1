import assert from 'node:assert/strict';
import test from 'node:test';
import {dispatchClassicTick} from './classic-dispatch.mjs';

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
      return Response.json({campaign:'classic-cloudflare-20261209',slot:60000,status:'booked'});}
  }};
  assert.equal((await dispatchClassicTick(env,1800000000)).status,'booked');
  assert.equal(seen.url,'https://classic.internal/v1/tick');
  assert.deepEqual(seen.body,{scheduledTime:1800000000});
  assert.equal(seen.options.headers.Authorization,'Bearer '+token);
});

test('classic dispatch rejects provider failures and malformed receipts',async()=>{
  for (const response of [new Response('{}',{status:503}),Response.json({status:'booked',slot:1}),
      Response.json({campaign:'classic-cloudflare-20261209',status:'blocked',slot:1})]) {
    const env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_DISPATCH_TOKEN:'s'.repeat(32),CLASSIC_WRITER:{fetch:async()=>response}};
    await assert.rejects(dispatchClassicTick(env,1800000),/classic dispatch/);
  }
});
