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
const directory = await mkdtemp(join(tmpdir(),'bob-classic-local-do-'));
const script = `
import {DurableObject} from 'cloudflare:workers';
` + source + `
export class Ledger extends DurableObject {
  async fetch(req) {
    const {kind,event,raise,expire} = await req.json();
    const storage = this.ctx.storage, sql = storage.sql;
    if (kind==='seed') {
      storage.transactionSync(()=>{
        sql.exec('CREATE TABLE receipts(slot INTEGER PRIMARY KEY,input_sha TEXT NOT NULL,result TEXT NOT NULL)');
        for(const p of classicProfiles){
          sql.exec('CREATE TABLE bob_paper_'+p+'_control(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)');
          sql.exec('INSERT INTO bob_paper_'+p+'_control VALUES(1,?)',JSON.stringify({portfolio:p,cash:11,equity:11}));
        }
      });
      return Response.json(true);
    }
    if(kind==='read') return Response.json({cash:classicProfiles.map(p=>
      JSON.parse(sql.exec('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').one().payload).cash),
      receipts:sql.exec('SELECT count(*) AS n FROM receipts').one().n});
    try {
      const result=commitClassicSlot(storage,event,(exec,p,ctl)=>{
        exec('UPDATE bob_paper_'+p+'_control SET payload=? WHERE id=1',
          JSON.stringify({...ctl,cash:ctl.cash-1}));
        if(raise===p) throw Error('synthetic failure');
      },()=>!expire);
      return Response.json(result);
    } catch(e){return Response.json({error:e.message},{status:409});}
  }
}
export default {fetch(req,env){return env.LEDGER.get(env.LEDGER.idFromName('fixture')).fetch(req);}};
`;
function start(){
  return new Miniflare({modules:true,script,compatibilityDate:'2026-07-01',
    durableObjects:{LEDGER:{className:'Ledger',useSQLite:true}},durableObjectsPersist:directory,
    outboundService:()=>{throw Error('Unexpected network request');}});
}
let runtime=start();
const call=async packet=>(await runtime.dispatchFetch('https://unit.test',{
  method:'POST',body:JSON.stringify(packet)})).json();
const one={slot:100,previousSlot:null,inputSha:'a'.repeat(64)};
const two={slot:101,previousSlot:100,inputSha:'b'.repeat(64)};
try {
  assert.ok((await call({event:one})).error);
  await call({kind:'seed'});
  const first=await Promise.all([call({event:one}),call({event:one})]);
  assert.deepEqual(first.map(x=>x.status).sort(),['booked','duplicate']);
  assert.deepEqual(first[0].accounts,first[1].accounts);
  for(const p of [{event:{...one,inputSha:'c'.repeat(64)}},{event:{...two,previousSlot:null}},
    {event:two,raise:'early5m1000nov'},{event:two,expire:true},{event:{...two,slot:99}}]){
    assert.ok((await call(p)).error);
    assert.deepEqual(await call({kind:'read'}),{cash:Array(8).fill(10),receipts:1});
  }
  await runtime.dispose();
  runtime=start();
  assert.equal((await call({event:one})).status,'duplicate');
  assert.equal((await call({event:two})).status,'booked');
  assert.deepEqual(await call({kind:'read'}),{cash:Array(8).fill(9),receipts:2});
  console.log('Local durable SQLite: eight accounts, atomic rollback, concurrent retry, conflict, stale input, restart and continuation passed');
} finally {
  await runtime.dispose();
  await rm(directory,{recursive:true,force:true});
}
