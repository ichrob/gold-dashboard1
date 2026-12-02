import test from 'node:test';
import assert from 'node:assert/strict';
import {observe} from './worker.mjs';

test('polls health separately and requires successful CI and two matching builds', async () => {
  const head='a'.repeat(40);
  let value, ciReads=0;
  const store={async get(){return value},async put(_, raw){value=JSON.parse(raw)}};
  const get=async url=>{
    if(url.includes('actions/workflows')) ciReads++;
    const data=url.includes('actions/workflows')?{workflow_runs:[{name:'Bob CI',event:'push',head_sha:head,status:'completed',conclusion:'success'}]}:
      url.includes('api.github')?{object:{sha:head}}:url.includes('private-scanner')?{status:'ok',build:head}:{ok:true,build:head};
    return Response.json(data);
  };
  await observe(1800000,store,get);
  assert.equal(value.release.state,'verified');
  await observe(2100000,store,get);
  assert.equal(ciReads,1);
  await observe(3600000,store,async()=>new Response(null,{status:503}));
  assert.equal(value.release.state,'unconfirmed');
  assert.equal(value.health.scanner,false);
});

test('preserves only a confirmed owner pause in the watchdog input', async () => {
  for (const [state, pauseReason, expected] of [
    ['paused', 'owner-storage-pause', {state:'paused', pauseReason:'owner-storage-pause'}],
    ['paused', 'untrusted', {state:'degraded'}],
    ['degraded', 'owner-storage-pause', {state:'degraded'}],
  ]) {
    let snapshot;
    const store = {async get(){}, async put(_, raw){snapshot = JSON.parse(raw)}};
    await observe(1800000, store, async () => Response.json({ok:true, paperObservation:{state, pauseReason}}));
    assert.deepEqual(snapshot.inputs.push.paperObservation, expected);
  }
});
