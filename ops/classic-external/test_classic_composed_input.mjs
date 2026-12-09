// Offline integration: real isolated Python planner, original generated JS
// selector and transactional native SQLite. Provider observations are fixtures.
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {writeFileSync} from 'node:fs';
import {productFixture,listProduct} from './classic-product-fixture.mjs';
import {classicProfiles,openClassicCampaign,bookClassicObservation,readClassicScheduledReceipt} from './cloudflare-ledger.mjs';
import {composeClassicPacket,readClassicProductInput} from './classic-input-bridge.mjs';
const selector=await import(pathToFileURL(resolve(process.argv[2])).href);
const modulePath=resolve(process.env.BOB_TEST_CLASSIC_PACKAGE);
const sha=s=>createHash('sha256').update(s).digest('hex');
const scheduledTime=Date.parse('2026-12-09T10:00:00Z'),now=scheduledTime+20000;
const at=new Date(now-10000).toISOString(),isin='DE000TEST009';
const version='11111111-1111-4111-8111-111111111111';
const campaign='classic-cloudflare-20261209';
const other='DE000TEST017';
function sourceAt(clock,scheduled,kind){
  const when=new Date(clock-10000).toISOString();
  const products=kind==='mixed'?[listProduct(other),listProduct(isin)]:[listProduct(isin)];
  const listJson=JSON.stringify({listOrigin:'degiro-screenshot',
    listUploadedAt:new Date(scheduledTime-3600000).toISOString(),products});
  return {scope:'classic-original-product-source-v1',scheduledTime:scheduled,capturedAt:clock-5000,
    listJson,listSha256:sha(listJson),quotes:Object.fromEntries(products.map(p=>[p.isin,
      productFixture(p.isin,when,p.isin===isin&&kind!=='research')]))};
}
async function readSource(source,clock,held=[]){
  const env={CLASSIC_PRODUCTS_VERSION:version,CLASSIC_PRODUCTS_TOKEN:'p'.repeat(32),
    CLASSIC_PRODUCTS:{fetch:async()=>Response.json(source,{headers:{'X-Bob-Classic-Products-Version':version}})}};
  return readClassicProductInput(env,source.scheduledTime,held,()=>clock);
}
const source=sourceAt(now,scheduledTime,'mixed');
const productInput=await readSource(source,now);

const code=`
import sys,json
def offline(event,args):
    if event.startswith('socket.') or event in ('subprocess.Popen','os.system'):
        raise AssertionError('Unexpected external I/O')
sys.addaudithook(offline)
from classic_private_plan import plan, selection_inputs
req=json.load(sys.stdin)
out=selection_inputs(req['data']) if req['action']=='select' else plan(req['snapshot'],req['observationJson'])
print(json.dumps(out,allow_nan=False,separators=(',',':')))
`;
function model(data){
  const r=spawnSync('python',['-c',code],{input:JSON.stringify(data),encoding:'utf8',maxBuffer:8*1024*1024,
    env:{...process.env,PYTHONPATH:modulePath}});
  if(r.status!==0)throw Error(r.stderr);
  return JSON.parse(r.stdout);
}
const market={direction:'LONG',price:4000,priceFresh:true,ready:true,
  dataAt:now-10000,analysisBarAt:Math.floor(now/300000)*300000-300000,
  atr:5,score:82,ruleVersion:'intraday-trend-follow-v7',learningPolicy:'entry-filter-v2-guarded:baseline',
  session:{entryAllowed:true},trendContext:{available:true,intact:true,direction:'LONG'},
  plan:{kind:'candidate',direction:'LONG',entry:4000,stop:3980,target:4040,unit:'USD/oz'},
  context:{policy:'intraday-trend-follow-v7',signalScore:0,trend:'LONG',trend2:'NEUTRAL',mtf:'LONG',hist:1,
    momentum:1,rsi:60,atr:10}};
const barRows={},revisions={};
for(const [tf,n] of Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240})){
  const step=n*60000,end=Math.floor(now/step)*step;
  barRows[tf]=Array.from({length:200},(_,i)=>JSON.stringify({openTime:end-(200-i)*step,open:4000,
    high:4001,low:3999,close:4000,source:'biquote · XAU/USD Broker/MT5',instrument:'XAU/USD',
    isOpen:false,providerIsOpen:false,estimated:false}));
  revisions[tf]={revision:1,digest:sha('['+barRows[tf].join(',')+']')};
}
const marketPacket={scope:'external-paper-comparison-v1',now,classicMarket:market,monitoring:{},
  classicInputStatus:'policy-confirmed',
  classicPolicy:{version:'entry-filter-v2-guarded:baseline',
    sourceDigest:'2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b',
    issuedAt:now,expiresAt:now+120000},
  spots:{is_genuine_xauusd_spot:true,xaus_is_spot:true,xaus:4000,spot_price_as_of:at},
  barRows,revisions};
const project=data=>model({action:'select',data});
const projected=project({now,classicMarket:market,monitoring:{},quotes:source.quotes,issuerFx:null});
assert.deepEqual(projected.observedQuoteIsins,[other,isin]);
assert.deepEqual(projected.entryQuoteIsins,[isin]);
assert.equal(projected.quotes[other].paperQuoteAccepted,true);
assert.equal(source.quotes[other].paperQuoteAccepted,undefined);
assert.equal(projected.quotes[isin].isExecutableQuote,true);
assert.equal(projected.quotes[isin].degiroExecutable,false);
assert.equal(projected.quotes[isin].tradeApproved,false);

const researchSource=sourceAt(now,scheduledTime,'research');
const researchInput=await readSource(researchSource,now);
await assert.rejects(composeClassicPacket(marketPacket,researchInput,classicProfiles,
  project,selector.selectProfiles,selector.evaluate,true),/executable issuer venue quote unavailable/);
// Every one of these mutations is an independent missing/mismatched proof.
for(const mutate of [
  q=>delete q.issuerVenue,q=>delete q.venueAction,q=>q.venueAction='screenshot hochladen',
  q=>q.venueAction.askAt=new Date(now-20000).toISOString(),
  q=>q.venueAction.ko=2999,q=>q.venueAction.isin=other,q=>q.venueAction.originalSha256='unverified',
  q=>q.isExecutableQuote=false,q=>q.tradeApproved=true,q=>q.degiroExecutable=true,
  q=>q.priceKind='issuer-chart',q=>q.bidAt=new Date(now-90001).toISOString(),
  q=>q.sourceUrl='https://www.boerse-stuttgart.de.invalid/quote',q=>q.venue='XGAT',
  q=>q.conditions.ko.conditionVerified=false,q=>q.conditions.ko.dateText='08.12.2026',
  q=>q.conditions.ko.reviewedAt=new Date(now-8*3600000).toISOString(),
  q=>q.metadata.status=true,q=>q.venueAction.realOrders=true,
]){
  const q=structuredClone(source.quotes[isin]);mutate(q);
  const x=project({now,classicMarket:market,monitoring:{},quotes:{[isin]:q},issuerFx:null});
  assert.deepEqual(x.entryQuoteIsins,[]);
}
const packet=await composeClassicPacket(marketPacket,productInput,classicProfiles,
  project,input=>{
    assert.deepEqual(input.products.map(p=>p.isin),[isin]); // before all ranking
    return selector.selectProfiles(input);
  },selector.evaluate,true);
assert.deepEqual(Object.keys(packet.selections),classicProfiles);
assert.deepEqual(packet.productInputEvidence.entryQuoteIsins,[isin]);
assert.deepEqual(packet.productInputEvidence.listIsins,[other,isin]);
assert.ok(packet.selections.normal1000dec.choices.some(q=>q.isin===isin));
for(const s of Object.values(packet.selections))for(const c of [...s.choices,...(s.researchCandidates??[])])
  assert.equal(c.isin,isin);
assert.deepEqual(packet.quotes,source.quotes);
function recordVector(name,snapshot,observationJson,expected){
  if(process.env.BOB_TEST_VECTORS)writeFileSync(resolve(process.env.BOB_TEST_VECTORS,name+'.json'),
    JSON.stringify({snapshot,observationJson,expected}),{flag:'wx'});
}
function strictPlan(snapshot,observationJson){return model({action:'plan',snapshot,observationJson});}
function changedPlan(snapshot,observationJson,mutator){
  const obj=JSON.parse(observationJson);mutator(obj);
  const raw=JSON.stringify(obj);
  return strictPlan({...snapshot,inputSha:sha(raw)},raw);
}
const db=new DatabaseSync(':memory:');
db.exec('PRAGMA foreign_keys=ON');
const storage={sql:{exec(statement,...args){
  const rows=db.prepare(statement).all(...args);
  return {toArray:()=>rows,one:()=>{assert.equal(rows.length,1);return rows[0];}};
}},transactionSync(callback){
  db.exec('BEGIN IMMEDIATE');
  try{const result=callback();db.exec('COMMIT');return result;}
  catch(error){db.exec('ROLLBACK');throw error;}
}};
try{
  openClassicCampaign(storage,campaign,now,Object.fromEntries(classicProfiles.map(p=>[p,now+86400000])));
  let calls=0;
  const result=await bookClassicObservation(storage,null,packet,packet.selections,packet.quotes,(snapshot,observationJson)=>{
    calls++;
    assert.equal(JSON.parse(observationJson).sample.productInputEvidence.listSha256,source.listSha256);
    // Runtime must independently reject a forged choice/list/proof even if
    // the envelope's digest has been recomputed by an internal caller.
    assert.throws(()=>changedPlan(snapshot,observationJson,d=>delete d.sample.productInputEvidence),/original product evidence/);
    assert.throws(()=>changedPlan(snapshot,observationJson,d=>d.sample.productInputEvidence.entryQuoteIsins=[other]),/entry venue evidence mismatch/);
    assert.throws(()=>changedPlan(snapshot,observationJson,d=>{d.selections.normal1000dec.researchCandidates=[{isin:other}];}),/unadmitted entry choice/);
    assert.throws(()=>changedPlan(snapshot,observationJson,d=>{delete d.quotes[isin].venueAction;}),/entry venue evidence mismatch/);
    const plan=strictPlan(snapshot,observationJson);
    recordVector('guarded-opening',snapshot,observationJson,plan);
    return plan;
  },()=>now+1000,false,scheduledTime);
  assert.equal(result.status,'booked');
  assert.equal(Object.keys(result.accounts).length,8);
  assert.equal(calls,1);
  for(const p of classicProfiles){
    const control=JSON.parse(db.prepare('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').get().payload);
    assert.equal(control.checkedAt,now);
  }
  assert.deepEqual(readClassicScheduledReceipt(storage,scheduledTime),{...result,status:'duplicate'});
  assert.ok(result.accounts.normal1000dec.active);
  const active=Object.entries(result.accounts).filter(([,a])=>a.active!=null).map(([p])=>p);
  assert.ok(active.length>0);
  // Next actual model tick uses the same held ISIN and only an observed
  // research pair. It may value/stop an existing position, but may never
  // create a new case from this quote in a flat profile.
  const nextScheduled=scheduledTime+60000,nextNow=now+60000;
  const nextSource=sourceAt(nextNow,nextScheduled,'research');
  const nextInput=await readSource(nextSource,nextNow,[isin]);
  const nextAt=new Date(nextNow-10000).toISOString();
  const nextMarket={...market,dataAt:nextNow-10000,
    analysisBarAt:Math.floor(nextNow/300000)*300000-300000};
  const nextRows={},nextRevisions={};
  for(const [tf,n] of Object.entries({'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240})){
    const step=n*60000,end=Math.floor(nextNow/step)*step;
    nextRows[tf]=Array.from({length:200},(_,i)=>JSON.stringify({openTime:end-(200-i)*step,open:4000,
      high:4001,low:3999,close:4000,source:'biquote · XAU/USD Broker/MT5',instrument:'XAU/USD',
      isOpen:false,providerIsOpen:false,estimated:false}));
    nextRevisions[tf]={revision:2,digest:sha('['+nextRows[tf].join(',')+']')};
  }
  const heldPacket=await composeClassicPacket({...marketPacket,now:nextNow,classicMarket:nextMarket,
    monitoring:Object.fromEntries(active.map(p=>[p,nextMarket])),
    classicPolicy:{...marketPacket.classicPolicy,issuedAt:nextNow,expiresAt:nextNow+120000},
    spots:{...marketPacket.spots,spot_price_as_of:nextAt},barRows:nextRows,revisions:nextRevisions},
    nextInput,classicProfiles,project,selector.selectProfiles,selector.evaluate,false);
  assert.deepEqual(heldPacket.productInputEvidence.entryQuoteIsins,[]);
  assert.ok(Object.values(heldPacket.selections).every(x=>x.choices.length===0));
  assert.deepEqual(heldPacket.quotes,nextSource.quotes);
  const next=await bookClassicObservation(storage,result.slot,heldPacket,heldPacket.selections,
    heldPacket.quotes,(snapshot,observationJson)=>{
      const plan=strictPlan(snapshot,observationJson);
      recordVector('guarded-held-valuation',snapshot,observationJson,plan);
      return plan;
    },()=>nextNow+1000,false,nextScheduled);
  assert.equal(next.status,'booked');
  for(const [p,row] of Object.entries(next.accounts)){
    const control=JSON.parse(db.prepare('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').get().payload);
    assert.equal(control.checkedAt,nextNow);
    if(active.includes(p))assert.ok(Number.isFinite(row.equity));
    else assert.equal(row.active,null);
  }
  assert.deepEqual(readClassicScheduledReceipt(storage,nextScheduled),{...next,status:'duplicate'});
  console.log('Guarded synthetic firm opening, mixed-source selection, held-only valuation, eight-account commits and atomic receipts passed.');
}finally{db.close();}
