import {test} from 'node:test';
import assert from 'node:assert/strict';
import {requestRepairs, confirmRepairs} from './repair.mjs';

test('external request targets only a stopped worker and preserves two later source proofs', async () => {
  const code='spot-change-worker-stopped';
  const t=1796391326000;
  const scanner={repairSupervision:{state:'external',executor:'external',configurationValid:true,
    running:false,renderAnalysisEnabled:false}, automaticCollection:{enabled:true,running:true},
    auxiliaryWorkers:{[code]:{running:false}}};
  const attempts=await requestRepairs(scanner,'test-only',async(url,init)=>{
    assert.equal(new URL(url).pathname,'/internal/repair-worker');
    assert.equal(init.headers['X-Bob-Worker'],code);
    return Response.json({attempted:true});
  });
  let rows=confirmRepairs({},scanner,attempts,t,t);
  assert.equal(rows[code].state,'awaiting-progress');
  scanner.auxiliaryWorkers[code]={running:true,state:'observed',successfulAt:t-1};
  rows=confirmRepairs(rows,scanner,{},t+30000);
  assert.equal(rows[code].firstAt,undefined);
  scanner.auxiliaryWorkers[code].successfulAt=t+10000;
  rows=confirmRepairs(rows,scanner,{},t+31000);
  rows=confirmRepairs(rows,scanner,{},t+62000);
  assert.equal(rows[code].state,'awaiting-progress');
  scanner.auxiliaryWorkers[code].successfulAt=t+63000;
  rows=confirmRepairs(rows,scanner,{},t+64000);
  assert.equal(rows[code].state,'verified');
  scanner.repairSupervision.executor='local';
  assert.deepEqual(await requestRepairs(scanner,'test-only',()=>assert.fail()),{});
});

test('regressing original source clock cannot turn a repeated sample into a verified repair', () => {
  const code='spot-change-worker-stopped';
  const t=1796391326000;
  const scanner={auxiliaryWorkers:{[code]:{running:true,state:'observed',successfulAt:t+10000}}};
  let rows=confirmRepairs({},scanner,{[code]:'attempted'},t,t);
  rows=confirmRepairs(rows,scanner,{},t+31000);
  assert.equal(rows[code].sourceAt,t+10000);
  scanner.auxiliaryWorkers[code].successfulAt=t+5000;
  rows=confirmRepairs(rows,scanner,{},t+62000);
  assert.equal(rows[code].state,'awaiting-progress');
  assert.equal(rows[code].sourceAt,t+10000);
  scanner.auxiliaryWorkers[code].successfulAt=t+10000;
  rows=confirmRepairs(rows,scanner,{},t+93000);
  assert.equal(rows[code].state,'awaiting-progress');
  scanner.auxiliaryWorkers[code].successfulAt=t+94000;
  rows=confirmRepairs(rows,scanner,{},t+124000);
  assert.equal(rows[code].state,'verified');
  assert.equal(rows[code].sourceAt,t+94000);
});
