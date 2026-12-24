const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ctx={window:{addEventListener(){}},document:{addEventListener(){}},localStorage:{getItem(){return null}},setInterval(){},console,Date,JSON,Map,Number,Array,Intl};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'real_trade_journal.js'),'utf8'),ctx);
const journal=ctx.window.BobRealTrades;
const rules=['hold-to-last-observation','positive-peak-break-even','giveback-50pct-of-observed-positive-peak','giveback-25pct-of-observed-positive-peak'];
const review=v=>({rankingStatus:'bounded-observed-marks-only',winnerConfirmed:false,observedRanking:rules.map((rule,i)=>({rule,markBeforeSaleCostsCHF:v[i],executionVerified:false}))});
test('paired signs, median, sample threshold and no automatic tuning',()=>{
 const rows=[review([5,6,4,7]),review([1,2,3,4]),review([0,-1,1,0]),review([2,2,1,4]),review([3,2,3,2])];
 assert.equal(journal.pairedExitStats(rows.slice(0,4)).rows.length,0);
 const stats=journal.pairedExitStats(rows),r=stats.rows[0];
 assert.equal(stats.ruleChanged,false);assert.equal(stats.cases,5);
 assert.equal(r.medianDeltaCHF,0);assert.equal(r.better,2);assert.equal(r.tied,1);assert.equal(r.worse,2);
 assert.equal(r.minDeltaCHF,-1);assert.equal(r.maxDeltaCHF,1);
 rows[0].observedRanking[0].executionVerified=true;
 assert.equal(journal.pairedExitStats(rows).cases,4);
});
test('documented purchase cost and conditional fee scenario, no guessing',()=>{
 const c={status:'estimated-before-sale-costs',fxOriginalClockVerified:true,beforeSaleCostsCHF:3,acquisitionTotalCHF:10,breakEvenBeforeSaleCostsProduct:5};
 assert.equal(journal.feeScenario(c,1),2);assert.equal(journal.feeBreakEven(c,1),5.5);
 for(const value of [-1,NaN,Infinity,null,undefined])assert.equal(journal.feeScenario(c,value),null);
 assert.equal(journal.feeScenario({...c,fxOriginalClockVerified:false},1),null);
 assert.equal(journal.feeScenario(c,4),-1);
});
test('Zurich routine window in summer and winter, not a venue close',()=>{
 assert.equal(journal.workflowMinutes(Date.parse('2026-12-23T20:20:00Z')),40);
 assert.equal(journal.workflowMinutes(Date.parse('2026-07-01T19:20:00Z')),40);
 assert.equal(journal.workflowMinutes(Date.parse('2026-12-26T20:20:00Z')),null);
 assert.equal(journal.workflowMinutes(Date.parse('2026-12-23T21:20:00Z')),null);
});
test('device display, click, unknown, wrong identity and expiry kept separate',()=>{
 const at=Date.now()-10000,d={kind:'trade',eventKind:'product-giveback',tradeId:'test-fixture',generatedAt:at},msg={data:d},key=journal.localReceiptKey(d);
 assert.match(journal.receiptLine(msg,[],'provider-accepted'),/keine Anzeigequittung/);
 assert.match(journal.receiptLine(msg,[{key,at:at+1000,state:'show-resolved'}],'provider-accepted'),/Browser-Anzeigeaufruf erfolgreich/);
 assert.match(journal.receiptLine(msg,[{key,at:at+1000,state:'clicked'}],'provider-accepted'),/angeklickt/);
 assert.match(journal.receiptLine({data:{...d,tradeId:'other'}},[{key,at:at+1000,state:'clicked'}],'provider-accepted'),/keine Anzeigequittung/);
 assert.equal(journal.localReceiptKey({...d,test:true}),null);
});
const worker=fs.readFileSync(path.join(__dirname,'sw.js'),'utf8');
async function fixture(opted=true,fail=false){
 const handlers={},store=new Map(),shown=[],requests=[];
 const cache={match:async k=>k==='/__bob_push_preferences__'?{json:async()=>({trade:opted,activeTrade:true,tradeId:'fixture'})}:store.get(k)?.clone(),
  put:async(k,v)=>{store.set(k,v.clone());}};
 const c={self:{addEventListener:(n,f)=>handlers[n]=f,location:{origin:'https://fixture.invalid'},registration:{showNotification:async(title,options)=>{if(fail)throw Error('display fail');shown.push(options);}}},
  caches:{open:async()=>cache},fetch:async(...a)=>{requests.push(a);throw Error('no network');},Response,URL,Date,console};
 vm.createContext(c);vm.runInContext(worker,c);
 const data={kind:'trade',eventKind:'product-giveback',tradeId:'fixture',generatedAt:Date.now()-1000,expiresAt:Date.now()+60000};
 let result;handlers.push({data:{json:()=>({title:'test',data})},waitUntil:p=>{result=p;}});
 try{await result;}catch(_){}
 return {store,shown,handlers,requests,cache,data};
}
test('local receipt only after real display callback, no extra network',async()=>{
 const key='/__bob_local_trade_receipts_v2__';
 for(const [opted,fail] of [[false,false],[true,true]]){
  const f=await fixture(opted,fail);assert.equal(f.store.has(key),false);
 }
 const f=await fixture();assert.equal(f.shown.length,1);
 const rows=await f.store.get(key).clone().json();assert.equal(rows.length,1);assert.equal(rows[0].state,'show-resolved');
 assert.equal(f.requests.length,0);assert.equal(rows[0].key,journal.localReceiptKey(f.data));
 let done;f.handlers.notificationclick({notification:{data:f.shown[0].data,close(){}},action:'receipt-confirm',waitUntil:p=>{done=p;}});
 await done;
 const next=await f.store.get(key).clone().json();assert.equal(next.length,1);assert.equal(next[0].state,'clicked');assert.equal(f.requests.length,0);
});
