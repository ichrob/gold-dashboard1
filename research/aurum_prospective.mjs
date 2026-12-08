/* Prospective paired forecast receipt and strictly post-issuance target.
 * Pure research verifier. No network, key creation, order, account, DB or Render access.
 * Signature authenticates an accepted external witness, not source truth or trusted time by itself.
 */
import {createHash,createPublicKey,verify} from 'node:crypto';
import {MIN,HORIZONS,validateSession} from './aurum_shadow.mjs';
const VERSION="aurum-prospective-v1", MAX_BYTES=64000, MAX_SIGNATURE=1024;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const t=x=>Number.isSafeInteger(x)&&x>=0;
const finite=x=>typeof x==="number"&&Number.isFinite(x);
const same=(o,k)=>o&&typeof o==="object"&&!Array.isArray(o)&&Object.keys(o).length===k.length&&k.every(x=>Object.hasOwn(o,x));
const hash=x=>createHash("sha256").update(x).digest("hex");
const fail=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false});
const forecastFields=["version","protocolSha","modelSha","sourceSetSha","source","decisionAt","issuedAt","inputSha","factorSha","spot","joint","synthetic","proxy","renderUsed","productionEligible","action"];
const observationFields=["version","protocolSha","source","forecastSha","recordedAt","bars","synthetic","proxy","renderUsed"];
const pathFields=["minutes","upFraction","medianBps","p10Bps","p90Bps"];
const barFields=["instrument","source","openTime","availableAt","open","high","low","close","isOpen"];
function common(p,c){
 if(p.version!==VERSION||p.protocolSha!==c.protocolSha||p.source!==c.source||
 p.synthetic!==false||p.proxy!==false||p.renderUsed!==false)throw Error("source/protocol or research admission mismatch");
}
function config(c){
 if(!c||typeof c.source!=="string"||!/^[A-Za-z0-9_.-]{1,80}$/.test(c.source)||
 ![c.protocolSha,c.modelSha,c.sourceSetSha,c.forecastKeySha,c.observerKeySha,c.acceptanceSha].every(sha)||
 c.forecastKeySha===c.observerKeySha||c.independentAcceptanceVerified!==true)
 throw Error("independent source, rights, runtime and witness acceptance required");
}
function checkPath(paths){
 if(!Array.isArray(paths)||paths.length!==HORIZONS.length)throw Error("all horizons required");
 for(let i=0;i<HORIZONS.length;i++){
  const p=paths[i];
  if(!same(p,pathFields)||p.minutes!==HORIZONS[i]||!finite(p.upFraction)||p.upFraction<0||p.upFraction>1||
   ![p.medianBps,p.p10Bps,p.p90Bps].every(finite)||p.p10Bps>p.medianBps||p.medianBps>p.p90Bps)throw Error("invalid probability or interval");
 }
}
function forecastBytes(p,c){
 config(c);
 if(!same(p,forecastFields))throw Error("invalid forecast schema");
 common(p,c);
 if(p.modelSha!==c.modelSha||p.sourceSetSha!==c.sourceSetSha||![p.inputSha,p.factorSha].every(sha)||
 !t(p.decisionAt)||p.decisionAt%MIN||!t(p.issuedAt)||p.issuedAt<p.decisionAt||p.issuedAt>=p.decisionAt+MIN||
 p.productionEligible!==false||p.action!=="WAIT")throw Error("invalid original forecast clock or provenance");
 checkPath(p.spot);checkPath(p.joint);
 return Buffer.from(JSON.stringify(forecastFields.map(k=>k==="spot"||k==="joint"?p[k].map(x=>pathFields.map(f=>x[f])):p[k])),"utf8");
}
function observationBytes(p,c){
 config(c);if(!same(p,observationFields))throw Error("invalid observation schema");
 common(p,c);
 if(!sha(p.forecastSha)||!t(p.recordedAt)||!Array.isArray(p.bars)||p.bars.length!==300||
 p.bars.some(b=>!same(b,barFields)))throw Error("exact bounded future window required");
 validateSession(p.bars,c.source);
 return Buffer.from(JSON.stringify(observationFields.map(k=>k==="bars"?p.bars.map(b=>barFields.map(f=>b[f])):p[k])),"utf8");
}
function authenticated(receipt,bytes,pem,pinnedSha){
 if(!same(receipt,["payload","payloadSha","signature"])||!sha(receipt.payloadSha)||
 typeof receipt.signature!=="string"||receipt.signature.length>MAX_SIGNATURE||!/^[A-Za-z0-9+/]+={0,2}$/.test(receipt.signature)||
 typeof pem!=="string"||pem.length>8192||bytes.length>MAX_BYTES||hash(bytes)!==receipt.payloadSha)throw Error("invalid receipt encoding or digest");
 const key=createPublicKey(pem);
 if(key.asymmetricKeyType!=="rsa"||key.asymmetricKeyDetails?.modulusLength<2048||
 hash(key.export({type:"spki",format:"der"}))!==pinnedSha||
 !verify("RSA-SHA256",bytes,key,Buffer.from(receipt.signature,"base64")))throw Error("independent witness signature mismatch");
}
function evaluateProspective(forecast,observation,c,asOf){
 try{
  config(c);
  const f=forecast?.payload,o=observation?.payload;
  authenticated(forecast,forecastBytes(f,c),c.forecastPublicKey,c.forecastKeySha);
  authenticated(observation,observationBytes(o,c),c.observerPublicKey,c.observerKeySha);
  if(o.forecastSha!==forecast.payloadSha||!t(asOf)||o.recordedAt>asOf)throw Error("unbound or future observation");
  // Always start at the first full minute strictly AFTER publication.
  // No prior anchor close, already elapsed price movement or synthetic fill.
  const start=f.decisionAt+MIN,end=start+300*MIN;
  if(start<=f.issuedAt||o.bars[0].openTime!==start||
     o.bars.at(-1).openTime!==end-MIN||o.bars.some(b=>b.availableAt>o.recordedAt)||
     o.recordedAt<end||o.recordedAt>end+2*MIN)throw Error("post-publication original outcome window invalid");
  const base=o.bars[0].open;
  const paths=HORIZONS.map((h,i)=>{
   const target=o.bars[h-1],ret=(target.close/base-1)*10000,up=Number(ret>0);
   if(!finite(ret))throw Error("invalid target");
   const metric=p=>({brier:(p.upFraction-up)**2,absoluteErrorBps:Math.abs(p.medianBps-ret),
      covered:ret>=p.p10Bps&&ret<=p.p90Bps,widthBps:p.p90Bps-p.p10Bps});
   return {minutes:h,returnBps:ret,closeAt:target.openTime+MIN,observedAt:target.availableAt,
      spot:metric(f.spot[i]),joint:metric(f.joint[i]),halfBrier:.25,noChangeErrorBps:Math.abs(ret)};
  });
  return {...fail("paired_prospective_research_only"),protocolSha:c.protocolSha,modelSha:c.modelSha,sourceSetSha:c.sourceSetSha,
    acceptanceSha:c.acceptanceSha,source:c.source,decisionAt:f.decisionAt,issuedAt:f.issuedAt,startAt:start,
    forecastSha:forecast.payloadSha,observationSha:observation.payloadSha,recordedAt:o.recordedAt,paths,
    observedWindow:true,calibrated:false,productReturnsVerified:false,validated:false};
 }catch(e){return fail("prospective_source_receipt_or_time_invalid");}
}
export {VERSION,forecastBytes,observationBytes,evaluateProspective};
