import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {receiptBytes,VERSION} from './aurum_product_cost.mjs';
import {binding,checkSwissCost} from './aurum_ch_fee.mjs';
// Test-only signing context. No product, document or account verification.
const time=Date.parse('2026-12-11T10:00Z'),from=Date.parse('2026-10-28T23:00Z');
const sha=x=>createHash('sha256').update(x).digest('hex');
const pair=generateKeyPairSync('rsa',{modulusLength:2048});
function build(venue,fee){
 const scope={country:'CH',currency:'EUR',profile:'Basic',venue,instrument:'GOLD_KO_CERTIFICATE',
   documentSha:sha('fixture'),profileProofSha:sha('profile'),venueProofSha:sha('venue'),observedAt:time-10000,
   validUntil:time+60000,profileVerified:true,venueVerified:true,scheduleVerified:true};
 const ids={protocolSha:sha('protocol'),acceptanceSha:sha('test only'),termsSha:sha('terms'),quoteSource:'FIXTURE',
   spotSource:'TEST',isin:'DE0000000009',direction:'LONG'};
 const b=binding(scope,ids,time);ids.feeSha=b.feeSha;
 const c={...ids,independentAcceptanceVerified:true,witnessPublicKey:pair.publicKey.export({format:'pem',type:'spki'}).toString(),
   witnessKeySha:sha(pair.publicKey.export({format:'der',type:'spki'}))};
 const p={...ids,version:VERSION,currency:'EUR',underlying:'XAU/USD',contractState:'OPEN',
   termsAt:time-20000,expiryAt:null,ratioMicros:'10000',koMicroUSD:'1900000000',spotMicroUSD:'2000000000',
   spotAt:time-500,quoteAt:time-400,observedAt:time-200,decisionAt:time,bidMicroEUR:'9500000',askMicroEUR:'10000000',
   feeValidFrom:from,feeValidUntil:scope.validUntil,buyFeeMicroEUR:fee,sellFeeMicroEUR:fee,
   synthetic:false,proxy:false,renderUsed:false};
 const bytes=receiptBytes(p,c);
 const r={payload:p,payloadSha:sha(bytes),signature:sign('RSA-SHA256',bytes,pair.privateKey).toString('base64')};
 return (change={},ctx={},at=time)=>checkSwissCost(r,{...c,...ctx},{...scope,...change},2,at);
}
for(const [venue,fee] of [['SOCIETE_GENERALE_OTC','500000'],['BNP_PARIBAS_OTC','500000'],['FRANKFURT_CERTIFICATES','4900000']]){
 test(venue+' includes handling once per side where applicable',()=>{
   const x=build(venue,fee)();
   assert.equal(x.bothOrdersMicroEUR,String(2*Number(fee)));
   assert.equal(x.spreadPlusFlatFeesMicroEUR,String(1000000+2*Number(fee)));
   assert.equal(x.action,'WAIT');assert.equal(x.totalCostsVerified,false);assert.equal(x.productionEligible,false);
   assert.equal(build(venue,'1000000')().status,'ch_cost_unverified');
 });
}
test('wrong venue or schedule, stale or missing evidence never promote a signed quote',()=>{
 const run=build('SOCIETE_GENERALE_OTC','500000');
 for(const change of [{profile:'Custody'},{profile:'Trader'},{venue:'BNP_PARIBAS_OTC'},{venue:'SWISS_DOTS'},
   {venue:'__proto__'},{currency:'CHF'},{country:'DE'},{documentSha:sha('replacement')},
   {profileVerified:false},{scheduleVerified:false},{venueVerified:false},{validUntil:time},
   {observedAt:time+1},{instrument:'FACTOR'}])
   assert.equal(run(change).status,'ch_cost_unverified');
 assert.equal(run({},{independentAcceptanceVerified:false}).status,'ch_cost_unverified');
 assert.equal(run({},{},time+60001).status,'ch_cost_unverified');
});
