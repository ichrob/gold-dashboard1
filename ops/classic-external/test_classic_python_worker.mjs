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
// The pinned CPython 3.13 workerd lockfile supplies native sqlite3 as a
// separate, versioned PythonRequirement. Bobs deployed Python package also
// uses the built-in Worker SDK with disable_python_external_sdk.
modules.push({type:'PythonRequirement',path:'sqlite3',contents:'sqlite3'});
const runtime=new Miniflare({modules,compatibilityDate:'2026-07-01',compatibilityFlags:['python_workers','disable_python_external_sdk'],
  outboundService:()=>{throw Error('model attempted outbound fetch')}});
try{
  for(const stage of [0,1,2,3]){
    const {snapshot,observationJson,expected}=JSON.parse(await readFile(join(vectorDir,stage+'.json'),'utf8'));
    const response=await runtime.dispatchFetch('https://local.test/plan',{method:'POST',body:JSON.stringify({snapshot,observationJson})});
    assert.equal(response.status,200);
    assert.deepEqual(await response.json(),expected);
  }
  console.log('Local Python Worker matched the four eight-account reference transitions.');
} finally {await runtime.dispose();}
