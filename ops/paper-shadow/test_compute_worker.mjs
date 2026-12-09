// Real local workerd/Python DO parity for the two existing shadow families.
// All market observations and accounts are synthetic; no provider/network.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {spawnSync} from 'node:child_process';

const root=resolve(new URL('../..',import.meta.url).pathname);
const requireDep=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=requireDep('miniflare');
const version='11111111-2222-4333-8444-555555555555';
const moduleNames=['paper_offload_entry_pilot.py','paper_offload_simulation_tick.py',
  'confirmed_scenario_shadow.py','independent_intraday_paper.py','intraday_timing_study.py',
  'rapid_leverage_study.py','paper_ema_paired_cohort.py','paper_shadow_studies.py',
  'entry_opportunity_study.py'];
const modules=[{type:'PythonModule',path:'paper_worker.py',
  contents:await readFile(new URL('paper_worker.py',import.meta.url),'utf8')}];
for(const name of moduleNames)modules.push({type:'PythonModule',path:name,
  contents:await readFile(resolve(root,name),'utf8')});
modules.push({type:'PythonModule',path:'paper_simulation.py',
  contents:await readFile(new URL('paper_simulation.py',import.meta.url),'utf8')});
const fixtureCode=`
import hashlib,json,sys
import confirmed_scenario_shadow as shadow
import independent_intraday_paper as intraday
from paper_offload_entry_pilot import canonical,digest
from test_independent_intraday_paper import fixture,next_spot,NOW
def offline(event,args):
    if event.startswith("socket.") or event in ("subprocess.Popen","os.system"):
        raise AssertionError("Unexpected external I/O")
sys.addaudithook(offline)
bundle,market=fixture()
vectors=[]
for name,model in (("confirmed-scenario",shadow),("independent-intraday",intraday)):
    extra={"profiles":{}} if model is shadow else {}
    state=model.advance(model.seed(NOW-30000),bundle,market,NOW,**extra)
    saved=None
    for at in (NOW+30000,NOW+60000):
        sample=next_spot(bundle,at,bundle["spots"]["xaus"])
        req=dict(protocol="bob-paper-tick-v1",state=state,expectedStateDigest=digest(state),
                 now=at,bundle=sample,market=market,**extra)
        envelope={"snapshot":canonical(req).decode()}
        if saved is not None:envelope["saved"]=saved
        state=model.advance(state,sample,market,at,**extra)
        saved=canonical(state).decode()
        vectors.append({"family":name,"envelope":envelope,
            "expected":{"stateJson":saved,"nextStateDigest":digest(state),"realOrders":False}})
print(json.dumps(vectors,separators=(",",":")))
`;
const generated=spawnSync('python',['-c',fixtureCode],{cwd:root,encoding:'utf8',maxBuffer:8*1024*1024});
if(generated.status!==0)throw Error(generated.stderr);
const vectors=JSON.parse(generated.stdout);
assert.equal(vectors.length,4);
function runtime(bound){
  return new Miniflare({modules,compatibilityDate:'2026-07-01',
    compatibilityFlags:['python_workers','disable_python_external_sdk'],
    ...(bound?{durableObjects:{SHADOW_COMPUTE:{className:'ShadowModelCompute',useSQLite:true}}}:{}),
    bindings:{CF_VERSION_METADATA:{id:version}},outboundService:()=>{throw Error('Unexpected network');}});
}
const call=(mf,envelope,expected=version)=>mf.dispatchFetch('https://model.internal/transition',{
  method:'POST',headers:expected?{'X-Bob-Model-Version':expected}:{},body:JSON.stringify(envelope)});
let mf=runtime(false);
try{assert.equal((await call(mf,vectors[0].envelope)).status,503);}
finally{await mf.dispose();}
mf=runtime(true);
try {
  assert.equal((await call(mf,{},'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee')).status,409);
  assert.equal((await call(mf,{})).status,400);
  for(const v of vectors){
    const response=await call(mf,v.envelope);
    assert.equal(response.status,200,v.family);
    assert.equal(response.headers.get('X-Bob-Model-Version'),version);
    assert.equal(response.headers.get('X-Bob-Shadow-Compute'),'sqlite-do-v1');
    assert.deepEqual(await response.json(),v.expected,v.family);
  }
  // Preserve the existing legacy unpinned comparison semantics; still DO-only.
  const legacy=await call(mf,vectors[0].envelope,null);
  assert.equal(legacy.status,200);
  assert.equal(legacy.headers.get('X-Bob-Model-Version'),null);
  assert.deepEqual(await legacy.json(),vectors[0].expected);
  assert.equal((await call(mf,{...vectors[0].envelope,saved:vectors[1].expected.stateJson})).status,422);
  console.log('Local Python shadow Workerd/SQLite DO: both original study families, four exact transitions, saved predecessor and version/compute/legacy gates passed.');
}finally{await mf.dispose();}
