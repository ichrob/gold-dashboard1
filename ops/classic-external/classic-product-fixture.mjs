// Synthetic offline-only original-shaped fixtures. NEVER a real provider
// observation, quote authorization, product list or deployment input.
import {createHash} from 'node:crypto';
const sha=s=>createHash('sha256').update(s).digest('hex');
export function productFixture(isin,at,firm=false){
  const conditions=Object.fromEntries(Object.entries({underlying:'XAU/USD',currency:'EUR',ratio:.1,
    type:'BEST Turbo-Optionsscheine (Open-End)',maturity:'Open End',ko:3000,strike:3000})
    .map(([k,value])=>[k,{value,source:'https://issuer.invalid/'+isin,at,reviewedAt:at,
      dateText:'09.12.2026',conditionVerified:true}]));
  const q={isin,productVerified:true,found:false,eligible:false,isExecutableQuote:false,degiroExecutable:false,
    tradeApproved:false,source:'Société Générale · offizielle Produktdaten',
    sourceUrl:'https://issuer.invalid/'+isin,currency:'EUR',checkedAt:at,leverage:36,
    leverageCalculation:{available:true,inputsFresh:true,inputs:{basisPriceUsd:4000,
      basisAt:at,usdEur:.9,ratio:.1,askEur:10,fxDataAt:at,fxEffectiveAt:at}},
    metadata:{status:1,direction:'LONG',underlyingType:'SPOT',underlying:'XAU/USD',issuerExchangeCode:'CBDE',
      currency:'EUR',ratio:.1,ko:3000,strike:3000,termsDated:true,termsDate:'09.12.2026'},conditions,
    secondaryQuote:{isin,bid:9.99,ask:10,price:10,bidAt:at,askAt:at,quoteAt:at,source:'comdirect · SG LiveTrading',
      venue:'LT Societe Generale',currency:'EUR',priceKind:'market-observation',isExecutableQuote:false,degiroExecutable:false,delayed:false}};
  if(!firm)return q;
  // Stub original exchange receipt with a distinct test-only response digest.
  // The product source contract does not create, request or submit an order.
  delete q.secondaryQuote;
  Object.assign(q,{found:true,eligible:true,marketOpen:true,isExecutableQuote:true,
    priceKind:'issuer-bid-ask',source:'Börse Stuttgart · synthetic firm quote',
    sourceUrl:'https://www.boerse-stuttgart.de/test-fixture/'+isin,
    venue:'XSTU',issuerVenue:'XSTU',direction:'LONG',bid:9.99,ask:10,price:10,ko:3000,
    bidAt:at,askAt:at,quoteAt:at,leverageAt:at,snapshotAt:at,
    tradingEndAt:'2026-12-09T21:00:00Z'});
  const ko=conditions.ko;
  q.venueAction={kind:'original-issuer-firm-pair-v1',action:'BID_ASK',state:'open',
    isin,issuerVenue:q.issuerVenue,source:q.source,sourceUrl:q.sourceUrl,direction:q.direction,
    currency:q.currency,bid:q.bid,ask:q.ask,bidAt:q.bidAt,askAt:q.askAt,quoteAt:q.quoteAt,
    ko:ko.value,koAt:ko.at,koDate:ko.dateText,koSource:ko.source,koReviewedAt:ko.reviewedAt,
    realOrders:false,originalSha256:sha(JSON.stringify({fixture:true,isin,at,bid:q.bid,ask:q.ask}))};
  return q;
}
export function listProduct(isin){
  return {isin,name:'Synthetic Gold BEST LONG',productDirection:'LONG',isinConfirmed:true};
}
