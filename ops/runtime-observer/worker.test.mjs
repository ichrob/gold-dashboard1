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

test('invalidates a cached verified release when a current service build diverges', async () => {
  const head='a'.repeat(40);
  let scannerBuild=head, value, ciReads=0;
  const store={async get(){return value},async put(_,raw){value=JSON.parse(raw)}};
  const get=async url=>{
    if(url.includes('actions/workflows')) {
      ciReads++;
      return Response.json({workflow_runs:[{name:'Bob CI',event:'push',head_sha:head,status:'completed',conclusion:'success'}]});
    }
    if(url.includes('api.github')) return Response.json({object:{sha:head}});
    if(url.includes('private-scanner')) return Response.json({status:'ok',build:scannerBuild});
    return Response.json({ok:true,build:head});
  };
  await observe(1800000,store,get);
  assert.equal(value.release.state,'verified');
  assert.equal(ciReads,1);
  scannerBuild='b'.repeat(40);
  await observe(2100000,store,get);
  assert.equal(value.release.state,'unconfirmed');
  assert.equal(ciReads,2);
});

test('invalidates a cached verified release when current health fails', async () => {
  const head='a'.repeat(40);
  let pushHealthy=true, value, ciReads=0;
  const store={async get(){return value},async put(_,raw){value=JSON.parse(raw)}};
  const get=async url=>{
    if(url.includes('actions/workflows')) {
      ciReads++;
      return Response.json({workflow_runs:[{name:'Bob CI',event:'push',head_sha:head,status:'completed',conclusion:'success'}]});
    }
    if(url.includes('api.github')) return Response.json({object:{sha:head}});
    if(url.includes('private-scanner')) return Response.json({status:'ok',build:head});
    return pushHealthy ? Response.json({ok:true,build:head}) : new Response(null,{status:503});
  };
  await observe(1800000,store,get);
  assert.equal(value.release.state,'verified');
  assert.equal(ciReads,1);
  pushHealthy=false;
  await observe(2100000,store,get);
  assert.equal(value.release.state,'unconfirmed');
  assert.equal(value.health.push,false);
  assert.equal(ciReads,2);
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

test('preserves only bounded scanner repair executor evidence without inventing missing proof', async () => {
  const confirmed={state:'external',executor:'external',configurationValid:true,renderAnalysisEnabled:false,running:false};
  const unknown={state:null,executor:null,configurationValid:null,renderAnalysisEnabled:null,running:null};
  for (const [input, expected] of [
    [{...confirmed, requestedExecutor:'private-value', lastCompletedAgeSeconds:42}, confirmed],
    [undefined, unknown],
    [{state:'unknown',executor:'unknown',configurationValid:'true',renderAnalysisEnabled:0,running:'false'}, unknown],
    [{state:'stalled',executor:'local',configurationValid:true,renderAnalysisEnabled:true,running:false},
     {state:'stalled',executor:'local',configurationValid:true,renderAnalysisEnabled:true,running:false}],
    [{state:'external',executor:'external',configurationValid:false,renderAnalysisEnabled:true,running:true},
     {state:'external',executor:'external',configurationValid:false,renderAnalysisEnabled:true,running:true}],
  ]) {
    let snapshot;
    const store={async get(){},async put(_,raw){snapshot=JSON.parse(raw)}};
    await observe(1800000,store,async()=>Response.json({status:'ok',repairSupervision:input}));
    assert.deepEqual(snapshot.inputs.scanner.repairSupervision,expected);
  }
});

