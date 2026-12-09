import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const dependency=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=dependency('miniflare');
const source=await readFile(new URL('cloudflare-ledger.mjs',import.meta.url),'utf8');
const warningSource=await readFile(new URL('cloudflare-warning-review.mjs',import.meta.url),'utf8');
const directory=await mkdtemp(join(tmpdir(),'classic-warning-'));
const t=Date.parse('2026-12-09T09:00:00Z');
const script="import {DurableObject} from 'cloudflare:workers';\n"+source+`
export class Ledger extends DurableObject {
  async fetch(req) {
    const r=await req.json(),storage=this.ctx.storage,sql=storage.sql;
    try {
      if(r.op==='open'){
        const out=openClassicCampaign(storage,classicCampaign,${t}-60000,Object.fromEntries(classicProfiles.map(p=>[p,${t}+86400000])));
        // Synthetic inactive financial accounts isolate the optional research.
        // The original financial model must still commit its ordinary checks.
        for(const p of classicProfiles){const table='bob_paper_'+p+'_control';
          const ctl=JSON.parse(sql.exec('SELECT payload FROM '+table).one().payload);
          sql.exec('UPDATE '+table+' SET payload=?',JSON.stringify({...ctl,enabled:false}));}
        return Response.json(out);
      }
      if(r.op==='capture')return Response.json(await captureClassicModelState(storage,r.previous,r.packet.sample,r.packet.selections,r.packet.quotes,r.enabled??true));
      if(r.op==='book'){
        let calls=0;
        const out=await bookClassicObservation(storage,r.previous,r.packet.sample,r.packet.selections,r.packet.quotes,
          async()=>{calls++;if(!r.plan)throw Error('unexpected model call');return r.plan;},()=>r.clock??r.packet.sample.now,r.enabled??true);
        return Response.json({...out,calls});
      }
      if(r.op==='interrupt'){
        sql.exec("CREATE TRIGGER interrupted_review BEFORE INSERT ON classic_warning_receipts WHEN NEW.state='committed' BEGIN SELECT RAISE(ABORT,'simulated interruption'); END");
        return Response.json(true);
      }
      if(r.op==='archive'){
        sql.exec('INSERT INTO classic_warning_cases VALUES(?,0,?)',r.case.id,JSON.stringify({...r.case,archiveOnly:'never exported'}));
        return Response.json(true);
      }
      if(r.op!=='read')throw Error('test action');
      return Response.json({cases:sql.exec('SELECT payload FROM classic_warning_cases ORDER BY id').toArray().map(x=>JSON.parse(x.payload)),
        receipts:sql.exec('SELECT slot,state,outcome,observed_at FROM classic_warning_receipts ORDER BY slot').toArray(),
        financial:sql.exec('SELECT count(*) AS n FROM receipts').one().n,
        controls:classicProfiles.map(p=>JSON.parse(sql.exec('SELECT payload FROM bob_paper_'+p+'_control').one().payload))});
    }catch(e){return Response.json({error:e.message},{status:409});}
  }
}
export default {fetch(req,env){return env.LEDGER.get(env.LEDGER.idFromName(new URL(req.url).pathname)).fetch(req)}};`;
const start=()=>new Miniflare({modules:[{type:'ESModule',path:'worker.mjs',contents:script},
  {type:'ESModule',path:'cloudflare-warning-review.mjs',contents:warningSource}],compatibilityDate:'2026-07-01',
  durableObjects:{LEDGER:{className:'Ledger',useSQLite:true}},durableObjectsPersist:directory,
  outboundService:()=>{throw Error('unexpected provider I/O')}});
let runtime=start();
const send=async(body,name='main')=>(await runtime.dispatchFetch('https://local.test/'+name,{method:'POST',body:JSON.stringify(body)})).json();
function python(data) {
  const isolated=process.env.BOB_TEST_CLASSIC_PACKAGE && data.action==='plan';
  const args=isolated?['-I',fileURLToPath(new URL('test_private_plan.py',import.meta.url)),process.env.BOB_TEST_CLASSIC_PACKAGE]
    :[fileURLToPath(new URL('warning_fixture.py',import.meta.url))];
  const r=spawnSync('python',args,{input:JSON.stringify(data),encoding:'utf8',maxBuffer:2*1024*1024});
  assert.equal(r.status,0,r.stderr);return JSON.parse(r.stdout);
}
const packet=offset=>python({action:'inputs',offset});
async function planned(name,offset,previous=null,enabled=true,alter=null) {
  const input=packet(offset);if(alter)alter(input);
  const captured=await send({op:'capture',packet:input,previous,enabled},name);
  assert.ok(captured.snapshot,captured.error);
  const plan=python({action:'plan',snapshot:captured.snapshot,observationJson:captured.observationJson});
  return {packet:input,previous,plan,captured,enabled};
}
try {
  await send({op:'open'});
  let before=[],previous=null,firstCase;
  const offsets=[0,30000,60000,120000,180000,240000,300000,360000];
  for(const [index,offset] of offsets.entries()) {
    const p=await planned('main',offset,previous);
    assert.equal(p.plan.earlyWarningReview.state,'committed');
    if(process.env.BOB_TEST_VECTORS)await writeFile(join(process.env.BOB_TEST_VECTORS,'warning-'+index+'.json'),
      JSON.stringify({snapshot:p.captured.snapshot,observationJson:p.captured.observationJson,expected:p.plan}),{flag:'wx'});
    const out=await send({op:'book',...p});
    assert.equal(out.status,'booked',out.error);
    assert.equal(out.earlyWarningReview.state,'committed');
    const after=await send({op:'read'});
    const expected=python({action:'reference',before,packet:p.packet});
    assert.deepEqual(after.cases,expected);
    assert.equal(after.financial,index+1);
    assert.equal(after.receipts.length,index+1);
    assert.ok(after.controls.every(c=>c.cash===c.initialCapital && c.activeCase===null));
    if(index===0)firstCase=after.cases[0];
    before=after.cases;previous=p.captured.snapshot.slot;
    if(index===2){await runtime.dispose();runtime=start();assert.deepEqual(await send({op:'read'}),after);}
    const duplicate=await send({op:'book',packet:p.packet,previous:p.previous});
    assert.equal(duplicate.status,'duplicate');assert.equal(duplicate.calls,0);
    assert.deepEqual(await send({op:'read'}),after);
  }
  assert.equal(before[0].arms.confirmed.confirmationAt,t+300000);
  assert.equal(before[0].arms.early0.horizons['1'].product.actualNetVerified,false);

  // Default-off does not compute or write research, despite a real test warning.
  await send({op:'open'},'disabled');
  const off=await planned('disabled',0,null,false);
  assert.ok(!Object.hasOwn(off.captured.snapshot,'earlyWarningReview'));
  assert.ok(!Object.hasOwn(off.plan,'earlyWarningReview'));
  assert.equal((await send({op:'book',...off},'disabled')).status,'booked');
  const offState=await send({op:'read'},'disabled');
  assert.equal(offState.receipts.length,0);assert.equal(offState.cases.length,0);

  // An aging product used only by research must not roll back the accounts.
  await send({op:'open'},'expiry');
  const exp=await planned('expiry',0,null,true,p=>{for(const q of Object.values(p.quotes))q.bidAt=t-89000;});
  assert.equal(exp.plan.quoteExpiresAt,null);
  assert.equal(exp.plan.earlyWarningReview.quoteExpiresAt,t+1001);
  const expired=await send({op:'book',...exp,clock:t+1001},'expiry');
  assert.equal(expired.status,'booked');assert.equal(expired.earlyWarningReview.state,'failed');
  const failed=await send({op:'read'},'expiry');
  assert.equal(failed.financial,1);assert.equal(failed.cases.length,0);
  assert.deepEqual(failed.receipts.map(r=>r.state),['failed']);
  assert.equal((await send({op:'book',packet:exp.packet,previous:null},'expiry')).calls,0);
  assert.deepEqual(await send({op:'read'},'expiry'),failed);

  // A SQLite failure after state updates rolls back only research, then records failure.
  await send({op:'open'},'rollback');
  const a=await planned('rollback',0);await send({op:'book',...a},'rollback');
  const original=await send({op:'read'},'rollback');
  await send({op:'interrupt'},'rollback');
  const b=await planned('rollback',30000,a.captured.snapshot.slot);
  const interrupted=await send({op:'book',...b},'rollback');
  assert.equal(interrupted.status,'booked');assert.equal(interrupted.earlyWarningReview.state,'failed');
  const rolled=await send({op:'read'},'rollback');
  assert.deepEqual(rolled.cases,original.cases);assert.equal(rolled.financial,2);
  assert.deepEqual(rolled.receipts.map(r=>r.state),['committed','failed']);

  // Preserve source clocks even if an internal model response is corrupted.
  await send({op:'open'},'forged');
  const f=await planned('forged',0);await send({op:'book',...f},'forged');
  const bad=await planned('forged',60000,f.captured.snapshot.slot);
  bad.plan.earlyWarningReview.cases[0].arms.early0.horizons['1'].dueAt--;
  const rejected=await send({op:'book',...bad},'forged');
  assert.equal(rejected.status,'booked');assert.equal(rejected.earlyWarningReview.state,'failed');
  assert.deepEqual((await send({op:'read'},'forged')).cases,[firstCase]);

  // Archived warning identity is checked without loading its historical payload.
  await send({op:'open'},'archived');
  const archived=structuredClone(firstCase);archived.status='complete';
  for(const arm of Object.values(archived.arms))arm.status='inconclusive';
  await send({op:'archive',case:archived},'archived');
  const collision=await planned('archived',0);
  assert.equal(collision.captured.snapshot.earlyWarningReview.occupied,archived.id);
  assert.ok(!JSON.stringify(collision.captured.snapshot).includes('never exported'));
  assert.equal(collision.plan.earlyWarningReview.outcome,'duplicate-warning');
  assert.equal((await send({op:'book',...collision},'archived')).earlyWarningReview.state,'committed');
  assert.equal((await send({op:'read'},'archived')).cases.length,1);
  console.log('Cloudflare warning review: original SQLite parity, separate atomic receipts, clocks, restart and default-off passed.');
} finally {await runtime.dispose();await rm(directory,{recursive:true,force:true});}
