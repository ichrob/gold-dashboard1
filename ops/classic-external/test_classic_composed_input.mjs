// Offline integration: real isolated Python planner, original generated JS
// selector and transactional native SQLite. Provider observations are fixtures.
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {classicProfiles,openClassicCampaign,bookClassicObservation,readClassicScheduledReceipt} from './cloudflare-ledger.mjs';
import {composeClassicPacket,readClassicProductInput} from './classic-input-bridge.mjs';
const selector=await import(pathToFileURL(resolve(process.argv[2])).href);
const modulePath=resolve(process.env.BOB_TEST_CLASSIC_PACKAGE);
const sha=s=>createHash('sha256').update(s).digest('hex');
const scheduledTime=Date.parse('2026-12-09T10:00:00Z'),now=scheduledTime+20000;
const at=new Date(now-10000).toISOString(),isin='DE000TEST009';
const version='11111111-1111-4111-8111-111111111111';
const campaign='classic-cloudflare-20261209';
const conditions=Object.fromEntries(Object.entries({underlying:'XAU/USD',currency:'EUR',ratio:.1,
  type:'BEST Turbo-Optionsscheine (Open-End)',maturity:'Open End',ko:3000,strike:3000})
  .map(([k,value])=>[k,{value,source:'https://issuer.invalid/'+isin,at,reviewedAt:at,dateText:'09.12.2026',conditionVerified:true}]));
const quote={isin,productVerified:true,found:false,eligible:false,isExecutableQuote:false,degiroExecutable:false,
  source:'Société Générale · offizielle Produktdaten',sourceUrl:'https://issuer.invalid/'+isin,currency:'EUR',
  checkedAt:at,leverage:36,leverageCalculation:{available:true,inputsFresh:true,inputs:{basisPriceUsd:4000,
    basisAt:at,usdEur:.9,ratio:.1,askEur:10,fxDataAt:at,fxEffectiveAt:at}},
  metadata:{status:1,direction:'LONG',underlyingType:'SPOT',underlying:'XAU/USD',issuerExchangeCode:'CBDE',
    currency:'EUR',ratio:.1,ko:3000,strike:3000,termsDated:true,termsDate:'09.12.2026'},conditions,
  secondaryQuote:{isin,bid:9.99,ask:10,price:10,bidAt:at,askAt:at,quoteAt:at,source:'comdirect · SG LiveTrading',
    venue:'LT Societe Generale',currency:'EUR',priceKind:'market-observation',isExecutableQuote:false,degiroExecutable:false,delayed:false}};
const listJson=JSON.stringify({listOrigin:'degiro-screenshot',listUploadedAt:new Date(scheduledTime-3600000).toISOString(),
  products:[{isin,name:'Synthetic Gold BEST LONG',productDirection:'LONG',isinConfirmed:true}]});
const source={scope:'classic-original-product-source-v1',scheduledTime,capturedAt:now-5000,
  listJson,listSha256:sha(listJson),quotes:{[isin]:quote}};
const env={CLASSIC_PRODUCTS_VERSION:version,CLASSIC_PRODUCTS_TOKEN:'p'.repeat(32),
  CLASSIC_PRODUCTS:{fetch:async()=>Response.json(source,{headers:{'X-Bob-Classic-Products-Version':version}})}};
const productInput=await readClassicProductInput(env,scheduledTime,[],()=>now);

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
const p=model({action:'select',data:{now,classicMarket:market,monitoring:{},quotes:source.quotes,issuerFx:null}});
assert.deepEqual(p.observedQuoteIsins,[isin]);
assert.equal(p.quotes[isin].paperQuoteAccepted,true);
assert.equal(p.quotes[isin].degiroExecutable,false);
assert.equal(source.quotes[isin].paperQuoteAccepted,undefined);
const packet=await composeClassicPacket(marketPacket,productInput,classicProfiles,
  data=>model({action:'select',data}),selector.selectProfiles,selector.evaluate,true);
assert.deepEqual(Object.keys(packet.selections),classicProfiles);
assert.ok(packet.selections.normal1000dec.choices.some(q=>q.isin===isin&&q.paperOnly===true));
assert.deepEqual(packet.quotes,source.quotes);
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
    assert.equal(JSON.parse(observationJson).sample.productInputEvidence.listSha256,sha(listJson));
    return model({action:'plan',snapshot,observationJson});
  },()=>now+1000,false,scheduledTime);
  assert.equal(result.status,'booked');
  assert.equal(Object.keys(result.accounts).length,8);
  assert.equal(calls,1);
  for(const p of classicProfiles){
    const control=JSON.parse(db.prepare('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').get().payload);
    assert.equal(control.checkedAt,now);
  }
  assert.deepEqual(readClassicScheduledReceipt(storage,scheduledTime),{...result,status:'duplicate'});
  console.log('Synthetic original list + observed research-only pair + original selector + isolated eight-account model + atomic receipt passed.');
}finally{db.close();}
