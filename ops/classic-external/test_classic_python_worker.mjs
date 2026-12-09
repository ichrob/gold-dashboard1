// Only synthetic reference vectors and a local workerd instance. No Cloudflare account.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile,readdir} from 'node:fs/promises';
import {join,resolve} from 'node:path';
const requireDep=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=requireDep('miniflare');
const [modelDir,vectorDir]=process.argv.slice(2);
const legacy=await readFile(new URL('../paper-shadow/paper_worker.py',import.meta.url),'utf8');
const boundary=legacy.indexOf('from paper_offload_entry_pilot import');
assert.ok(boundary>0 && legacy.slice(0,boundary).includes('reset_tzpath([str(tz_root)])'));
const entry=legacy.slice(0,boundary)+`
from classic_private_plan import plan

class Default(WorkerEntrypoint):
    async def fetch(self,request):
        packet=json.loads(await request.text())
        result=plan(packet['snapshot'],packet['observationJson'])
        return Response(json.dumps(result,allow_nan=False),headers={'Content-Type':'application/json'})
`;
const modules=[{type:'PythonModule',path:'classic_test_entry.py',contents:entry}];
for(const filename of (await readdir(modelDir)).filter(n=>n.endsWith('.py')).sort()) {
  modules.push({type:'PythonModule',path:filename,contents:await readFile(join(modelDir,filename),'utf8')});
}
// The pinned workerd mounts its embedded standard-library files at startup.
// Its SDK is built in. An explicit PythonRequirement is rejected by this engine.
const runtime=new Miniflare({modules,compatibilityDate:'2026-07-01',compatibilityFlags:['python_workers','disable_python_external_sdk'],
  outboundService:()=>{throw Error('model attempted outbound fetch')}});
try{
  const vectors=(await readdir(vectorDir)).filter(n=>n.endsWith('.json')).sort();
  assert.deepEqual(vectors,[...['backup','chf','issuer'].flatMap(kind=>[0,1,2,3].map(stage=>kind+'-'+stage+'.json')),
    ...Array.from({length:8},(_,i)=>'warning-'+i+'.json')]);
  for(const filename of vectors){
    const {snapshot,observationJson,expected}=JSON.parse(await readFile(join(vectorDir,filename),'utf8'));
    const response=await runtime.dispatchFetch('https://local.test/plan',{method:'POST',body:JSON.stringify({snapshot,observationJson})});
    assert.equal(response.status,200);
    assert.deepEqual(await response.json(),expected);
  }
  console.log('Local Python Worker matched twenty original reference transitions: twelve eight-account issuer/backup/CHF and eight six-arm warning reviews.');
} finally {await runtime.dispose();}
