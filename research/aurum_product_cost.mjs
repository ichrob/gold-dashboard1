/* Pure AURUM paper-research cost evidence, not a broker or trade decision.
 * A witness signature authenticates receipt bytes, not market truth or fill.
 * No network, accounts, writer, order, provider calls or Render fallback.
 */
import {createHash,createPublicKey,verify} from 'node:crypto';
const VERSION="aurum-product-cost-v1",MAX_AGE=60000,MAX_TERM_AGE=86400000;
const fields=["version","protocolSha","acceptanceSha","quoteSource","termsSha","feeSha","spotSource",
 "isin","currency","underlying","direction","contractState","termsAt","expiryAt","ratioMicros","koMicroUSD",
 "spotMicroUSD","spotAt","quoteAt","observedAt","decisionAt","bidMicroEUR","askMicroEUR",
 "feeValidFrom","feeValidUntil","buyFeeMicroEUR","sellFeeMicroEUR","synthetic","proxy","renderUsed"];
const hash=b=>createHash("sha256").update(b).digest("hex");
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const t=x=>Number.isSafeInteger(x)&&x>=0;
const same=(o,k)=>o&&typeof o==="object"&&!Array.isArray(o)&&Object.keys(o).length===k.length&&k.every(x=>Object.hasOwn(o,x));
const source=x=>typeof x==="string"&&/^[A-Za-z0-9_.-]{1,80}$/.test(x);
const digits=x=>typeof x==="string"&&/^(0|[1-9][0-9]{0,14})$/.test(x);
const positive=x=>digits(x)&&BigInt(x)>0n;
function validISIN(x){
 if(typeof x!=="string"||!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(x))return false;
 const d=x.replace(/[A-Z]/g,c=>String(c.charCodeAt(0)-55));
 let sum=0;
 for(let i=d.length-1,j=0;i>=0;i--,j++){const v=Number(d[i])*(j%2?2:1);sum+=Math.floor(v/10)+v%10;}
 return sum%10===0;
}
const blocked=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false,productReturnVerified:false});
function receiptBytes(p,c){
 if(!c||c.independentAcceptanceVerified!==true||![c.protocolSha,c.acceptanceSha,c.termsSha,c.feeSha,c.witnessKeySha].every(sha)||
  !source(c.quoteSource)||!source(c.spotSource)||!same(p,fields)||p.version!==VERSION||
  ["protocolSha","acceptanceSha","quoteSource","termsSha","feeSha","spotSource","isin","direction"].some(k=>p[k]!==c[k])||
  p.synthetic!==false||p.proxy!==false||p.renderUsed!==false||
  !validISIN(p.isin)||
  p.currency!=="EUR"||p.underlying!=="XAU/USD"||!["LONG","SHORT"].includes(p.direction)||p.contractState!=="OPEN"||
  ![p.termsAt,p.spotAt,p.quoteAt,p.observedAt,p.decisionAt,p.feeValidFrom,p.feeValidUntil].every(t)||
  !(p.expiryAt===null||t(p.expiryAt)&&p.expiryAt>p.decisionAt)||
  p.termsAt>p.quoteAt||p.decisionAt-p.termsAt>MAX_TERM_AGE||
  p.quoteAt>p.observedAt||p.observedAt>p.decisionAt||p.spotAt>p.observedAt||
  p.decisionAt-p.quoteAt>MAX_AGE||p.decisionAt-p.spotAt>MAX_AGE||Math.abs(p.spotAt-p.quoteAt)>MAX_AGE||
  !(p.feeValidFrom<=p.decisionAt&&p.decisionAt<p.feeValidUntil)||
  ![p.ratioMicros,p.koMicroUSD,p.spotMicroUSD,p.bidMicroEUR,p.askMicroEUR].every(positive)||
  ![p.buyFeeMicroEUR,p.sellFeeMicroEUR].every(digits))throw Error("invalid product, source, time or cost evidence");
 const ko=BigInt(p.koMicroUSD),spot=BigInt(p.spotMicroUSD),bid=BigInt(p.bidMicroEUR),ask=BigInt(p.askMicroEUR);
 if(bid>ask||p.direction==="LONG"&&ko>=spot||p.direction==="SHORT"&&ko<=spot)throw Error("invalid spread or KO direction");
 return Buffer.from(JSON.stringify(fields.map(k=>p[k])),"utf8");
}
function authenticated(r,c){
 if(!same(r,["payload","payloadSha","signature"])||!sha(r.payloadSha)||typeof r.signature!=="string"||
  r.signature.length>1024||!/^[A-Za-z0-9+/]+={0,2}$/.test(r.signature)||typeof c.witnessPublicKey!=="string"||c.witnessPublicKey.length>8192)
  throw Error("invalid receipt encoding");
 const bytes=receiptBytes(r.payload,c),key=createPublicKey(c.witnessPublicKey);
 if(bytes.length>8000||hash(bytes)!==r.payloadSha||key.asymmetricKeyType!=="rsa"||
  !Number.isSafeInteger(key.asymmetricKeyDetails?.modulusLength)||key.asymmetricKeyDetails.modulusLength<2048||
  hash(key.export({type:"spki",format:"der"}))!==c.witnessKeySha||
  !verify("RSA-SHA256",bytes,key,Buffer.from(r.signature,"base64")))throw Error("invalid witness signature");
}
// Intentionally only instantaneous quote/spread and explicitly published flat
// fees (no fill, future exit, fee estimate, FX conversion or account balance).
// Quantity is a predeclared hypothetical integer, never selected by this code.
function auditQuoteCost(receipt,c,quantity,asOf){
 try{
  authenticated(receipt,c);
  const p=receipt.payload;
  if(!t(asOf)||asOf<p.decisionAt||asOf-p.decisionAt>MAX_AGE||
   !Number.isSafeInteger(quantity)||quantity<1||quantity>1000000)throw Error("invalid research clock or quantity");
  const q=BigInt(quantity),bid=BigInt(p.bidMicroEUR),ask=BigInt(p.askMicroEUR);
  const principal=q*ask,spread=q*(ask-bid),fees=BigInt(p.buyFeeMicroEUR)+BigInt(p.sellFeeMicroEUR);
  const cost=spread+fees;
  return {...blocked("authenticated_instantaneous_quote_cost_research_only"),isin:p.isin,decisionAt:p.decisionAt,
   quoteAt:p.quoteAt,spotAt:p.spotAt,observedAt:p.observedAt,source:p.quoteSource,receiptSha:receipt.payloadSha,quantity,
   spreadMicroEUR:spread.toString(),publishedFlatFeesMicroEUR:fees.toString(),hypotheticalImmediateRoundTripMicroEUR:cost.toString(),
   entryAskNotionalMicroEUR:principal.toString(),
   // Exact rational basis points; consumer must not silently round or assume a fill.
   costBps:{numerator:(cost*10000n).toString(),denominator:principal.toString()},
   modelSlippageMicroEUR:null,actualFillVerified:false,actualRoundTripVerified:false,
   marketTruthEstablished:false,realizedReturnMicroEUR:null};
 }catch(e){return blocked("product_cost_receipt_or_time_invalid");}
}
export {VERSION,receiptBytes,auditQuoteCost};
