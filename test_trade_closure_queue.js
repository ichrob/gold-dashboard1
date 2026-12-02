const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const queued=[{trade:{tradeId:'closed',active:true,stop:95},event:{kind:'stop'}},
 {trade:{tradeId:'other',active:true,stop:80}}];
let stored=JSON.stringify(queued),closedId;
const c={window:{addEventListener(){},BobTradeSync:{current:()=>({tradeId:'closed',active:true}),close:t=>{closedId=t.tradeId;return true;}}},
 document:{addEventListener(){},getElementById(){return null;}},setInterval(){},
 localStorage:{getItem:()=>stored,setItem:(key,value)=>{stored=value;}}};
vm.runInNewContext(fs.readFileSync('real_trade_journal.js','utf8'),c);
c.window.BobRealTrades.reconcileClosed([{id:'closed',active:false,snapshot:{tradeId:'closed',active:false,stop:100,settlement:{netCHF:7}}}]);
const saved=JSON.parse(stored);
assert.equal(closedId,'closed');assert.equal(saved[0].trade.active,false);
assert.equal(saved[0].trade.settlement.netCHF,7);assert.equal(saved[0].event.staleClientTrade.stop,95);
assert.equal(saved[0].event.kind,'stop');assert.deepEqual(saved[1],queued[1]);
console.log('Closed-trade sync retains queued observations without reopening or touching another trade');

(async()=>{
 const assert=require('assert/strict');
 const terminal={tradeId:'ko-1',active:false,terminalEvidence:{kind:'issuer-terminal',settlementConfirmed:false},product:{isin:'SYNTHETIC'}};
 const closedRow={id:'ko-1',active:false,snapshot:terminal};
 let current={tradeId:'ko-1',active:true},requests=[],writes=[],closeCount=0;
 let stored=JSON.stringify([{trade:{tradeId:'ko-1',active:true,stop:99}}]);
 const context={window:{addEventListener(){},BobTradeSync:{current:()=>current,close:s=>{current=s;closeCount++;return true;}}},
  document:{addEventListener(){},getElementById(){return null;}},setInterval(){},Date,
  AbortSignal,fetch:async(url,opt)=>{requests.push(url);if(url.endsWith('/write'))writes.push(JSON.parse(opt.body));return {ok:true,json:async()=>({trades:[closedRow]})};},
  localStorage:{getItem:()=>stored,setItem:(key,value)=>{stored=value;}}};
 vm.runInNewContext(fs.readFileSync('real_trade_journal.js','utf8'),context);
 const api=context.window.BobRealTrades;
 const state=api.workflowState([closedRow],current,{available:true});
 assert.equal(state.steps[5],true);assert.equal(state.steps[6],false);
 await api.refreshClosure();
 assert.equal(closeCount,1);assert.equal(current.active,false);
 assert.equal(requests[0],'/api/real-trades/read');
 assert.equal(writes.length,1);assert.equal(writes[0].trade.active,false);
 assert.equal(writes[0].trade.terminalEvidence.settlementConfirmed,false);
 assert.equal(writes[0].trade.actualExecution,undefined);
 assert.equal(requests.some(x=>x.includes('trade-email')),false);
 await api.refreshClosure();
 assert.equal(closeCount,1);
 console.log('Automatic terminal closure works without purchase panel or settlement, before stale plan writes');
})().catch(err=>{console.error(err);process.exitCode=1;});
