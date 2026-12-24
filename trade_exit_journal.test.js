const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ctx={window:{addEventListener(){}},document:{addEventListener(){}},localStorage:{getItem(){return null}},setInterval(){},console,Date,JSON,Map,Number,Array};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'real_trade_journal.js'),'utf8'),ctx);
const journal=ctx.window.BobRealTrades;
const rules=['hold-to-last-observation','positive-peak-break-even','giveback-50pct-of-observed-positive-peak','giveback-25pct-of-observed-positive-peak'];
function review(values){
 return {rankingStatus:'bounded-observed-marks-only',winnerConfirmed:false,
 observedRanking:rules.map((rule,i)=>({rule,markBeforeSaleCostsCHF:values[i],executionVerified:false,rank:i===0?1:2})),
 strategyComparisons:rules.map((rule,i)=>({rule,comparisonMarkBeforeSaleCostsCHF:values[i],comparisonBasis:'last-observation-no-exit'}))};
}
test('same already opened cases only, no winner assertion or additional request',()=>{
 const a=review([1,0,2,3]),b=review([2,4,1,-1]);
 const one=journal.compareExitSamples([a]);assert.equal(one.cases,1);assert.equal(one.rows.length,0);
 const r=journal.compareExitSamples([a,b,{...a,rankingStatus:'excluded-observations-no-ranking'}]);
 assert.equal(r.cases,2);assert.equal(r.rows[0].rule,rules[1]);assert.equal(r.rows[0].totalMarkCHF,4);assert.equal(r.winnerConfirmed,false);
 const fake=review([20,20,20,20]);fake.observedRanking[0].executionVerified=true;
 assert.equal(journal.compareExitSamples([a,fake]).cases,1);
});
test('historical display labels marks, costs and timing without claiming orders',()=>{
 const r=review([1,0,2,3]);
 r.strategyComparisons[0].retrospectiveSaleFeeScenarioCHF=.5;
 r.recommendationTiming={generatedAt:1800000000000,referenceMarkBeforeSaleCostsCHF:1,priorGivebackCHF:2,possibleEarlierExitCostCHF:3,possibleFurtherLossCHF:4};
 const text=Array.from(journal.reviewLines({protectionReplay:r})).join(' ');
 assert.match(text,/Keine simulierte oder echte Ausführung/);assert.match(text,/historischer Verkaufsgebühr/);
 assert.match(text,/Kein Nachweis eines zu frühen oder zu späten Verkaufs/);
 assert.match(Array.from(journal.reviewProtection({strategyComparisons:[]})).join(' '),/kein historischer Gewinner/);
});
test('active display labels modeled stop and already reflected spread',()=>{
 const lines=Array.from(journal.activeProtectionLines({exitProtectionEvidence:{status:'observed-model-only',earlyOpposition:true,modelStopGold:101,meanTrueRangeGold:2},acquisitionEvidence:{status:'estimated-before-sale-costs',beforeSaleCostsCHF:3,acquisitionFeesCHF:1,spreadCHF:.2,fxOriginalClockVerified:false}})).join(' ');
 assert.match(lines,/kein bestätigter Trendwechsel/);assert.match(lines,/kein Broker-Stopp/);
 assert.match(lines,/im Geldkurs bereits berücksichtigt/);assert.match(lines,/weitere Verkaufskosten unbekannt/);
 assert.match(lines,/Original-FX-Zeit nicht bestätigt/);
 assert.match(Array.from(journal.activeProtectionLines({})).join(' '),/noch nicht vollständig/);
});
