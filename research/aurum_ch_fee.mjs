// Private research. Source: https://www.degiro.ch/data/pdf/de/Preisverzeichnis.pdf
// 29 Oct 2026, pp. 4 and 7. The URL is mutable. An approved file SHA and
// its time of availability must come from the independent verifier.
// This covers only the EUR flat commissions and handling on two orders.
import {createHash} from 'node:crypto';
import {auditQuoteCost} from './aurum_product_cost.mjs';
const VERSION='aurum-ch-fee-20261029-v1';
const FROM=Date.parse('2026-10-29T00:00:00+01:00');
const SCHEDULE=Object.freeze({
  'SOCIETE_GENERALE_OTC':Object.freeze([500000,0]),
  'BNP_PARIBAS_OTC':Object.freeze([500000,0]),
  'FRANKFURT_CERTIFICATES':Object.freeze([3900000,1000000])
});
const sha=x=>createHash('sha256').update(x).digest('hex');
const digest=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x);
const time=x=>Number.isSafeInteger(x)&&x>=0;
function binding(scope,context,decisionAt){
  if(!scope||!context||!Object.hasOwn(SCHEDULE,scope.venue)||typeof scope.venue!=='string'||
    !['Basic','Active','Trader'].includes(scope.profile)||scope.country!=='CH'||
    scope.currency!=='EUR'||scope.instrument!=='GOLD_KO_CERTIFICATE'||
    !digest(scope.documentSha)||!digest(scope.venueProofSha)||!digest(scope.profileProofSha)||
    !digest(context.termsSha)||!time(scope.observedAt)||!time(decisionAt)||!time(scope.validUntil)||
    scope.observedAt>decisionAt||decisionAt<FROM||scope.validUntil<=decisionAt||
    scope.scheduleVerified!==true||scope.venueVerified!==true||scope.profileVerified!==true)
      throw Error('unsupported_or_unverified_CH_schedule');
  const [commission,handling]=SCHEDULE[scope.venue];
  const feeSha=sha(JSON.stringify([VERSION,FROM,scope.validUntil,scope.observedAt,scope.country,scope.profile,
    scope.venue,scope.instrument,scope.currency,context.isin,context.termsSha,context.quoteSource,
    scope.documentSha,scope.venueProofSha,scope.profileProofSha,commission,handling]));
  return {feeSha,perOrderMicroEUR:String(commission+handling)};
}
// A caller-supplied venue or an unsigned price alone can never produce a bound cost.
// The context, including feeSha, must be approved independently of the receipt.
function checkSwissCost(receipt,context,scope,quantity,asOf){
  const blocked={version:VERSION,status:'ch_cost_unverified',action:'WAIT',productionEligible:false,
    productReturnVerified:false,actualFillVerified:false,totalCostsVerified:false};
  try{
    const p=receipt.payload;
    const {feeSha,perOrderMicroEUR}=binding(scope,context,p.decisionAt);
    if(context.feeSha!==feeSha||p.feeValidFrom!==FROM||p.feeValidUntil!==scope.validUntil||
      p.buyFeeMicroEUR!==perOrderMicroEUR||p.sellFeeMicroEUR!==perOrderMicroEUR)return blocked;
    const audit=auditQuoteCost(receipt,context,quantity,asOf);
    if(audit.status!=='authenticated_instantaneous_quote_cost_research_only')return blocked;
    return {...blocked,status:'signed_flat_fee_and_quote_research_only',venue:scope.venue,
      perOrderMicroEUR,spreadMicroEUR:audit.spreadMicroEUR,bothOrdersMicroEUR:audit.publishedFlatFeesMicroEUR,
      spreadPlusFlatFeesMicroEUR:audit.hypotheticalImmediateRoundTripMicroEUR,receiptSha:audit.receiptSha,
      taxMicroEUR:null,conversionMicroEUR:null,slippageMicroEUR:null,financingMicroEUR:null};
  }catch{return blocked}
}
export {binding,checkSwissCost};
