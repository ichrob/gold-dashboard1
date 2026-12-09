import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const dependency=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=dependency('miniflare');
const files=await Promise.all(['worker.mjs','cloudflare-ledger.mjs','cloudflare-warning-review.mjs'].map(async path=>({
  type:'ESModule',path,contents:await readFile(new URL(path,import.meta.url),'utf8')})));
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const ends=Object.fromEntries(profiles.map(profile=>[profile,Date.parse('2027-01-31T15:00:00Z')]));
const version='11111111-1111-4111-8111-111111111111';
const fixture=fileURLToPath(new URL('model_fixture.py',import.meta.url));

function python(data){
  const result=spawnSync('python',[fixture],{input:JSON.stringify(data),encoding:'utf8',
    maxBuffer:16*1024*1024,env:{...process.env,BOB_TEST_ALL_SIGNALS:'1',BOB_TEST_QUOTE_KIND:'issuer'}});
  if(result.status!==0)throw Error(result.stderr);
  return JSON.parse(result.stdout);
}

function runtime(enabled='1',{packet=null,persist}={}){
  let modelCalls=0,inputCalls=0;
  const mf=new Miniflare({modules:files,compatibilityDate:'2026-07-01',
    durableObjects:{CLASSIC_LEDGER:{className:'ClassicLedger',useSQLite:true}},
    ...(persist?{durableObjectsPersist:persist}:{}),
    bindings:{CLASSIC_ENABLED:enabled,CLASSIC_EARLY_WARNING:'0',CLASSIC_DISPATCH_TOKEN:'d'.repeat(32),
      CLASSIC_DO_TOKEN:'o'.repeat(32),CLASSIC_MODEL_VERSION:version,
      CLASSIC_PROFILE_ENDS:JSON.stringify(ends)},
    serviceBindings:{
      CLASSIC_INPUT:async()=>{inputCalls++;return Response.json(packet??{scope:'wrong'});},
      CLASSIC_MODEL:async request=>{
        modelCalls++;
        if(!packet)return new Response(null,{status:500});
        assert.equal(request.headers.get('X-Bob-Classic-Model-Version'),version);
        const plan=python({action:'plan',...await request.json()});
        return new Response(JSON.stringify(plan),{headers:new Headers({
          'Content-Type':'application/json','X-Bob-Classic-Model-Version':version})});
      },
    },outboundService:()=>{throw Error('unexpected external request')}});
  return {mf,calls:()=>({inputCalls,modelCalls})};
}

let item=runtime('0');
const scheduledTime=Math.floor(Date.now()/60000)*60000;
try{
  assert.equal((await item.mf.dispatchFetch('https://classic.internal/v1/tick',{
    method:'POST',headers:{Authorization:'Bearer '+ 'd'.repeat(32)},body:JSON.stringify({scheduledTime})})).status,404);
  assert.deepEqual(item.calls(),{inputCalls:0,modelCalls:0});
}finally{await item.mf.dispose();}

item=runtime();
try{
  assert.equal((await item.mf.dispatchFetch('https://classic.internal/v1/tick',{
    method:'POST',body:JSON.stringify({scheduledTime})})).status,404);
  assert.equal((await item.mf.dispatchFetch('https://classic.internal/v1/tick',{
    method:'POST',headers:{Authorization:'Bearer '+ 'd'.repeat(32)},body:JSON.stringify({scheduledTime})})).status,503);
  assert.deepEqual(item.calls(),{inputCalls:1,modelCalls:0});
  console.log('Classic service entry stays private, default-off and fail-closed before ledger opening.');
}finally{await item.mf.dispose();}

const persist=await mkdtemp(join(tmpdir(),'bob-classic-entry-'));
const before=Object.fromEntries(profiles.map(profile=>[profile,{control:{activeCase:null}}]));
const positiveScheduledTime=Math.floor(Date.now()/60000)*60000;
const packetNow=Math.min(positiveScheduledTime+59000,Math.max(positiveScheduledTime,Date.now()-1000));
const generated=python({action:'inputs',stage:1,before,now:packetNow});
const packet={scope:'external-paper-comparison-v1',...generated.sample,
  selections:generated.selections,quotes:generated.quotes};
try{
  item=runtime('1',{packet,persist});
  let response=await item.mf.dispatchFetch('https://classic.internal/v1/tick',{
    method:'POST',headers:{Authorization:'Bearer '+ 'd'.repeat(32)},body:JSON.stringify({scheduledTime:positiveScheduledTime})});
  assert.equal(response.status,200);
  assert.equal((await response.json()).status,'booked');
  assert.deepEqual(item.calls(),{inputCalls:1,modelCalls:1});
  await item.mf.dispose();

  item=runtime('1',{packet,persist});
  response=await item.mf.dispatchFetch('https://classic.internal/v1/tick',{
    method:'POST',headers:{Authorization:'Bearer '+ 'd'.repeat(32)},body:JSON.stringify({scheduledTime:positiveScheduledTime})});
  assert.equal(response.status,200);
  assert.equal((await response.json()).status,'duplicate');
  assert.deepEqual(item.calls(),{inputCalls:1,modelCalls:0});
  console.log('Classic service entry completes an eight-account model commit and restart retry without replay.');
}finally{
  if(item?.mf)await item.mf.dispose();
  await rm(persist,{recursive:true,force:true});
}
