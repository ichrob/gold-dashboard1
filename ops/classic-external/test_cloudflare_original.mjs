import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const requireDep=createRequire(process.env.BOB_CF_TEST_MODULES?resolve(process.env.BOB_CF_TEST_MODULES,'package.json'):import.meta.url);
const {Miniflare}=requireDep('miniflare');
const directory=await mkdtemp(join(tmpdir(),'classic-original-'));
const fixture=fileURLToPath(new URL('model_fixture.py',import.meta.url));
const source=await readFile(new URL('cloudflare-ledger.mjs',import.meta.url),'utf8');
const warningSource=await readFile(new URL('cloudflare-warning-review.mjs',import.meta.url),'utf8');
const startAt=Date.parse('2026-12-07T08:59:00Z');
const script="import {DurableObject} from 'cloudflare:workers';\n"+source+`
export class Ledger extends DurableObject {
  async fetch(req) {
    const r=await req.json(),storage=this.ctx.storage,sql=storage.sql;
    try {
      if(r.op==='open') return Response.json(openClassicCampaign(storage,classicCampaign,${startAt},
        Object.fromEntries(classicProfiles.map(p=>[p,${startAt}+86460000]))));
      if(r.op==='capture')return Response.json(await captureClassicModelState(storage,r.previous,r.packet.sample,r.packet.selections,r.packet.quotes));
      if(r.op==='book'){
        const supplied=[...r.plans];let calls=0;
        const result=await bookClassicObservation(storage,r.previous,r.packet.sample,r.packet.selections,r.packet.quotes,
          async snapshot=>{calls++;const plan=supplied.shift();if(!plan || plan.inputSha!==snapshot.inputSha)throw Error('unexpected model call');return plan;},
          ()=>r.packet.sample.now);
        return Response.json({status:result.status,calls});
      }
      if(r.op==='occupied')return Response.json(resolveArchivedClassicIds(storage,r.captured,r.plan));
      if(r.op==='seed-collision'){
        const p='trend800nov',row=r.row;
        sql.exec('INSERT INTO bob_paper_'+p+'_cases(id,day,started_at,closed_at,payload) VALUES(?,?,?,?,?)',
          row.id,'2026-12-04',1,2,JSON.stringify({archiveOnly:true}));
        return Response.json(true);
      }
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
const start=()=>new Miniflare({modules:[{type:'ESModule',path:'worker.mjs',contents:script},
  {type:'ESModule',path:'cloudflare-warning-review.mjs',contents:warningSource}],compatibilityDate:'2026-07-01',durableObjects:{LEDGER:{className:'Ledger',useSQLite:true}},
  durableObjectsPersist:directory,outboundService:()=>{throw Error('external request')}});
let runtime=start();
const send=async body=>(await runtime.dispatchFetch('https://unit.test/',{method:'POST',body:JSON.stringify(body)})).json();
function python(data) {
  const isolated=process.env.BOB_TEST_CLASSIC_PACKAGE && data.action==='plan';
  const args=isolated?['-I',fileURLToPath(new URL('test_private_plan.py',import.meta.url)),process.env.BOB_TEST_CLASSIC_PACKAGE]:[fixture];
  const r=spawnSync('python',args,{input:JSON.stringify(data),encoding:'utf8',maxBuffer:16*1024*1024});
  if(r.status!==0) throw Error(r.stderr);
  return JSON.parse(r.stdout);
}
try{
  for(const quoteKind of ['issuer','backup','chf']){
  process.env.BOB_TEST_QUOTE_KIND=quoteKind;
  if(quoteKind!=='issuer'){
    await runtime.dispose();await rm(directory,{recursive:true,force:true});runtime=start();
  }
  assert.equal((await send({op:'open'})).status,'opened');
  let previous=null,before=await send({op:'read'});
  const eligible=process.env.BOB_TEST_ALL_SIGNALS==='1'?8:6;
  let entryCase;
  for(const stage of [0,1,2,3]){
    const packet=python({action:'inputs',stage,before});
    const captured=await send({op:'capture',previous,packet});
    assert.ok(captured.snapshot,captured.error);
    assert.ok(Buffer.byteLength(captured.observationJson)<Buffer.byteLength(JSON.stringify(packet))/5);
    const {snapshot,observationJson}=captured;
    const plan=python({action:'plan',snapshot,observationJson});
    if(process.env.BOB_TEST_VECTORS){
      await writeFile(join(process.env.BOB_TEST_VECTORS,quoteKind+'-'+stage+'.json'),JSON.stringify({snapshot,observationJson,expected:plan}),{flag:'wx'});
    }
    assert.equal(await send({op:'occupied',captured,plan}),null);
    if(!stage)entryCase=plan.accounts.trend800nov.case;
    assert.throws(()=>python({action:'plan',snapshot,observationJson:observationJson+' '}),/digest mismatch/);
    const timestamp=packet.sample.now;
    const apply=(x,clock=timestamp)=>send({op:'commit',captured,plan:x,clock});
    if(stage===0){
      // A pair may be fresh when planning starts but expire while Python runs.
      // A still-fresh spot must not let that stale product buy all eight accounts.
      const aging=structuredClone(packet);
      for(const quote of Object.values(aging.quotes)){
        for(const key of ['bidAt','askAt','quoteAt'])quote[key]=timestamp-89000;
        for(const pair of [quote.secondaryQuote,quote.thirdQuote]){
          if(pair)for(const key of ['bidAt','askAt','quoteAt'])pair[key]=new Date(timestamp-89000).toISOString();
        }
      }
      const nearExpiry=await send({op:'capture',previous,packet:aging});
      const agingPlan=python({action:'plan',snapshot:nearExpiry.snapshot,observationJson:nearExpiry.observationJson});
      assert.equal(agingPlan.quoteExpiresAt,timestamp+1001);
      assert.ok(agingPlan.quoteExpiresAt<nearExpiry.expiresAt);
      assert.match((await send({op:'commit',captured:nearExpiry,plan:agingPlan,clock:timestamp+1001})).error,/expired/);
      assert.deepEqual(await send({op:'read'}),before);
      if(quoteKind==='chf'){
        const agingFx=structuredClone(packet);
        agingFx.sample.issuerFx.effective_at.CHF=new Date(timestamp-89000).toISOString();
        const fxCapture=await send({op:'capture',previous,packet:agingFx});
        const fxPlan=python({action:'plan',snapshot:fxCapture.snapshot,observationJson:fxCapture.observationJson});
        assert.equal(fxPlan.quoteExpiresAt,timestamp+1001);
        assert.match((await send({op:'commit',captured:fxCapture,plan:fxPlan,clock:timestamp+1001})).error,/expired/);
        assert.deepEqual(await send({op:'read'}),before);
      }
      // The explicit deadline is mandatory across the private worker boundary.
      const noDeadline={...plan};delete noDeadline.quoteExpiresAt;
      assert.match((await apply(noDeadline)).error,/quote deadline/);
    }
    assert.equal(plan.quoteExpiresAt,stage===1||stage===2?null:timestamp+90001);
    assert.match((await apply(plan,captured.expiresAt)).error,/expired/);
    assert.match((await apply({...plan,inputSha:'0'.repeat(64)})).error,/wrong model plan/);
    const invented=structuredClone(plan);
    Object.assign(invented.accounts.early5m1000nov.control,{equity:null,valuationKnown:false,quoteStatus:'missing-or-stale',
      openUnits:eligible===6?1:1+(plan.accounts.early5m1000nov.control.openUnits||0),quoteMissingChecks:1,dayProfit:null,totalProfit:null});
    assert.match((await apply(invented)).error,/invalid model control/);
    const corrupt=structuredClone(plan);corrupt.accounts.early5m1000nov.days['2000-01-01']={};
    assert.match((await apply(corrupt)).error,/unexpected model day/);
    if(stage===3){
      // The original model may close only against its recorded settlement.
      for(const kind of ['wrong-clock','future-settlement','still-pending','missing-close']){
        const changed=structuredClone(plan);
        const account=Object.values(changed.accounts).findLast(a=>a.case?.closed_at!=null);
        assert.ok(account);
        const row=account.case;
        if(kind==='wrong-clock')row.closed_at-=0.001;
        if(kind==='future-settlement'){row.payload.settledAt=timestamp+1000;row.closed_at=row.payload.settledAt/1000;}
        if(kind==='still-pending')row.payload.pendingUnits=1;
        if(kind==='missing-close'){row.closed_at=null;account.control.activeCase=row.id;}
        assert.match((await apply(changed)).error ?? '',/case settlement/);
        assert.deepEqual(await send({op:'read'}),before);
      }
    }
    assert.deepEqual(await send({op:'read'}),before);
    assert.equal((await apply(plan)).status,'booked');
    assert.equal((await apply(plan)).status,'duplicate');
    const expected=python({action:'reference',before,packet});
    const after=await send({op:'read'});
    assert.deepEqual(after,expected);
    const accounts=Object.values(after);
    if(stage===0)assert.equal(accounts.filter(a=>a.control.activeCase).length,eligible);
    if(stage===1){
      assert.equal(accounts.filter(a=>a.control.equity===null && a.control.valuationKnown===false && a.control.openUnits>0).length,eligible);
      for(const [p,x] of Object.entries(after))assert.equal(x.control.cash,before[p].control.cash);
      await runtime.dispose();runtime=start();
      assert.deepEqual(await send({op:'read'}),after);
    }
    if(stage===2){
      assert.equal(accounts.filter(a=>a.cases.length && a.cases[0][3]===null && a.cases[0][4].pendingUnits>0 &&
        a.control.equity===null && a.control.activeCase).length,eligible);
      for(const [p,x] of Object.entries(after))assert.equal(x.control.cash,before[p].control.cash);
    }
    if(stage===3){
      assert.equal(accounts.filter(a=>a.cases.length===1 && a.cases[0][3]!==null && a.control.equity===a.control.cash).length,eligible);
      assert.ok(accounts.every(a=>a.control.activeCase===null));
    }
    before=after; previous=snapshot.slot;
  }
  // A previously archived signal key should suppress exactly one new entry.
  // Isolate a collision at the opening slot with the authentic proposed ID.
  await runtime.dispose();await rm(directory,{recursive:true,force:true});runtime=start();
  assert.equal((await send({op:'open'})).status,'opened');
  await send({op:'seed-collision',row:entryCase});
  const archived=await send({op:'read'});
  const originalPacket=python({action:'inputs',stage:0,before:archived});
  const initial=await send({op:'capture',previous:null,packet:originalPacket});
  const firstPlan=python({action:'plan',snapshot:initial.snapshot,observationJson:initial.observationJson});
  const fixed=await send({op:'occupied',captured:initial,plan:firstPlan});
  assert.equal(fixed.snapshot.accounts.trend800nov.occupied,entryCase.id);
  assert.ok(!JSON.stringify(fixed.snapshot).includes('archiveOnly'));
  const fixedPlan=python({action:'plan',snapshot:fixed.snapshot,observationJson:fixed.observationJson});
  assert.equal(fixedPlan.accounts.trend800nov.case,null);
  assert.deepEqual(await send({op:'book',previous:null,packet:originalPacket,plans:[firstPlan,fixedPlan]}),{status:'booked',calls:2});
  assert.deepEqual(await send({op:'book',previous:null,packet:originalPacket,plans:[]}),{status:'duplicate',calls:0});
  assert.deepEqual(await send({op:'read'}),python({action:'reference',before:archived,packet:originalPacket}));
  console.log('Original run_once ('+quoteKind+'): all eight ledgers match SQLite through entry, missing bid, restart and exit. No provider network.');
  }
} finally {await runtime.dispose();await rm(directory,{recursive:true,force:true});}
