import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';

const dependency=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=dependency('miniflare');
const selector=await readFile(process.argv[2],'utf8');
const originalFiles=await Promise.all(['worker.mjs','cloudflare-ledger.mjs','cloudflare-warning-review.mjs','classic-input-bridge.mjs','classic-clock.mjs'].map(async path=>({
  type:'ESModule',path,contents:await readFile(new URL(path,import.meta.url),'utf8')})));
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const ends=Object.fromEntries(profiles.map(profile=>[profile,Date.parse('2027-01-31T15:00:00Z')]));
const version='11111111-1111-4111-8111-111111111111';
const fixture=fileURLToPath(new URL('model_fixture.py',import.meta.url));
const scheduledTime=Date.parse('2026-12-09T17:00:00Z');
const firstClock=scheduledTime+20000;
const isin='DE000TEST009';

function python(data){
  const result=spawnSync('python',[fixture],{input:JSON.stringify(data),encoding:'utf8',
    maxBuffer:16*1024*1024,env:{...process.env,BOB_TEST_ALL_SIGNALS:'1',BOB_TEST_QUOTE_KIND:'issuer'}});
  if(result.status!==0)throw Error(result.stderr);
  return JSON.parse(result.stdout);
}

function productInput(clock) {
  const at=new Date(clock-5000).toISOString();
  const listJson=JSON.stringify({listOrigin:'degiro-screenshot',listUploadedAt:new Date(scheduledTime-3600000).toISOString(),
    products:[{isin,name:'Synthetic Gold BEST LONG',productDirection:'LONG',isinConfirmed:true}]});
  const conditions=Object.fromEntries(Object.entries({underlying:'XAU/USD',currency:'EUR',ratio:.1,
    type:'BEST Turbo-Optionsscheine (Open-End)',maturity:'Open End',ko:3000,strike:3000}).map(([k,value])=>
    [k,{value,source:'https://issuer.invalid/'+isin,at,reviewedAt:at,conditionVerified:true,dateText:'09.12.2026'}]));
  const quote={isin,productVerified:true,found:false,eligible:false,isExecutableQuote:false,degiroExecutable:false,
    source:'Société Générale · offizielle Produktdaten',sourceUrl:'https://issuer.invalid/'+isin, currency:'EUR',
    checkedAt:at,leverage:36,leverageCalculation:{available:true,inputsFresh:true,inputs:{basisPriceUsd:4000,
      basisAt:at,usdEur:.9,ratio:.1,askEur:10,fxDataAt:at,fxEffectiveAt:at}},
    metadata:{status:1,direction:'LONG',underlyingType:'SPOT',underlying:'XAU/USD',issuerExchangeCode:'CBDE',
      currency:'EUR',ratio:.1,ko:3000,strike:3000,termsDated:true,termsDate:'09.12.2026'},conditions,
    secondaryQuote:{isin,bid:9.99,ask:10,price:10,bidAt:at,askAt:at,quoteAt:at,
      source:'comdirect · SG LiveTrading',venue:'LT Societe Generale',currency:'EUR',
      priceKind:'market-observation',isExecutableQuote:false,degiroExecutable:false,delayed:false}};
  return {scope:'classic-original-product-source-v1',scheduledTime,capturedAt:clock-4000,
    listJson,listSha256:createHash('sha256').update(listJson).digest('hex'),quotes:{[isin]:quote}};
}

function runtime(enabled='1',{packet=null,persist,clock=firstClock,productFault=false,missingProductBinding=false}={}){
  let modelCalls=0,inputCalls=0,productCalls=0,projectionCalls=0;
  // Deterministic synthetic clock only in the test isolate. It avoids weekday,
  // wall-time and minute-boundary races without any production clock override.
  const files=originalFiles.map(m=>m.path==='worker.mjs'?{...m,contents:'Date.now=()=>'+clock+';\n'+m.contents}:m);
  files.push({type:'ESModule',path:'classic-selection.mjs',contents:selector});
  const mf=new Miniflare({modules:files,compatibilityDate:'2026-07-01',
    durableObjects:{CLASSIC_LEDGER:{className:'ClassicLedger',useSQLite:true}},
    ...(persist?{durableObjectsPersist:persist}:{}),
    bindings:{CLASSIC_ENABLED:enabled,CLASSIC_EARLY_WARNING:'0',CLASSIC_DISPATCH_TOKEN:'d'.repeat(32),
      CLASSIC_DO_TOKEN:'o'.repeat(32),CLASSIC_MODEL_VERSION:version,
      CLASSIC_PRODUCTS_VERSION:version,CLASSIC_PRODUCTS_TOKEN:'p'.repeat(32),
      CLASSIC_PROFILE_ENDS:JSON.stringify(ends)},
    serviceBindings:{
      ...(!missingProductBinding?{CLASSIC_PRODUCTS:async request=>{
        productCalls++;
        assert.equal(request.headers.get('Authorization'),'Bearer '+'p'.repeat(32));
        assert.equal(request.headers.get('X-Bob-Classic-Products-Version'),version);
        assert.deepEqual(await request.json(),{scheduledTime,heldIsins:[]});
        const source=productInput(clock-5000);
        if(productFault)source.listSha256='0'.repeat(64);
        return Response.json(source,{headers:{'X-Bob-Classic-Products-Version':version}});
      }}:{}),
      CLASSIC_INPUT:async()=>{inputCalls++;return Response.json(packet??{scope:'wrong'});},
      CLASSIC_MODEL:async request=>{
        if(!packet)return new Response(null,{status:500});
        assert.equal(request.headers.get('X-Bob-Classic-Model-Version'),version);
        const body=await request.json();
        const select=new URL(request.url).pathname==='/classic-select-inputs';
        if(select)projectionCalls++;else modelCalls++;
        const plan=select?python({action:'selection-inputs',data:body}):python({action:'plan',...body});
        if(!select)assert.ok(JSON.parse(body.observationJson).sample.productInputEvidence?.listSha256);
        return new Response(JSON.stringify(plan),{headers:new Headers({
          'Content-Type':'application/json','X-Bob-Classic-Model-Version':version})});
      },
    },outboundService:()=>{throw Error('unexpected external request')}});
  return {mf,calls:()=>({inputCalls,productCalls,projectionCalls,modelCalls})};
}
const none={inputCalls:0,productCalls:0,projectionCalls:0,modelCalls:0};
const tick=(item,auth=true)=>item.mf.dispatchFetch('https://classic.internal/v1/tick',{
  method:'POST',headers:auth?{Authorization:'Bearer '+'d'.repeat(32)}:{},body:JSON.stringify({scheduledTime})});

for(const [enabled,options,expected] of [['0',{},404],['1',{missingProductBinding:true},503]]){
  const item=runtime(enabled,options);
  try{assert.equal((await tick(item)).status,expected);assert.deepEqual(item.calls(),none);}
  finally{await item.mf.dispose();}
}
let item=runtime('1',{productFault:true});
try{
  assert.equal((await tick(item,false)).status,404);
  assert.equal((await tick(item)).status,503);
  assert.deepEqual(item.calls(),{...none,productCalls:1});
}finally{await item.mf.dispose();}
item=runtime();
try{
  assert.equal((await tick(item)).status,503);
  assert.deepEqual(item.calls(),{...none,productCalls:1,inputCalls:1});
}finally{await item.mf.dispose();}

const persist=await mkdtemp(join(tmpdir(),'bob-classic-entry-'));
const before=Object.fromEntries(profiles.map(profile=>[profile,{control:{activeCase:null}}]));
const packetNow=firstClock-1000;
const generated=python({action:'inputs',stage:0,before,now:packetNow});
// The actual candle-input response carries no selections or product quotes.
const packet={scope:'external-paper-comparison-v1',...generated.sample};
packet.classicMarket.context={policy:'intraday-trend-follow-v7',signalScore:0,trend:'LONG',trend2:'NEUTRAL',
  mtf:'LONG',hist:1,momentum:1,rsi:60,atr:10};
try{
  item=runtime('1',{packet,persist});
  let response=await tick(item);
  assert.equal(response.status,200);
  const booked=await response.json();
  assert.equal(booked.status,'booked');
  assert.deepEqual(item.calls(),{inputCalls:1,productCalls:1,projectionCalls:1,modelCalls:1});
  await item.mf.dispose();

  // On restart a retry in the other half-minute cannot acquire another
  // original observation or place a second virtual booking.
  item=runtime('1',{packet:{...packet,now:packetNow+30000},persist,clock:firstClock+30000});
  response=await tick(item);
  assert.equal(response.status,200);
  assert.deepEqual(await response.json(),{...booked,status:'duplicate'});
  assert.deepEqual(item.calls(),none);
  console.log('Classic real-shaped market input + original selector + eight-account commit and restart retry passed (synthetic sources).');
}finally{
  if(item?.mf)await item.mf.dispose();
  await rm(persist,{recursive:true,force:true});
}
