import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';

const dependency=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'));
const {Miniflare}=dependency('miniflare');
const files=await Promise.all(['worker.mjs','cloudflare-ledger.mjs','cloudflare-warning-review.mjs'].map(async path=>({
  type:'ESModule',path,contents:await readFile(new URL(path,import.meta.url),'utf8')})));
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const ends=Object.fromEntries(profiles.map(profile=>[profile,Date.parse('2027-01-31T15:00:00Z')]));

function runtime(enabled='1'){
  let modelCalls=0,inputCalls=0;
  const mf=new Miniflare({modules:files,compatibilityDate:'2026-07-01',
    durableObjects:{CLASSIC_LEDGER:{className:'ClassicLedger',useSQLite:true}},
    bindings:{CLASSIC_ENABLED:enabled,CLASSIC_EARLY_WARNING:'0',CLASSIC_DISPATCH_TOKEN:'d'.repeat(32),
      CLASSIC_DO_TOKEN:'o'.repeat(32),CLASSIC_MODEL_VERSION:'11111111-1111-4111-8111-111111111111',
      CLASSIC_PROFILE_ENDS:JSON.stringify(ends)},
    serviceBindings:{
      CLASSIC_INPUT:async()=>{inputCalls++;return Response.json({scope:'wrong'});},
      CLASSIC_MODEL:async()=>{modelCalls++;return new Response(null,{status:500});},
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
