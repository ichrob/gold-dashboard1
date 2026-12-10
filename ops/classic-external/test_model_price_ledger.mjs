import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {readFile,mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {dispatchClassicTick} from '../source-state/classic-dispatch.mjs';
const {Miniflare}=createRequire(resolve(process.env.BOB_CF_TEST_MODULES,'package.json'))('miniflare');
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov','trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const start=Date.parse('2026-12-10T13:00:00Z'),version='11111111-1111-4111-8111-111111111111';
const term={contractClockVersion:2,currency:'EUR',underlying:'XAU/USD',checked:start-60000,direction:'LONG',ratio:.01,ko:3500,strike:3500,termsBasis:'dated-issuer',termsDate:'2026-12-10',validBefore:null};
const source='import {DurableObject} from "cloudflare:workers";import {modelPriceTick} from "./model-price-ledger.mjs";export class LedgerTest extends DurableObject {async fetch(r){const t=await r.json();return modelPriceTick(this.ctx.storage,this.env,t,p=>this.env.COMPUTE.fetch("https://synthetic.internal/",{method:"POST",body:JSON.stringify(p)}).then(r=>r.json()),{clock:()=>t+(t===1796907600000?30000:20000),fx:async()=>({source:"BiQuote EUR/USD",rate:.9,at:t+(t===1796907600000?25000:15000)}),market:async(_env,_trades,_t,clocks)=>this.env.MARKET.fetch("https://synthetic.internal/",{method:"POST",body:JSON.stringify({t,clocks})}).then(r=>r.json())});}}export default{fetch(r,e){return e.LEDGER.get(e.LEDGER.idFromName("test-model-ledger")).fetch(r);}}';
const files=await Promise.all(['model-price-ledger.mjs','classic-clock.mjs','cloudflare-ledger.mjs','cloudflare-warning-review.mjs'].map(async path=>({type:'ESModule',path,contents:await readFile(new URL(path,import.meta.url),'utf8')})));
let calls=0,refreshes=0;
let dir=await mkdtemp(join(tmpdir(),'model-price-ledger-test-'));
const create=()=>new Miniflare({modules:[{type:'ESModule',path:'index.mjs',contents:source},...files.map(x=>x.path==='model-price-ledger.mjs'?{...x,contents:x.contents.replaceAll('Date.now()','Date.parse("2026-12-10T13:00:20Z")')}:x)],compatibilityDate:'2026-07-01',durableObjects:{LEDGER:{className:'LedgerTest',useSQLite:true}},durableObjectsPersist:dir,bindings:{CLASSIC_MODEL_MODE:'1',CLASSIC_RESEARCH_TOKEN:'x'.repeat(32)},serviceBindings:{
  CLASSIC_RESEARCH_INPUT:async req=>{const refresh=new URL(req.url).search==='?refresh=1';if(refresh)refreshes++;return Response.json({scope:'model-price-terms-v1',day:'2026-12-10',status:refresh?'terms-ready':'list-ready',listDigest:'a'.repeat(64),realOrders:false,modelOnly:true,executable:false,...(refresh?{terms:{DE000TEST009:term}}:{})});},
  MARKET:async req=>{const {t,clocks}=await req.json();const now=t+(t===start?30000:20000),at=t===start+60000?start+35000:t+(t===start?25000:15000),match=t===start+60000?start+25000:at;if(t===start+60000)assert.ok(clocks.includes(match));return Response.json({now,modelFxAt:match,spots:{xaus:4000,estimated:false,is_genuine_xauusd_spot:true,spot_price_as_of:new Date(at).toISOString()},classicMarket:{price:4000,priceFresh:true,dataAt:at,ready:true,direction:'NEUTRAL',analysisBarAt:(Math.floor(t/900000)-1)*900000,learningPolicy:'entry-filter-v2-guarded:baseline',ruleVersion:'intraday-trend-follow-v7',plan:null,session:{entryAllowed:true},score:50},classicPolicy:{sourceDigest:'2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b',issuedAt:now-1000,expiresAt:now+60000},classicInputStatus:'policy-confirmed',monitoring:{}});},
  COMPUTE:async req=>{calls++;const p=await req.json();let r=spawnSync('python',['-c','import json,sys;from model_price_plan import plan_model;print(json.dumps(plan_model(json.load(sys.stdin)),allow_nan=False))'],{input:JSON.stringify(p),encoding:'utf8',env:{...process.env,PYTHONPATH:process.env.BOB_TEST_CLASSIC_PACKAGE}});if(r.status!==0)throw Error(r.stderr);return Response.json(JSON.parse(r.stdout));}
}});
let mf=create();let doTick=async(t)=>{let r=await mf.dispatchFetch('https://synthetic.internal/',{method:'POST',body:JSON.stringify(t)});let result=await r.json();assert.equal(r.status,200,JSON.stringify(result));return result;};
try{
  const a=await doTick(start);assert.equal(a.status,'model-checked');assert.equal(a.checked,8);assert.equal(a.priceCount,1);assert.equal(a.priorSha,null);
  const duplicate=await doTick(start);assert.equal(duplicate.status,'model-duplicate');assert.equal(duplicate.receiptSha,a.receiptSha);assert.equal(calls,1);
  await mf.dispose();mf=create();const b=await doTick(start+60000);assert.equal(b.priorSha,a.receiptSha);assert.notEqual(b.receiptSha,a.receiptSha);assert.equal(b.checked,8);assert.equal(b.fxAt,start+25000);
  const c=await doTick(start+120000);assert.equal(c.priorSha,b.receiptSha);assert.equal(calls,3);assert.equal(refreshes,1);
  const dispatcher={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_MODEL_MODE:'1',CLASSIC_DISPATCH_TOKEN:'x'.repeat(32),CLASSIC_WRITER:{fetch:async(url,opts)=>{assert.equal(url,'https://classic.internal/v1/model-price-tick');assert.equal(JSON.parse(opts.body).scheduledTime,start);return Response.json(a);}}};
  assert.equal((await dispatchClassicTick(dispatcher,start)).checked,8);
  const mutated={...dispatcher,CLASSIC_WRITER:{fetch:async()=>Response.json({...a,checked:7})}};
  await assert.rejects(dispatchClassicTick(mutated,start));
  console.log('PASS: real local SQLite DO, three 8/8 receipts, duplicate, persisted restart, one terms refresh, no original route.');
}finally{await mf.dispose();await rm(dir,{recursive:true,force:true});}
