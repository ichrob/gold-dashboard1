'use strict';
// Offline paired research only; no live prices, broker orders or rule promotion.
function pairedProductProfitReplay({entry,observations,control,costs,horizonMinutes}){
 const fail=reason=>({available:false,reason,mode:'offline-product-quote-research',realOrders:false});
 const finite=v=>typeof v==='number'&&Number.isFinite(v);
 const positive=v=>finite(v)&&v>0;
 const clock=v=>Number.isSafeInteger(v)&&v>0;
 const quote=q=>q&&q.estimated===false&&q.delayed===false&&q.productStatus==='active'&&typeof q.source==='string'&&q.source.trim()&&typeof q.isin==='string'&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(q.isin)&&['EUR','CHF'].includes(q.currency)&&clock(q.at)&&positive(q.bid)&&positive(q.ask)&&q.ask>=q.bid;
 if(!quote(entry)||!['LONG','SHORT'].includes(entry.direction)||!Number.isSafeInteger(entry.quantity)||entry.quantity<1||!Array.isArray(observations)||!Number.isInteger(horizonMinutes)||horizonMinutes<10||horizonMinutes>300)return fail('invalid-entry');
 // Explicit fixed total round-trip cost assumption in product currency.
 // Financing and FX are never silently zero-filled. No currency conversion.
 if(!costs||costs.currency!==entry.currency||typeof costs.source!=='string'||!costs.source.trim()||!['entryFee','exitFee','financing','fxCost'].every(k=>finite(costs[k])&&costs[k]>=0))return fail('missing-cost-assumptions');
 const qty=entry.quantity, paid=entry.ask, total=costs.entryFee+costs.exitFee+costs.financing+costs.fxCost;
 if(!finite(total)||!positive(control?.stop)||!positive(control?.target)||control.stop>=entry.bid||control.target<=paid)return fail('invalid-control-or-cost');
 const net=bid=>(bid-paid)*qty-total;
 const breakEven=paid+total/qty;
 // Fixed research hypotheses, not instructions: activate after net profit
 // reaches 5% of initial notional; compare retaining 50% / 75% of peak net.
 const activation=paid*qty*.05;
 if(!positive(activation)||!positive(breakEven))return fail('invalid-notional');
 const arms=Object.fromEntries([['control',null],['retain50',.5],['retain75',.75]].map(([name,retain])=>[name,{retain,initialStop:control.stop,stop:control.stop,target:control.target,status:'open',peakNet:net(entry.bid),worstNet:net(entry.bid),tightenCount:0}]));
 const deadline=entry.at+horizonMinutes*60000;
 let previous=entry.at,reason='missing-horizon-observation';
 for(const q of observations){
  if(Object.values(arms).every(a=>a.status==='closed'))break;
  if(!quote(q)||q.isin!==entry.isin||q.currency!==entry.currency||q.source!==entry.source||q.at<=previous||q.at-previous>90000){reason='invalid-or-gapped-product-evidence';break;}
  if(q.at>deadline+90000){reason='missing-horizon-observation';break;}
  previous=q.at;
  const value=net(q.bid);
  for(const a of Object.values(arms)){
   if(a.status!=='open')continue;
   a.peakNet=Math.max(a.peakNet,value);a.worstNet=Math.min(a.worstNet,value);
   // Evaluate the already-active virtual level before computing a new one.
   const exit=q.bid<=a.stop?'stop':q.bid>=a.target?'target':q.at>=deadline?'horizon':null;
   if(exit){Object.assign(a,{status:'closed',exitReason:exit,exitAt:q.at,exitObservedBid:q.bid,netAtObservedBid:value,giveback:a.peakNet-value});continue;}
   if(a.retain!==null&&a.peakNet>=activation){
    const candidate=breakEven+a.retain*a.peakNet/qty;
    if(candidate>a.stop&&candidate<q.bid){a.stop=candidate;a.tightenCount++;}
   }
  }
 }
 for(const a of Object.values(arms))if(a.status==='open')Object.assign(a,{status:'inconclusive',reason});
 return {available:true,mode:'offline-product-quote-research',realOrders:false,executionVerified:false,costsAssumed:true,currency:entry.currency,entryAt:entry.at,entryAsk:paid,quantity:qty,totalCost:total,breakEven,activation,pairedComplete:Object.values(arms).every(a=>a.status==='closed'),arms};
}
module.exports={pairedProductProfitReplay};
