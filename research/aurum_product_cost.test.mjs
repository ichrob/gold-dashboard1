import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,receiptBytes,auditQuoteCost} from './aurum_product_cost.mjs';
let n=0;
const check=(v,m)=>{assert.ok(v,m);n++;};
const hash=b=>createHash('sha256').update(b).digest('hex');
const pair=generateKeyPairSync('rsa',{modulusLength:2048});
const ids={protocolSha:'1'.repeat(64),acceptanceSha:'2'.repeat(64),termsSha:'3'.repeat(64),feeSha:'4'.repeat(64),
 quoteSource:'TEST_ONLY',spotSource:'TEST_SPOT',isin:'DE0000000009',direction:'LONG'};
const t=Date.UTC(2026,0,2,12);
const c={...ids,independentAcceptanceVerified:true,witnessPublicKey:pair.publicKey.export({type:'spki',format:'pem'}).toString(),
 witnessKeySha:hash(pair.publicKey.export({type:'spki',format:'der'}))};
const p={version:VERSION,...ids,currency:'EUR',underlying:'XAU/USD',contractState:'OPEN',
 termsAt:t-100000,expiryAt:null,ratioMicros:'10000',koMicroUSD:'1900000000',spotMicroUSD:'2000000000',
 spotAt:t-1000,quoteAt:t-500,observedAt:t-200,decisionAt:t,bidMicroEUR:'9500000',askMicroEUR:'10000000',
 feeValidFrom:t-86400000,feeValidUntil:t+86400000,buyFeeMicroEUR:'1000000',sellFeeMicroEUR:'1000000',
 synthetic:false,proxy:false,renderUsed:false};
function wrap(x,conf=c){const b=receiptBytes(x,conf);return {payload:x,payloadSha:hash(b),signature:sign('RSA-SHA256',b,pair.privateKey).toString('base64')};}
// Synthetic quote fixture with ephemeral test witness. No actual issuer/fee/market proof.
const receipt=wrap(p),run=(r=receipt,conf=c,q=51,at=t)=>auditQuoteCost(r,conf,q,at);
const r=run();
check(r.status==='authenticated_instantaneous_quote_cost_research_only'&&r.action==='WAIT'&&!r.productionEligible,'paper only');
check(r.spreadMicroEUR==='25500000'&&r.publishedFlatFeesMicroEUR==='2000000','exact nominal spread and fee');
check(r.hypotheticalImmediateRoundTripMicroEUR==='27500000'&&r.entryAskNotionalMicroEUR==='510000000','exact integer cost');
check(r.costBps.numerator==='275000000000'&&r.costBps.denominator==='510000000','exact rational');
check(r.modelSlippageMicroEUR===null&&!r.actualFillVerified&&!r.actualRoundTripVerified&&!r.productReturnVerified&&r.realizedReturnMicroEUR===null,'no invented actual fill');
const reject=(x=receipt,conf=c,q=51,at=t)=>check(run(x,conf,q,at).status==='product_cost_receipt_or_time_invalid','invalid receipt rejected');
reject({...receipt,signature:'AAAA'});reject({...receipt,payloadSha:'0'.repeat(64)});
reject({...receipt,payload:{...p,bidMicroEUR:'9900000'}});
reject(receipt,{...c,independentAcceptanceVerified:false});reject(receipt,{...c,isin:'DE0000000002'});
reject(receipt,{...c,witnessKeySha:'0'.repeat(64)});reject(receipt,c,0);reject(receipt,c,1.5);reject(receipt,c,51,t+60001);
reject(receipt,c,51,t-1);
for(const change of [{spotAt:t-60001},{quoteAt:t-60001},{quoteAt:t+1},{termsAt:t-86400001},
 {expiryAt:t},{currency:'USD'},{underlying:'GCG7'},{contractState:'KNOCKED_OUT'},{koMicroUSD:'2000000000'},
 {bidMicroEUR:'10000001'},{askMicroEUR:'0'},{buyFeeMicroEUR:'-1'},{sellFeeMicroEUR:'1.5'},
 {feeValidUntil:t},{ratioMicros:'0'},{synthetic:true},{proxy:true},{renderUsed:true},{isin:'DE0000000000'},{direction:'SHORT'}]){
 let invalid=false;try{wrap({...p,...change})}catch(e){invalid=true}check(invalid,'invalid quote schema rejected');
}
const short={...p,direction:'SHORT',koMicroUSD:'2100000000'},sc={...c,direction:'SHORT'};
check(run(wrap(short,sc),sc).status===r.status,'correctly directed short receipt');
check(JSON.stringify(run())===JSON.stringify(r),'deterministic');
console.log('AURUM product cost assertions passed: '+n);
