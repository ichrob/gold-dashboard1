// Only synthetic reference vectors and a local workerd instance. No Cloudflare account.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile,readdir} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
const requireDep=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=requireDep('miniflare');
const [modelDir,vectorDir]=process.argv.slice(2);
// Reproduce the provider startup snapshot losing a temporarily installed zone.
const cold=spawnSync('python',[fileURLToPath(new URL('test_model_runtime_timezone.py',import.meta.url)),modelDir,vectorDir],
  {encoding:'utf8',timeout:30000,maxBuffer:1024*1024});
assert.equal(cold.status,0,cold.stderr||String(cold.error));
process.stdout.write(cold.stdout);
const entry='classic_model_worker.py';
const modules=[{type:'PythonModule',path:entry,contents:await readFile(join(modelDir,entry),'utf8')}];
for(const filename of (await readdir(modelDir)).filter(n=>n.endsWith('.py')&&n!==entry).sort()) {
  modules.push({type:'PythonModule',path:filename,contents:await readFile(join(modelDir,filename),'utf8')});
}
// The pinned workerd mounts its embedded standard-library files at startup.
// Its SDK is built in. An explicit PythonRequirement is rejected by this engine.
// Miniflare's versionMetadata plugin currently generates one random UUID for
// the workerd binding and a second UUID for getBindings().  Use a fixed JSON
// binding here so the request can exercise the same pinned-version contract
// without weakening the production Worker Version Metadata binding.
const version='11111111-1111-4111-8111-111111111111';
const runtime=new Miniflare({modules,compatibilityDate:'2026-07-01',compatibilityFlags:['python_workers','disable_python_external_sdk'],
  durableObjects:{CLASSIC_COMPUTE:{className:'ClassicModel',useSQLite:true}},
  bindings:{CF_VERSION_METADATA:{id:version,tag:'ci',timestamp:'2026-12-09T00:00:00.000Z'}},
  outboundService:()=>{throw Error('model attempted outbound fetch')}});
try{
  // Model is private DO-only. The ordinary Python Worker must not be used.
  assert.equal((await runtime.dispatchFetch('https://model.internal/classic-plan',{method:'POST',
    headers:{'X-Bob-Classic-Model-Version':version},body:'{}'})).status,404);
  const namespace=await runtime.getDurableObjectNamespace('CLASSIC_COMPUTE');
  const compute=namespace.get(namespace.idFromName('classic-model-v1'));
  const vectors=(await readdir(vectorDir)).filter(n=>n.endsWith('.json')).sort();
  const legacy=[...['backup','chf','issuer'].flatMap(kind=>[0,1,2,3].map(stage=>kind+'-'+stage+'.json')),
    ...Array.from({length:8},(_,i)=>'warning-'+i+'.json')];
  const guarded=['guarded-opening.json','guarded-held-valuation.json'];
  assert.deepEqual(vectors,[...legacy,...guarded].sort());
  const model=(snapshot,observationJson)=>compute.fetch('https://model.internal/classic-plan',{
    method:'POST',headers:{'X-Bob-Classic-Model-Version':version},
    body:JSON.stringify({snapshot,observationJson})});
  // The economic reference vectors remain independently compared in the
  // isolated native-SQLite tests. None is a runtime entry authorization.
  // In particular the backup/CHF research opening must now be rejected.
  for(const filename of legacy){
    const {snapshot,observationJson}=JSON.parse(await readFile(join(vectorDir,filename),'utf8'));
    assert.equal((await model(snapshot,observationJson)).status,422,filename);
  }
  for(const filename of guarded){
    const {snapshot,observationJson,expected}=JSON.parse(await readFile(join(vectorDir,filename),'utf8'));
    const response=await model(snapshot,observationJson);
    assert.equal(response.status,200,filename);
    assert.equal(response.headers.get('X-Bob-Classic-Model-Version'),version);
    assert.deepEqual(await response.json(),expected);
  }
  const first=JSON.parse(await readFile(join(vectorDir,'guarded-opening.json'),'utf8'));
  const original=JSON.parse(first.observationJson);
  const {now,classicMarket,monitoring,issuerFx=null}=original.sample;
  const projection=await compute.fetch('https://model.internal/classic-select-inputs',{method:'POST',
    headers:{'X-Bob-Classic-Model-Version':version},
    body:JSON.stringify({now,classicMarket,monitoring,quotes:original.quotes,issuerFx})});
  assert.equal(projection.status,200);
  assert.equal(projection.headers.get('X-Bob-Classic-Model-Version'),version);
  const projected=await projection.json();
  assert.equal(Object.keys(projected.markets).length,8);
  assert.deepEqual(Object.keys(projected.quotes),Object.keys(original.quotes));
  assert.deepEqual(projected.entryQuoteIsins,original.sample.productInputEvidence.entryQuoteIsins);
  // A rewritten digest is not an admission bypass.
  const bad=structuredClone(original);
  delete bad.quotes[projected.entryQuoteIsins[0]].venueAction;
  const raw=JSON.stringify(bad),inputSha=createHash('sha256').update(raw).digest('hex');
  assert.equal((await model({...first.snapshot,inputSha},raw)).status,422);
  assert.equal((await compute.fetch('https://model.internal/classic-plan',{method:'POST',
    headers:{'X-Bob-Classic-Model-Version':'22222222-2222-4222-8222-222222222222'},body:'{}'})).status,409);
  console.log('Local Python Worker/SQLite compute object: guarded firm opening and held-only valuation matched; all twenty legacy unbound reference vectors rejected as runtime inputs.');
} finally {await runtime.dispose();}
