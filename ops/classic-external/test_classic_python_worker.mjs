// Only synthetic reference vectors and a local workerd instance. No Cloudflare account.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile,readdir} from 'node:fs/promises';
import {join,resolve} from 'node:path';
const requireDep=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=requireDep('miniflare');
const [modelDir,vectorDir]=process.argv.slice(2);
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
  const vectors=(await readdir(vectorDir)).filter(n=>n.endsWith('.json')).sort();
  assert.deepEqual(vectors,[...['backup','chf','issuer'].flatMap(kind=>[0,1,2,3].map(stage=>kind+'-'+stage+'.json')),
    ...Array.from({length:8},(_,i)=>'warning-'+i+'.json')]);
  for(const filename of vectors){
    const {snapshot,observationJson,expected}=JSON.parse(await readFile(join(vectorDir,filename),'utf8'));
    const response=await runtime.dispatchFetch('https://model.internal/classic-plan',{method:'POST',
      headers:{'X-Bob-Classic-Model-Version':version},body:JSON.stringify({snapshot,observationJson})});
    assert.equal(response.status,200);
    assert.equal(response.headers.get('X-Bob-Classic-Model-Version'),version);
    assert.deepEqual(await response.json(),expected);
  }
  const first=JSON.parse(await readFile(join(vectorDir,'backup-0.json'),'utf8'));
  const original=JSON.parse(first.observationJson);
  const {now,classicMarket,monitoring,issuerFx=null}=original.sample;
  const projection=await runtime.dispatchFetch('https://model.internal/classic-select-inputs',{method:'POST',
    headers:{'X-Bob-Classic-Model-Version':version},
    body:JSON.stringify({now,classicMarket,monitoring,quotes:original.quotes,issuerFx})});
  assert.equal(projection.status,200);
  assert.equal(projection.headers.get('X-Bob-Classic-Model-Version'),version);
  const projected=await projection.json();
  assert.equal(Object.keys(projected.markets).length,8);
  assert.deepEqual(Object.keys(projected.quotes),Object.keys(original.quotes));
  assert.equal((await runtime.dispatchFetch('https://model.internal/classic-plan',{method:'POST',
    headers:{'X-Bob-Classic-Model-Version':'22222222-2222-4222-8222-222222222222'},body:'{}'})).status,409);
  console.log('Local Python Worker/SQLite compute object matched twenty original reference transitions: twelve eight-account issuer/backup/CHF and eight six-arm warning reviews.');
} finally {await runtime.dispose();}
