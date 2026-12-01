'use strict';
const assert=require('node:assert/strict');
const {calculate}=require('./model_product_reference.js');
const now=Date.parse('2026-11-16T14:00:00Z'), at=new Date(now-10000).toISOString();
const ref=new Date(now-180000).toISOString();
function fixture(direction='LONG'){
 const sign=direction==='LONG'?1:-1,ko=direction==='LONG'?3900:4500;
 const plan={available:true,direction,entry:4200,stop:4200-sign*30,
   target:4200+sign*60,atr:10,at};
 const quote={isin:'DE000FG14AV8',currency:'EUR',productVerified:true,
   metadata:{status:1,underlyingType:'SPOT',direction,currency:'EUR'},
   productModel:{isin:'DE000FG14AV8',verifiedSimpleTurbo:true,underlying:'XAU/USD',
     direction,ko,strike:ko,ratio:.1,tradingEndAt:new Date(now+3600000).toISOString()},
   calculatedProduct:{kind:'calculated-turbo',available:true,currency:'EUR',direction,
     bidEur:20,askEur:20.1,goldUsd:4200,usdEur:.9,ratio:.1,strikeUsd:ko,
     priceAt:at,goldAt:at,fxDataAt:at,fxEffectiveAt:at,calculatedAt:at,
     referenceAt:ref,validation:{ready:false}}};
 const spots={xaus:4200,is_genuine_xauusd_spot:true,spot_price_as_of:at,
   usd_eur_meta:{rate:.9,fetchedAt:at}};
 return {quote,plan,spots,now};
}
for(const direction of ['LONG','SHORT']){
 const x=fixture(direction),copy=JSON.stringify(x),out=calculate(x);
 assert.equal(out.available,true,direction+': '+out.reason);
 assert.equal(out.mode,'anchored-estimate');
 assert.equal(out.simulationPlanningUsable,true);
 assert.equal(out.simulationFillAllowed,false);
 assert.equal(out.executable,false);
 assert.equal(out.entryApproved,false);
 assert.equal(out.copyAllowed,false);
 assert.equal(out.modelEntry,20.1);
 assert(Math.abs(out.modelStop-17.3)<1e-8);
 assert(Math.abs(out.modelTarget-25.4)<1e-8);
 assert.equal(JSON.stringify(x),copy);
 const unsupported=structuredClone(x);delete unsupported.quote.calculatedProduct;
 const contract=calculate(unsupported);
 assert.equal(contract.available,true);
 assert.equal(contract.mode,'intrinsic-only');
 assert.equal(contract.simulationFillAllowed,false);
 assert.equal(contract.modelEntry,27);
 assert.equal(contract.modelStop,24.3);
 assert.equal(contract.modelTarget,32.4);
 const stopped=structuredClone(x);stopped.quote.productModel.verifiedSimpleTurbo=false;
 assert.equal(calculate(stopped).available,false);
 const stale=structuredClone(x);stale.spots.spot_price_as_of=new Date(now-61000).toISOString();
 assert.equal(calculate(stale).available,false);
 const fxStale=structuredClone(x);fxStale.spots.usd_eur_meta.fetchedAt=new Date(now-61000).toISOString();
 assert.equal(calculate(fxStale).available,false); // no explicit projection provenance
 const paired=structuredClone(fxStale);
 paired.spots.researchFxPairs={EUR:{rate:.9,fetchedAt:at,source:'biquote',researchOnly:true,tradeApproved:false}};
 const pairResult=calculate(paired);
 assert.equal(pairResult.available,true);
 assert.equal(pairResult.fxBasis,'research-pair-cache');
 assert.equal(pairResult.fxAt,at);
 assert.equal(pairResult.simulationFillAllowed,false);
 assert.equal(pairResult.entryApproved,false);
 assert.equal(pairResult.copyAllowed,false);
 for(const patch of [{source:'unknown'},{researchOnly:false},{tradeApproved:true},{rate:-1},
  {fetchedAt:new Date(now-61000).toISOString()},{fetchedAt:new Date(now+1).toISOString()}]){
  const invalid=structuredClone(paired);Object.assign(invalid.spots.researchFxPairs.EUR,patch);
  assert.equal(calculate(invalid).available,false);
 }
 const wrongPair=structuredClone(paired);wrongPair.spots.researchFxPairs={CHF:wrongPair.spots.researchFxPairs.EUR};
 assert.equal(calculate(wrongPair).available,false);

 const recovered=structuredClone(fxStale);
 Object.assign(recovered.quote.calculatedProduct,{eligible:false,isDegiroQuote:false,
   fxEffectiveAt:new Date(now-25000).toISOString()});
 const recovery=calculate(recovered);
 assert.equal(recovery.available,true);
 assert.equal(recovery.mode,'anchored-estimate');
 assert.equal(recovery.fxBasis,'dated-product-projection');
 assert.equal(recovery.fxAt,recovered.quote.calculatedProduct.fxEffectiveAt);
 assert.equal(recovery.simulationFillAllowed,false);
 assert.equal(recovery.entryApproved,false);
 for(const mutate of [
  x=>x.quote.calculatedProduct.fxEffectiveAt=new Date(now-61000).toISOString(),
  x=>x.quote.calculatedProduct.fxDataAt=new Date(now+1000).toISOString(),
  x=>x.quote.calculatedProduct.strikeUsd+=1,
  x=>x.quote.calculatedProduct.eligible=true,
  x=>x.quote.calculatedProduct.isDegiroQuote=true,
  x=>x.quote.sourceFailure=true,
  x=>delete x.quote.calculatedProduct
 ]){
  const invalid=structuredClone(recovered);mutate(invalid);
  assert.equal(calculate(invalid).available,false);
 }
 const freshBundle=structuredClone(recovered);
 freshBundle.spots.usd_eur_meta={rate:.9,fetchedAt:at};
 assert.equal(calculate(freshBundle).fxBasis,'market-bundle');
 // A still-admissible but almost expired bundle must not mask newer
 // independently validated evidence. Ties and invalid inputs keep priority.
 const almostExpired=new Date(now-59000).toISOString();
 const newest=structuredClone(paired);
 newest.spots.usd_eur_meta.fetchedAt=almostExpired;
 const pristine=JSON.stringify(newest), newer=calculate(newest);
 assert.equal(newer.fxBasis,'research-pair-cache');
 assert.equal(newer.fxAt,at);
 assert.equal(newer.simulationFillAllowed,false);
 assert.equal(newer.entryApproved,false);
 assert.equal(JSON.stringify(newest),pristine);
 const equal=structuredClone(newest);
 equal.spots.usd_eur_meta.fetchedAt=at;
 assert.equal(calculate(equal).fxBasis,'market-bundle');
 const invalidNew=structuredClone(newest);
 invalidNew.spots.researchFxPairs.EUR.tradeApproved=true;
 assert.equal(calculate(invalidNew).fxBasis,'market-bundle');
 const latestProjection=structuredClone(recovered);
 latestProjection.spots.usd_eur_meta.fetchedAt=almostExpired;
 assert.equal(calculate(latestProjection).fxBasis,'dated-product-projection');
 assert.equal(calculate(latestProjection).fxAt,latestProjection.quote.calculatedProduct.fxEffectiveAt);
 const staleAll=structuredClone(newest);
 staleAll.now=now+51000;
 staleAll.spots.spot_price_as_of=new Date(staleAll.now).toISOString();
 assert.equal(calculate(staleAll).reason,'Aktueller bestätigter USD/EUR-Kurs fehlt');
 const ko=structuredClone(x);ko.plan.stop=ko.quote.productModel.ko;
 assert.equal(calculate(ko).available,false);
 const expired=structuredClone(x);expired.quote.productModel.tradingEndAt=new Date(now-1000).toISOString();
 assert.equal(calculate(expired).available,false);
 const foreign=structuredClone(x);foreign.quote.currency='CHF';foreign.quote.metadata.currency='CHF';
 assert.equal(calculate(foreign).available,false,'CHF requires independently fresh USD/CHF');
 foreign.spots.usd_chf_meta={rate:.9,fetchedAt:at};
 const swiss=calculate(foreign);
 assert.equal(swiss.available,true);
 assert.equal(swiss.mode,'intrinsic-only','EUR quote anchor cannot masquerade as CHF');
 assert.equal(swiss.currency,'CHF');
 assert.equal(swiss.simulationFillAllowed,false);
 assert.equal(swiss.modelStop,24.3);
 const terminated=structuredClone(x);terminated.quote.state='terminated';
 assert.equal(calculate(terminated).available,false);
 const oldProjection=structuredClone(x);
 oldProjection.quote.calculatedProduct.referenceAt=new Date(now-600000).toISOString();
 assert.equal(calculate(oldProjection).mode,'intrinsic-only',
  'unvalidated anchor older than five minutes is not an accepted price');
 oldProjection.quote.calculatedProduct.validation.ready=true;
 assert.equal(calculate(oldProjection).mode,'anchored-estimate',
  'validated anchored estimates can use the existing 30m product bound');
 const changedModel=structuredClone(x);changedModel.quote.calculatedProduct.strikeUsd+=10;
 assert.equal(calculate(changedModel).mode,'intrinsic-only',
  'changed terms invalidate any previous original-quote anchor');
 const untrusted=structuredClone(x);untrusted.spots.is_genuine_xauusd_spot=false;
 assert.equal(calculate(untrusted).available,false);
}
console.log('Bounded EUR turbo model stop/target: LONG/SHORT, provenance, KO, stale, CHF, expiry, no model-order promotion passed');

 // Exact codes report the gate that was actually evaluated; no new eligibility.
 for(const [mutate,code] of [
   [x=>delete x.quote,'MODEL_QUOTE_MISSING'],
   [x=>delete x.plan,'MODEL_GOLD_PLAN_MISSING'],
   [x=>delete x.quote.productModel,'MODEL_CONTRACT_MISSING'],
   [x=>x.quote.productModel.isin='OTHER','MODEL_ISIN_MISMATCH'],
   [x=>x.quote.productVerified=false,'MODEL_SOURCE_UNVERIFIED'],
   [x=>x.quote.metadata.tradingHalted=true,'MODEL_MARKET_STATUS_UNCONFIRMED'],
   [x=>x.quote.metadata.underlyingType='FUTURE','MODEL_UNDERLYING_MISMATCH'],
   [x=>x.quote.metadata.direction='SHORT','MODEL_DIRECTION_MISMATCH'],
   [x=>x.quote.metadata.currency='CHF','MODEL_CURRENCY_MISMATCH'],
   [x=>x.quote.productModel.verifiedSimpleTurbo=false,'MODEL_CONTRACT_UNVERIFIED'],
   [x=>delete x.quote.productModel.ratio,'MODEL_TERMS_INCOMPLETE'],
   [x=>x.plan.available=false,'MODEL_GOLD_PLAN_INVALID'],
   [x=>x.spots.spot_price_as_of=new Date(now-61000).toISOString(),'MODEL_GOLD_SPOT_UNCONFIRMED'],
   [x=>delete x.spots.usd_eur_meta,'MODEL_FX_MISSING'],
   [x=>x.quote.productModel.tradingEndAt=at,'MODEL_EXPIRED'],
   [x=>x.plan.stop=x.quote.productModel.ko,'MODEL_STOP_BEYOND_KO']
 ]){
   const input=fixture();mutate(input);const before=JSON.stringify(input),out=calculate(input);
   assert.equal(out.reasonCode,code);
   assert.equal(out.available,false);
   assert.equal(out.entryApproved,false);
   assert.equal(out.simulationFillAllowed,false);
   assert.equal(JSON.stringify(input),before);
 }
