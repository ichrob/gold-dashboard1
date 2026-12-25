'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const source=fs.readFileSync('degiro_all_products.js','utf8');
assert.match(source,/Zusätzlicher Handelsplatzbeleg für Analyse und Simulation nicht erforderlich/);
assert.doesNotMatch(source,/Handelsfreigabe über DEGIRO: nicht bestätigt|Noch keine Handelsfreigabe/);
const combined=require('./degiro_all_products');
const depotStore=require('./degiro_portfolio_store');
function isin(n){
 const base='DETEST'+String(n).padStart(5,'0');
 for(let digit=0;digit<10;digit++)if(combined.validIsin(base+digit))return base+digit;
 throw Error('No valid synthetic ISIN');
}
const ids=Array.from({length:12},(_,i)=>isin(i+1));
const samplePortfolio={
 kind:'portfolio',
 records:ids.slice(0,5).map((id,i)=>({isin:id,product:'Synthetic Depot Factor '+i,quantity:1,currency:'EUR',
 price:'1.25',value:'1.25',accountValue:'1.16'})),
 cashBalances:[{currency:'CHF',amount:100,accountValue:100}],
 accountCurrency:'CHF'
};
const saved=depotStore.prepare(samplePortfolio,'2026-10-20T02:00:00Z');
const watchlist=ids.slice(4,12).map(id=>({isin:id,name:'Screenshot product '+id,direction:'SHORT'}));
const status={status:'stale',lastCheckedAt:'2026-10-19T19:34:03Z',
 items:watchlist.map(w=>({isin:w.isin,direction:'SHORT',state:'analysis-evidence-complete',
 quoteSourceAt:'2026-10-19T19:33:00+00:00',tradeApproved:false}))};
const proofNow=Date.parse('2026-10-20T02:00:00Z');
const originalProof={
 isin:ids[6],state:'analysis-evidence-complete',
 quoteSourceAt:'2026-10-20T01:59:35Z',missing:[],
 tradeApproved:true,degiroVerified:true
};
const issuerOnly=combined.rankingProof(originalProof,'ok',proofNow);
assert.equal(issuerOnly.state,'issuer-observed');
assert.equal(issuerOnly.brokerExecutionConfirmed,false);
assert.equal(issuerOnly.tradeApproved,false);
const missingProof=combined.rankingProof({...originalProof,state:'incomplete',
 missing:['quote','ko-time','leverage-time','quote']},'ok',proofNow);
assert.equal(missingProof.state,'incomplete');
assert.deepEqual(missingProof.missing,['Geld-/Briefpaar','KO-Gültigkeitszeit','Hebelzeit']);
const display={isin:ids[6],kind:'degiro-display-observation',source:'DEGIRO-App',
 bid:13.06,ask:13.07,currency:'EUR',venue:'Example OTC',displayedTime:'20/10/2026 03:59',
 displayTimezone:null,sourceTime:null,researchOnly:true,historicalOnly:true,current:false,
 executionConfirmed:false,tradeApproved:false,rankingsEligible:false};
const displayItem={isin:ids[6],state:'incomplete',missing:['quote','quote-time'],brokerDisplayQuote:display};
const displayed=combined.combine(null,[],{status:'ok',items:[displayItem]},[],proofNow)[0];
assert.equal(displayed.brokerDisplayQuote.bid,13.06);
assert.equal(displayed.quote,null,'Broker screen is not an independently dated quote');
assert.equal(displayed.quoteSourceAt,null);
assert.equal(displayed.rankingProof.state,'incomplete');
assert.equal(displayed.rankingEligible,false);
assert.equal(displayed.tradeApproved,false);
assert.equal(combined.summary([displayed],{status:'ok',items:[displayItem]}).currentObserved,0);
for(const changed of [{isin:ids[1]},{current:true},{ask:1},{tradeApproved:true},{sourceTime:'2026-10-20T02:00:00Z'}])
 assert.equal(combined.brokerDisplayQuote({...displayItem,brokerDisplayQuote:{...display,...changed}}),null);
assert.equal(combined.brokerDisplayQuote({...displayItem,state:'terminated'}),null);
assert.equal(combined.rankingProof({...originalProof,state:'incomplete',
 missing:['unrecognized-issuer-check']},'ok',proofNow).state,'incomplete');
assert.deepEqual(combined.rankingProof({...originalProof,state:'incomplete',
 missing:['toString']},'ok',proofNow).missing,['Weiterer Pflichtnachweis']);
assert.equal(combined.rankingProof(originalProof,'stale',proofNow).state,'stale');
assert.equal(combined.rankingProof({...originalProof,quoteSourceAt:null},'ok',proofNow).state,'unverified');
assert.equal(combined.rankingProof({...originalProof,quoteSourceAt:'2026-10-19T12:00:00Z'},'ok',proofNow).state,'unverified');
assert.equal(combined.rankingProof({...originalProof,state:'excluded-factor'},'ok',proofNow).state,'excluded');
assert.equal(combined.rankingProof({...originalProof,state:'terminated'},'ok',proofNow).state,'excluded');
const safeDisplay=combined.combine(null,[{isin:ids[6],name:'Gold Turbo'}],
 {status:'ok',items:[{...originalProof,missing:['quote','ko-time'],state:'incomplete'}]},[],proofNow);
assert.equal(safeDisplay[0].rankingProof.state,'incomplete');
assert.equal(safeDisplay[0].rankingEligible,false);
assert.equal(safeDisplay[0].executableQuote,false);

const items=combined.combine(saved,watchlist,status,[],Date.parse('2026-10-20T02:00:00Z'));
assert.equal(items.length,12,'5 portfolio + 8 watchlist, one overlap');
const overlap=items.find(x=>x.isin===ids[4]);
assert(overlap.inDepot&&overlap.inWatchlist&&overlap.inAudit,'Duplicate ISIN must be merged');
assert.equal(overlap.quantity,1);
assert.equal(items.filter(x=>x.inDepot).length,5);
assert.equal(items.filter(x=>x.inWatchlist||x.inAudit).length,8);
assert(items.every(x=>x.tradeApproved===false && x.executableQuote===false &&
 x.degiroConnected===false && x.rankingEligible===false));
assert(items.find(x=>x.isin===ids[0]).productKind==='factor');
assert(items.find(x=>x.isin===ids[11]).inDepot===false);
assert.equal(combined.safeAudit(status).status,'stale');
const recentIssuer={isin:ids[5],sourceObservations:[{
 bid:12.1,ask:12.2,currency:'EUR',source:'SG Vergleich',
 bidAt:'2026-10-20T01:59:35Z',askAt:'2026-10-20T01:59:35Z',
 researchOnly:true,degiroExecutable:false
}]};
const staleIssuer=combined.auditQuote(recentIssuer,Date.parse('2026-10-20T02:00:00Z'),'stale');
assert(staleIssuer&&!staleIssuer.fresh,'Stale overall report cannot claim fresh price');
assert.equal(staleIssuer.degiroExecutable,false);
const currentIssuer=combined.auditQuote(recentIssuer,Date.parse('2026-10-20T02:00:00Z'),'ok');
assert(currentIssuer.fresh,'Dated issuer pair may be shown as timely comparison');
assert.equal(currentIssuer.researchOnly,true);
assert.equal(combined.auditQuote({isin:ids[5],sourceObservations:[{
 ...recentIssuer.sourceObservations[0],askAt:null
}]},Date.parse('2026-10-20T02:00:00Z'),'ok'),null,'Issuer price pair requires both clocks');

assert.equal(combined.summary(items,status).accountSynced,false);
const factorIsin='DE000PU0D101';
assert.equal(combined.validIsin(factorIsin),true);
// Corrected owner request: ten source entries include one factor, leaving
// NINE active Gold KO candidates. Do not invent a replacement tenth KO.
const sourceTen=[...ids.slice(0,9).map(isin=>({isin,name:'Gold Turbo '+isin})),
 {isin:factorIsin,name:'BNP Faktor 15'}];
assert.equal(sourceTen.length,10);
const activeNine=combined.combine(null,sourceTen,
 {status:'ok',items:sourceTen.map(p=>({isin:p.isin,
   state:p.isin===factorIsin?'excluded-factor':'analysis-evidence-complete'}))},
 [],Date.now());
assert.equal(activeNine.length,9,'Ten original entries minus one excluded factor = nine active KO products');
assert(activeNine.every(x=>x.isin!==factorIsin));
assert(activeNine.every(x=>x.rankingEligible===false),'A display-count change must not grant broker execution');
const secondFactorIsin='DE000PK778A1';
assert.equal(combined.validIsin(secondFactorIsin),true);
const screenshotTen=[
 ...ids.slice(0,8).map(isin=>({isin,name:'Gold Turbo '+isin})),
 {isin:factorIsin,name:'BNP GOLD Faktor 15 Long'},
 {isin:secondFactorIsin,name:'BNP GOLD Constant Leverage short'}
];
assert.equal(screenshotTen.length,10);
const activeEight=combined.combine(null,screenshotTen,
 {status:'ok',items:screenshotTen.map(p=>({
  isin:p.isin,state:[factorIsin,secondFactorIsin].includes(p.isin)?
   'excluded-factor':'analysis-evidence-complete'
 }))},[],Date.now());
assert.equal(activeEight.length,8,'Two screenshot-proven factor rows leave exactly eight KO candidates');
assert(activeEight.every(x=>![factorIsin,secondFactorIsin].includes(x.isin)));
assert(activeEight.every(x=>x.rankingEligible===false));


assert.equal(combined.factorExcluded({isin:factorIsin,state:'excluded-factor'}),true);
const hiddenFactor=combined.combine(null,[{isin:factorIsin,name:'BNP Faktor 15',direction:'LONG'}],
 {status:'ok',items:[{isin:factorIsin,state:'excluded-factor',missing:['factor']},
  {isin:ids[11],state:'analysis-evidence-complete',direction:'SHORT'}]},[],Date.now());
assert(hiddenFactor.every(x=>x.isin!==factorIsin),'Factor cannot occupy an active KO observation slot');
assert(hiddenFactor.some(x=>x.isin===ids[11]),'Unrelated KO candidate must remain');
const actualHolding=combined.combine({records:[{isin:factorIsin,type:'factor',product:'BNP Faktor 15',
 quantity:2,currency:'EUR',price:'10.00',value:'20.00'}]},[],{
 status:'stale',items:[{isin:factorIsin,state:'excluded-factor',missing:['factor']}]},[],Date.now());
assert.equal(actualHolding.length,1,'Genuine held factor stays visible in depot view');
assert(actualHolding[0].inDepot&&actualHolding[0].productKind==='factor');
assert.equal(actualHolding[0].rankingEligible,false);

const storage={
 getItem:key=>key==='bobDegiroProductsV2'?JSON.stringify({version:2,
  products:watchlist, listUploadedAt:'2026-10-19T06:30:00Z'}):null
};
const recovered=combined.readWatchlist(storage);
assert.equal(recovered.length,8);
const quoted={
 isin:ids[4],
 quote:{isin:ids[4],bid:18.12,ask:18.14,currency:'CHF',
 bidAt:'2026-10-20T01:59:35+00:00',askAt:'2026-10-20T01:59:35+00:00',
 source:'SG - chart',researchOnly:true}
};
const fresh=combined.combine(saved,watchlist,status,[quoted],Date.parse('2026-10-20T02:00:00Z'));
assert(fresh.find(x=>x.isin===ids[4]).quote.fresh);
assert.equal(fresh.find(x=>x.isin===ids[4]).quote.degiroExecutable,false);
const stale=combined.combine(saved,watchlist,status,[quoted],Date.parse('2026-10-20T02:03:00Z'));
assert.equal(stale.find(x=>x.isin===ids[4]).quote.fresh,false);
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...quoted.quote,isin:ids[1],bid:20,ask:10}},
 Date.parse('2026-10-20T02:00:00Z')),null,'Crossed prices rejected');
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...quoted.quote,isin:ids[1],bidAt:'bad',askAt:'bad'}},
 Date.parse('2026-10-20T02:00:00Z')),null,'No undated quotes');
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...quoted.quote,isin:ids[1],askAt:null,quoteAt:null}},
 Date.parse('2026-10-20T02:00:00Z')),null,'Missing ask timestamp must not look fresh');

const originalNow=Date.parse('2026-10-20T02:00:00Z');
const pair={...quoted.quote,isin:ids[1],currency:'EUR',bid:3.15,ask:3.18,
 quoteAt:'2026-10-20T01:59:58Z',bidAt:'2026-10-20T01:59:35Z',
 askAt:'2026-10-20T01:59:40Z'};
assert.equal(combined.quoteObservation({isin:ids[1],quote:pair},originalNow).fresh,true,
 'Two separate dated components remain visible');
for(const removed of ['bidAt','askAt']){
 const partial={...pair,[removed]:null};
 assert.equal(combined.quoteObservation({isin:ids[1],quote:partial},originalNow),null,
  'Aggregate quoteAt cannot replace missing original '+removed);
 delete partial[removed];
 assert.equal(combined.quoteObservation({isin:ids[1],quote:partial},originalNow),null);
}
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...pair,bid:0}},originalNow),null,
 'Zero Geldkurs is not an observed two-sided quote');
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...pair,askAt:'2026-10-20T02:01:00Z'}},originalNow),null,
 'Future-dated ask cannot be shown as a verified pair');
assert.equal(combined.quoteObservation({isin:ids[1],quote:{...pair,bidAt:'2026-10-19T20:00:00Z'}},originalNow).fresh,false,
 'An old component cannot inherit recent aggregate quoteAt as freshness');

const injected=combined.combine(saved,watchlist,{status:'ok',items:[
 {isin:'INVALID-ISIN',name:'spoofed'},
 {isin:ids[1],tradeApproved:true,degiroVerified:true,degiroExecutable:true}
]},[],Date.now());
assert.equal(injected.length,12,'Bad server ISIN rejected');
assert(injected.every(x=>x.tradeApproved===false&&x.executableQuote===false),'Server flags cannot grant trade');
const koRow=(info)=>combined.combine(null,[],{status:'stale',items:[{isin:ids[11],direction:'LONG',...info}]},[],originalNow)[0];
const evidence={value:3210,at:'2026-10-19T20:00:00Z',source:'Testquelle',conditionVerified:true};
assert.deepEqual(koRow({fieldRecovery:{observations:{ko:evidence}}}).koObservation,
 {value:3210,at:'2026-10-19T20:00:00.000Z',source:'Testquelle',conditionVerified:true});
for(const value of [0,-1,'3210',Infinity,null])assert.equal(koRow({fieldRecovery:{observations:{ko:{...evidence,value}}}}).koObservation,null);
assert.equal(koRow({state:'terminated',fieldRecovery:{observations:{ko:evidence}}}).koObservation,null);
assert.equal(koRow({fieldRecovery:{observations:{ko:evidence}}}).tradeApproved,false);
assert.equal(combined.readWatchlist({getItem:()=>'{'}).length,0);
console.log('DEGIRO unified products: holdings/watchlist/audit union, freshness, safety and dedupe passed');

const evidenceStore={values:{},getItem(k){return this.values[k]||null;},setItem(k,v){this.values[k]=v;}};
const observed1=Date.parse('2026-10-20T08:00:00Z');
const observed2=Date.parse('2026-10-21T08:00:00Z');
assert.equal(combined.updateEvidenceHistory(evidenceStore,[{isin:ids[0]},{isin:ids[1]}],new Date(observed1).toISOString(),observed2).saved,true);
const history=combined.updateEvidenceHistory(evidenceStore,[{isin:ids[1]}],new Date(observed2).toISOString(),observed2);
assert.equal(history.items.length,2,'Old list evidence remains after new import');
assert.equal(history.items.find(x=>x.isin===ids[0]).lastSeenAt,new Date(observed1).toISOString());
assert.equal(history.items.find(x=>x.isin===ids[1]).lastSeenAt,new Date(observed2).toISOString());
assert(history.items.every(x=>x.brokerTradeable===false));
assert.equal(combined.updateEvidenceHistory(evidenceStore,[{isin:ids[2]}],new Date(observed2+60000).toISOString(),observed2).saved,false);

const historyKey='bobDegiroIsinEvidenceHistoryV1';
assert.equal(combined.updateEvidenceHistory(evidenceStore,[],new Date(observed1).toISOString(),NaN).saved,false);
for(const bad of ['{',JSON.stringify({version:2,items:[]})]){
 evidenceStore.values[historyKey]=bad;
 assert.equal(combined.updateEvidenceHistory(evidenceStore,[],new Date(observed1).toISOString(),observed2).saved,false);
 assert.equal(evidenceStore.values[historyKey],bad,'Unreadable history must not be overwritten');
}
evidenceStore.values[historyKey]=JSON.stringify({version:1,items:[{isin:ids[0],lastSeenAt:new Date(observed2+60000).toISOString(),brokerTradeable:true}]});
const repaired=combined.updateEvidenceHistory(evidenceStore,[{isin:ids[0]}],new Date(observed1).toISOString(),observed2);
assert.equal(repaired.items[0].lastSeenAt,new Date(observed1).toISOString(),'Future saved date cannot suppress original evidence');
assert.equal(repaired.items[0].brokerTradeable,false);
assert.equal(combined.updateEvidenceHistory({getItem:()=>null,setItem(){}},[],new Date(observed1).toISOString(),observed2).saved,false,'Silent write failure cannot report success');
console.log('History safety: corrupt store, future timestamps, invalid clock and silent write failure passed');

