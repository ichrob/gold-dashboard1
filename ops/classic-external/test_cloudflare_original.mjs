import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const requireDep=createRequire(process.env.BOB_CF_TEST_MODULES?resolve(process.env.BOB_CF_TEST_MODULES,'package.json'):import.meta.url);
const {Miniflare}=requireDep('miniflare');
const directory=await mkdtemp(join(tmpdir(),'classic-original-'));
const fixture=fileURLToPath(new URL('model_fixture.py',import.meta.url));
const source=await readFile(new URL('cloudflare-ledger.mjs',import.meta.url),'utf8');
const startAt=Date.parse('2026-12-07T08:59:00Z');
const script="import {DurableObject} from 'cloudflare:workers';\n"+source+`
export class Ledger extends DurableObject {
  async fetch(req) {
    const r=await req.json(),storage=this.ctx.storage,sql=storage.sql;
    try {
      if(r.op==='open') return Response.json(openClassicCampaign(storage,classicCampaign,${startAt},
        Object.fromEntries(classicProfiles.map(p=>[p,${startAt}+86460000]))));
      if(r.op==='capture')return Response.json(await captureClassicModelState(storage,r.previous,r.packet.sample,r.packet.selections,r.packet.quotes));
      if(r.op==='commit')return Response.json(commitClassicModelPlan(storage,r.captured,r.plan,()=>r.clock));
      if(r.op!=='read')throw Error('test action');
      const all={};
      for(const p of classicProfiles){
        const base='bob_paper_'+p;
        all[p]={control:JSON.parse(sql.exec('SELECT payload FROM '+base+'_control').one().payload),
          cases:sql.exec('SELECT id,day,started_at,closed_at,payload FROM '+base+'_cases ORDER BY id').toArray()
            .map(x=>[x.id,x.day,x.started_at,x.closed_at,JSON.parse(x.payload)]),
          days:sql.exec('SELECT day,payload FROM '+base+'_days ORDER BY day').toArray().map(x=>[x.day,JSON.parse(x.payload)])};
      }
      return Response.json(all);
    }catch(e){return Response.json({error:e.message},{status:409});}
  }
}
export default {fetch(req,env){return env.LEDGER.get(env.LEDGER.idFromName('offline')).fetch(req)}};`;
const start=()=>new Miniflare({modules:true,script,compatibilityDate:'2026-07-01',durableObjects:{LEDGER:{className:'Ledger',useSQLite:true}},
  durableObjectsPersist:directory,outboundService:()=>{throw Error('external request')}});
let runtime=start();
const send=async body=>(await runtime.dispatchFetch('https://unit.test/',{method:'POST',body:JSON.stringify(body)})).json();
function python(data) {
  const r=spawnSync('python',[fixture],{input:JSON.stringify(data),encoding:'utf8',maxBuffer:16*1024*1024});
  if(r.status!==0) throw Error(r.stderr);
  return JSON.parse(r.stdout);
}
try{
  assert.equal((await send({op:'open'})).status,'opened');
  let previous=null,before=await send({op:'read'});
  for(const stage of [0,1,2,3]){
    const packet=python({action:'inputs',stage,before});
    const captured=await send({op:'capture',previous,packet});
    assert.ok(captured.snapshot,captured.error);
    const {snapshot,observationJson}=captured;
    const plan=python({action:'plan',snapshot,observationJson});
    assert.throws(()=>python({action:'plan',snapshot,observationJson:observationJson+' '}),/digest mismatch/);
    const timestamp=packet.sample.now;
    const apply=(x,clock=timestamp)=>send({op:'commit',captured,plan:x,clock});
    assert.match((await apply(plan,captured.expiresAt)).error,/expired/);
    assert.match((await apply({...plan,inputSha:'0'.repeat(64)})).error,/wrong model plan/);
    const invented=structuredClone(plan);
    Object.assign(invented.accounts.early5m1000nov.control,{equity:null,valuationKnown:false,quoteStatus:'missing-or-stale',
      openUnits:1,quoteMissingChecks:1,dayProfit:null,totalProfit:null});
    assert.match((await apply(invented)).error,/invalid model control/);
    const corrupt=structuredClone(plan);corrupt.accounts.early5m1000nov.days['2000-01-01']={};
    assert.match((await apply(corrupt)).error,/unexpected model day/);
    assert.deepEqual(await send({op:'read'}),before);
    assert.equal((await apply(plan)).status,'booked');
    assert.equal((await apply(plan)).status,'duplicate');
    const expected=python({action:'reference',before,packet});
    const after=await send({op:'read'});
    assert.deepEqual(after,expected);
    const accounts=Object.values(after);
    if(stage===0)assert.equal(accounts.filter(a=>a.control.activeCase).length,6);
    if(stage===1){
      assert.equal(accounts.filter(a=>a.control.equity===null && a.control.valuationKnown===false && a.control.openUnits>0).length,6);
      for(const [p,x] of Object.entries(after))assert.equal(x.control.cash,before[p].control.cash);
      await runtime.dispose();runtime=start();
      assert.deepEqual(await send({op:'read'}),after);
    }
    if(stage===2){
      assert.equal(accounts.filter(a=>a.cases.length && a.cases[0][3]===null && a.cases[0][4].pendingUnits>0 &&
        a.control.equity===null && a.control.activeCase).length,6);
      for(const [p,x] of Object.entries(after))assert.equal(x.control.cash,before[p].control.cash);
    }
    if(stage===3){
      assert.equal(accounts.filter(a=>a.cases.length===1 && a.cases[0][3]!==null && a.control.equity===a.control.cash).length,6);
      assert.ok(accounts.every(a=>a.control.activeCase===null));
    }
    before=after; previous=snapshot.slot;
  }
  console.log('Original run_once: all eight ledgers match SQLite through entry, missing bid, restart and exit. No provider network.');
} finally {await runtime.dispose();await rm(directory,{recursive:true,force:true});}
