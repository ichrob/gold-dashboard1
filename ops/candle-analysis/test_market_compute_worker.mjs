// CI-only actual local workerd and D1, static original evaluator. No remote
// credentials, D1, spot request, accounts or provider deployment.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {createHash} from 'node:crypto';
import {proofDigest} from './paper-input.mjs';

const dependency=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=dependency('miniflare');
const now=Date.parse('2026-12-09T09:34:50Z'),at=new Date(now-1000).toISOString();
const version='33333333-3333-4333-8333-333333333333';
const iso=new Date(now-1000).toISOString();
const sha=s=>createHash('sha256').update(s).digest('hex');
const policy=JSON.stringify({kind:'classic-verified-collection-v1',cohort:'synthetic-only',snapshotAt:now-5000,
  state:{phase:'collection',active:'baseline',selectionEnds:now,validationEnds:now+42*86400000}});
const files=await Promise.all(['worker.mjs','paper-market-compute.mjs','paper-input.mjs'].map(async path=>{
  let contents=await readFile(new URL(path,import.meta.url),'utf8');
  if(path==='worker.mjs')contents='Date.now=()=>'+now+';\n'+contents;
  if(path==='paper-market-compute.mjs'){
    // CI-only diagnostics: surface the local synthetic fixture exception; this
    // modified module is never deployed and contains no provider/account data.
    contents=contents.replace("console.warn('BOB_PAPER_MARKET_COMPUTE',{code:codes.has(error?.message)?error.message:'input-unavailable'});",
      "console.warn('BOB_PAPER_MARKET_COMPUTE_TEST',{name:error?.name,message:error?.message,stack:error?.stack});");
  }
  if(path==='paper-market-compute.mjs'){
    // Only synthetic fixture data enters this isolated test, never live data.
    // Capture the true caught error here; production logs stay redacted.
    const marker='  } catch(error) {';
    assert.equal(contents.split(marker).length,2);
    contents=contents.replace(marker,marker+"\n    console.error('LOCAL_SYNTHETIC_MARKET_ERROR',error.name,error.message,error.stack);");
  }
  if(path==='paper-input.mjs'){
    // A single test-only replacement for the owner's inaccessible private
    // policy proof; no original provider times/IDs, no bypass in deployable code.
    assert.equal(contents.split(proofDigest).length,2);
    contents=contents.replace(proofDigest,sha(policy));
  }
  return {type:'ESModule',path,contents};
}));
files.push({type:'ESModule',path:'evaluator.mjs',contents:await readFile(process.argv[2],'utf8')});
const versionHeaders={'X-Bob-Classic-Input-Version':version};
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
// Exact engine.trade shape persisted by paper_simulation; no case-only fields.
const trades=Object.fromEntries(profiles.map((p,i)=>[p,{tradeId:String(i),active:true,dir:'LONG',
  entry:3999-i,stop:3980-i,target:4030+i,initialRisk:19,instrument:'XAU/USD',product:null}]));
let spotCalls=0;
function setup(bound){
  return new Miniflare({modules:files,compatibilityDate:'2026-07-01',
    ...(bound?{durableObjects:{PAPER_MARKET_COMPUTE:{className:'PaperMarketCompute',useSQLite:true}}}:{}),
    d1Databases:{DB:'bob-private-local-paper-market'},
    bindings:{CF_VERSION_METADATA:{id:version}},
    outboundService:request=>{
      assert.equal(new URL(request.url).hostname,'xaus.com');
      spotCalls++;
      return Response.json({xau:{price:4000,unit:'oz',currency:'USD'},spot_usd_oz:4000,
        data_state:{source:'upstream',status:'fresh',as_of:at},updated_at:iso});
    }});
}
async function classic(mf,headers=versionHeaders,body=JSON.stringify(trades)){
  return mf.dispatchFetch('https://analysis.internal/classic-input',{method:'POST',headers,body});
}
let runtime=setup(false);
try{
  assert.equal((await classic(runtime)).status,503);
  assert.equal(spotCalls,0);
}finally{await runtime.dispose();}
runtime=setup(true);
try{
  const db=await runtime.getD1Database('DB');
  await db.batch([
    db.prepare('CREATE TABLE bob_candle_d1_head_v1(source_key TEXT PRIMARY KEY,digest TEXT,revision INTEGER)'),
    db.prepare('CREATE TABLE bob_candle_window_memo_v1(source_key TEXT,revision INTEGER,payload TEXT)'),
    db.prepare('CREATE TABLE bob_classic_policy_input_v1(id INTEGER PRIMARY KEY,payload TEXT)')
  ]);
  await db.prepare('INSERT INTO bob_classic_policy_input_v1 VALUES(1,?)').bind(policy).run();
  for(const [tf,n] of Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240})){
    const step=n*60000,end=Math.floor(now/step)*step;
    const rows=Array.from({length:240},(_,i)=>JSON.stringify({openTime:end-(240-i)*step,
      open:4000,high:4001,low:3999,close:4000,source:'biquote · XAU/USD Broker/MT5',
      instrument:'XAU/USD',isOpen:false,providerIsOpen:false,estimated:false}));
    await db.batch([
      db.prepare('INSERT INTO bob_candle_d1_head_v1 VALUES(?,?,1)').bind('biquote/'+tf,sha('['+rows.join(',')+']')),
      db.prepare('INSERT INTO bob_candle_window_memo_v1 VALUES(?,1,?)').bind('biquote/'+tf,JSON.stringify(rows))
    ]);
  }
  assert.equal((await classic(runtime,{})).status,409);
  assert.equal((await classic(runtime,{'X-Bob-Classic-Input-Version':'44444444-4444-4444-8444-444444444444'})).status,409);
  assert.equal((await classic(runtime,versionHeaders,'[]')).status,400);
  assert.equal(spotCalls,0);
  const response=await classic(runtime);
  assert.equal(response.status,200,'synthetic compute response; spotCalls='+spotCalls);
  assert.equal(response.headers.get('X-Bob-Classic-Input-Version'),version);
  assert.equal(response.headers.get('X-Bob-Classic-Market-Compute'),'sqlite-do-v1');
  const sample=await response.json();
  assert.equal(sample.classicInputStatus,'policy-confirmed');
  assert.equal(sample.classicMarket.priceFresh,true);
  assert.equal(sample.classicMarket.dataAt,now-1000);
  assert.deepEqual(Object.keys(sample.monitoring),profiles);
  for(const [p,market] of Object.entries(sample.monitoring)){
    assert.equal(market.plan.kind,'active-monitor');
    assert.equal(market.plan.stop,trades[p].stop);
    assert.equal(market.dataAt,sample.classicMarket.dataAt);
  }
  assert.equal(spotCalls,1);
  for(const rows of Object.values(sample.barRows))assert.equal(rows.length,240);
  // Corrupt original D1 digest fails before fetching another live observation.
  await db.prepare('UPDATE bob_candle_d1_head_v1 SET digest=? WHERE source_key=?')
    .bind('0'.repeat(64),'biquote/1m').run();
  assert.equal((await classic(runtime)).status,503);assert.equal(spotCalls,1);
  console.log('Local workerd private market compute: original evaluator, six D1 fixture windows, eight active monitors, one spot, version/digest/disabled gates passed.');
}finally{await runtime.dispose();}
