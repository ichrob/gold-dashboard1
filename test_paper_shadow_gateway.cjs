const assert = require('node:assert/strict');
(async () => {
  const {default: worker} = await import('./ops/source-state/worker.mjs');
  const url = 'https://example.test/v1/paper-shadow/compare';
  const env = {WRITE_TOKEN:'general-fixture', PAPER_COMPARE_TOKEN:'paper-fixture',
    PAPER_SHADOW:{compare:async () => ({status:'matched'})}};
  const request = token => new Request(url, {method:'POST', body:'{}', headers:{
    'Authorization':'Bearer '+token, 'Content-Length':'2',
    'X-Bob-Paper-Family':'confirmed-scenario', 'X-Bob-Next-Digest':'1'.repeat(64)}});
  assert.equal((await worker.fetch(request('general-fixture'), env, {})).status, 403);
  assert.equal((await worker.fetch(request('paper-fixture'), env, {})).status, 200);
  const other = new Request('https://example.test/v1/statistics', {headers:{Authorization:'Bearer paper-fixture'}});
  assert.equal((await worker.fetch(other, env, {})).status, 403);
})().catch(err => { console.error(err); process.exitCode=1; });
