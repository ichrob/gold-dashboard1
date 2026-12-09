import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';

const dependency = process.env.BOB_CF_TEST_MODULES
  ? createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'))
  : createRequire(import.meta.url);
const {Miniflare} = dependency('miniflare');
const source = await readFile(new URL('cloudflare-ledger.mjs',import.meta.url),'utf8');
const warningSource = await readFile(new URL('cloudflare-warning-review.mjs',import.meta.url),'utf8');
const directory = await mkdtemp(join(tmpdir(),'bob-classic-local-do-'));
const script = `
import {DurableObject} from 'cloudflare:workers';
` + source + `
export class Ledger extends DurableObject {
  async fetch(req) {
    const {kind,event,raise,expire,legacy,badDeadline,identityChange,caseChange,controlChange} = await req.json();
    const storage = this.ctx.storage, sql = storage.sql;
    if (kind==='open') {
      const deadlines=Object.fromEntries(classicProfiles.map(p=>[p,6000000]));
      if (badDeadline) deadlines.early5m1000nov=1;
      try { return Response.json(openClassicCampaign(storage,classicCampaign,3000000,deadlines)); }
      catch(e) { return Response.json({error:e.message}); }
    }
    if (kind==='legacy') {
      sql.exec('CREATE TABLE old_history(id INTEGER PRIMARY KEY)');
      sql.exec('INSERT INTO old_history VALUES(7)');
      return Response.json(true);
    }
    if (kind==='legacyRead') return Response.json(sql.exec('SELECT id FROM old_history').one().id);
    if (kind==='inventory') return Response.json(sql.exec("SELECT count(*) AS n FROM sqlite_schema WHERE name LIKE 'bob_paper_%'").one().n);
    if(kind==='prepare') {
      const requests=[];
      try {
        const out=await prepareClassicInput(storage,classicCampaign,{fetch:async(url,options)=>{
          if(options.headers['X-Bob-Classic-Input-Version']!=='33333333-3333-4333-8333-333333333333')
            throw Error('wrong fixture input version');
          requests.push({url,trades:JSON.parse(options.body)});
          const monitoring=Object.fromEntries(Object.keys(requests[0].trades).map(p=>[p,{ready:true}]));
          return Response.json({scope:'external-paper-comparison-v1',classicMarket:{ready:true},
            classicInputStatus:'policy-confirmed',monitoring:raise?{}:monitoring},{headers:{
              'X-Bob-Classic-Input-Version':'33333333-3333-4333-8333-333333333333',
              'X-Bob-Classic-Market-Compute':'sqlite-do-v1'}});
        }},'33333333-3333-4333-8333-333333333333');
        return Response.json({previousSlot:out.previousSlot,requests});
      } catch(e){return Response.json({error:e.message,requests});}
    }
    if(kind==='position') {
      const p='trend800nov', base='bob_paper_'+p;
      const ctl=JSON.parse(sql.exec('SELECT payload FROM '+base+'_control WHERE id=1').one().payload);
      sql.exec('INSERT INTO '+base+'_cases(id,day,payload) VALUES(?,?,?)','case1','2026-12-07',
        JSON.stringify({id:'case1',day:'2026-12-07',profile:p,campaign:classicCampaign,
          engine:{trade:{direction:'LONG'}},privateUnrelated:'omitted',...caseChange}));
      if (!raise) sql.exec('UPDATE '+base+'_control SET payload=? WHERE id=1',
        JSON.stringify({...ctl,activeCase:'case1',...controlChange}));
      return Response.json(true);
    }
    if(kind==='read') return Response.json({cash:classicProfiles.map(p=>
      JSON.parse(sql.exec('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').one().payload).cash),
      receipts:sql.exec('SELECT count(*) AS n FROM receipts').one().n});
    try {
      const result=commitClassicSlot(storage,event,(exec,p,ctl)=>{
        exec('UPDATE bob_paper_'+p+'_control SET payload=? WHERE id=1',
          JSON.stringify({...ctl,cash:ctl.cash-1,...(p===classicProfiles.at(-1)?identityChange:{})}));
        if(raise===p) throw Error('synthetic failure');
      },()=>!expire);
      return Response.json(result);
    } catch(e){return Response.json({error:e.message},{status:409});}
  }
}
export default {fetch(req,env){return env.LEDGER.get(env.LEDGER.idFromName(new URL(req.url).pathname)).fetch(req);}};
`;
function start(){
  return new Miniflare({modules:[{type:'ESModule',path:'worker.mjs',contents:script},
    {type:'ESModule',path:'cloudflare-warning-review.mjs',contents:warningSource}],compatibilityDate:'2026-07-01',
    durableObjects:{LEDGER:{className:'Ledger',useSQLite:true}},durableObjectsPersist:directory,
    outboundService:()=>{throw Error('Unexpected network request');}});
}
let runtime=start();
const call=async (packet,name='fresh')=>(await runtime.dispatchFetch('https://unit.test/'+name,{
  method:'POST',body:JSON.stringify(packet)})).json();
const campaign="classic-cloudflare-20261209";
const capital=[800,1000,3000,5000,1000,1000,1000,1000];
const one={campaign,slot:100,previousSlot:null,inputSha:'a'.repeat(64)};
const two={campaign,slot:101,previousSlot:100,inputSha:'b'.repeat(64)};
try {
  assert.ok((await call({event:one})).error);
  await call({kind:'legacy'},'old');
  assert.match((await call({kind:'open'},'old')).error,/empty ledger/);
  assert.equal(await call({kind:'legacyRead'},'old'),7);
  assert.match((await call({kind:'open',badDeadline:true})).error,/deadline/);
  assert.equal(await call({kind:'inventory'}),0);
  assert.equal((await call({kind:'open'})).status,'opened');
  assert.equal(await call({kind:'inventory'}),24);
  assert.deepEqual(await call({kind:'read'}),{cash:capital,receipts:0});
  for(const event of [{...one,campaign:'old'},{...one,slot:99}]) assert.ok((await call({event})).error);
  const first=await Promise.all([call({event:one}),call({event:one})]);
  assert.deepEqual(first.map(x=>x.status).sort(),['booked','duplicate']);
  assert.deepEqual(first[0].accounts,first[1].accounts);
  for(const p of [{event:{...one,inputSha:'c'.repeat(64)}},{event:{...two,previousSlot:null}},
    {event:two,raise:'early5m1000nov'},{event:two,expire:true},{event:{...two,slot:99}}]){
    assert.ok((await call(p)).error);
    assert.deepEqual(await call({kind:'read'}),{cash:capital.map(v=>v-1),receipts:1});
  }
  // A model writing the last account must not be able to mix campaign records,
  // change the original capital, or change currency/start time for any receipt.
  for (const identityChange of [{campaign:'previous'}, {currency:'CHF'},
                                {initialCapital:9000}, {startAt:3000001}]) {
    assert.match((await call({event:two,identityChange})).error ?? '', /campaign identity/);
    assert.deepEqual(await call({kind:'read'}), {cash:capital.map(v=>v-1),receipts:1});
  }
  await runtime.dispose();
  runtime=start();
  assert.equal((await call({kind:'open'})).status,'already-open');
  assert.equal((await call({event:one})).status,'duplicate');
  assert.equal((await call({event:two})).status,'booked');
  assert.deepEqual(await call({kind:'read'}),{cash:capital.map(v=>v-2),receipts:2});
  const empty=await call({kind:'prepare'});
  assert.deepEqual(empty,{previousSlot:101,requests:[{url:'https://analysis.internal/classic-input',trades:{}}]});
  await call({kind:'open'},'inconsistent');
  await call({kind:'position',raise:true},'inconsistent');
  assert.deepEqual(await call({kind:'prepare'},'inconsistent'),{error:'open case mismatch',requests:[]});
  // Conflicting stored identity must never reach the private evaluator.
  for(const [i,caseChange] of [
    {id:'wrong-case'}, {profile:'normal1000nov'}, {campaign:'old-campaign'}, {day:'2026-12-08'}
  ].entries()){
    const name='wrong-case-'+i;
    await call({kind:'open'},name);
    await call({kind:'position',caseChange},name);
    assert.deepEqual(await call({kind:'prepare'},name),
      {error:'open case identity mismatch',requests:[]});
  }
  await call({kind:'open'},'wrong-control');
  await call({kind:'position',controlChange:{initialCapital:9000}},'wrong-control');
  assert.deepEqual(await call({kind:'prepare'},'wrong-control'),
    {error:'classic campaign identity mismatch',requests:[]});
  await call({kind:'position'});
  const open=await call({kind:'prepare'});
  assert.deepEqual(open.requests,[{url:'https://analysis.internal/classic-input',trades:{trend800nov:{direction:'LONG'}}}]);
  assert.equal(open.previousSlot,101);
  assert.match((await call({kind:'prepare',raise:true})).error,/input mismatch/);
  assert.equal((await call({kind:'read'})).receipts,2);
  console.log('Local durable SQLite: eight accounts, atomic rollback, concurrent retry, conflict, stale input, restart and continuation passed');
} finally {
  await runtime.dispose();
  await rm(directory,{recursive:true,force:true});
}
