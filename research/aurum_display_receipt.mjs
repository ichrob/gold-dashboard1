/* Offline, read-only AURUM display contract. No HTTP, Render fallback, broker or account access. */
import {createHash, createPublicKey, verify} from 'node:crypto';
import {MIN,HORIZONS} from './aurum_shadow.mjs';
const VERSION="aurum-display-receipt-v1",MAX_BYTES=12000,MAX_LIFETIME=120000;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const hash=x=>createHash("sha256").update(x).digest("hex");
const fields=["version","status","instrument","source","decisionAt","lastClosedAt","sourceObservedAt",
  "issuedAt","expiresAt","modelSha","protocolSha","sourceSetSha","inputSha","externalAcceptanceSha",
  "paths","distinctDays","synthetic","proxy","productionEligible","action","calibrated","renderUsed"];
const pathFields=["minutes","upFraction","p10Bps","medianBps","p90Bps"];
const sameKeys=(o,keys)=>o&&typeof o==="object"&&!Array.isArray(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
const safe=x=>Number.isSafeInteger(x)&&x>=0;
const finite=x=>typeof x==="number"&&Number.isFinite(x);
const unavailable=reason=>({version:VERSION,status:"unavailable",reason,action:"WAIT",productionEligible:false,paths:null});
function checkPayload(p){
  if(!sameKeys(p,fields)||p.version!==VERSION||p.status!=="observed_shadow_only"||
    p.instrument!=="XAU/USD"||typeof p.source!=="string"||!/^[a-zA-Z0-9_.-]{1,80}$/.test(p.source)||
    ![p.decisionAt,p.lastClosedAt,p.sourceObservedAt,p.issuedAt,p.expiresAt].every(safe)||
    p.decisionAt%MIN||p.lastClosedAt!==p.decisionAt-MIN||p.sourceObservedAt<p.lastClosedAt||
    p.sourceObservedAt>p.decisionAt||p.issuedAt<p.decisionAt||p.issuedAt>=p.decisionAt+MIN||
    p.expiresAt<=p.issuedAt||p.expiresAt>p.decisionAt+MAX_LIFETIME||
    ![p.modelSha,p.protocolSha,p.sourceSetSha,p.inputSha,p.externalAcceptanceSha].every(sha)||
    p.synthetic!==false||p.proxy!==false||p.renderUsed!==false||p.productionEligible!==false||
    p.action!=="WAIT"||p.calibrated!==false||!Number.isSafeInteger(p.distinctDays)||p.distinctDays<20||p.distinctDays>48||
    !Array.isArray(p.paths)||p.paths.length!==HORIZONS.length)
    throw Error("invalid shadow schema, clock or admission");
  for(const [i,path] of p.paths.entries()){
    if(!sameKeys(path,pathFields)||path.minutes!==HORIZONS[i]||!finite(path.upFraction)||
      path.upFraction<0||path.upFraction>1||![path.p10Bps,path.medianBps,path.p90Bps].every(finite)||
      path.p10Bps>path.medianBps||path.medianBps>path.p90Bps)throw Error("invalid research path");
  }
}
// Canonical bytes of the entire allowed projection, no arbitrary metadata/URL.
function canonicalPayload(p){
  checkPayload(p);
  return Buffer.from(JSON.stringify(fields.map(k=>k==="paths"?p.paths.map(q=>pathFields.map(f=>q[f])):p[k])),"utf8");
}
function trustedKey(c){
  if(!c||c.independentAcceptanceVerified!==true||
    ![c.modelSha,c.protocolSha,c.sourceSetSha,c.externalAcceptanceSha,c.publicKeySha].every(sha)||
    typeof c.source!=="string"||!c.source||typeof c.publicKey!=="string"||c.publicKey.length>8192)
    throw Error("independent externally accepted source/runtime required");
  const key=createPublicKey(c.publicKey);
  if(key.asymmetricKeyType!=="rsa"||!Number.isSafeInteger(key.asymmetricKeyDetails?.modulusLength)||key.asymmetricKeyDetails.modulusLength<2048||
    hash(key.export({type:"spki",format:"der"}))!==c.publicKeySha)throw Error("pinned research signing identity required");
  return key;
}
/**
 * Verify only a bounded, externally issued immutable receipt. A signature
 * authenticates bytes, not market truth; independent source, holdout, shadow
 * and free-runtime acceptance MUST already exist outside this module.
 */
function readDisplay(receipt,config,now){
  try{
    if(!safe(now)||!sameKeys(receipt,["payload","payloadSha","signature"])||
      !sha(receipt.payloadSha)||typeof receipt.signature!=="string"||!/^[A-Za-z0-9+/]+={0,2}$/.test(receipt.signature)||
      receipt.signature.length>1024)return unavailable("invalid_receipt");
    const key=trustedKey(config),p=receipt.payload,bytes=canonicalPayload(p);
    if(bytes.length>MAX_BYTES||hash(bytes)!==receipt.payloadSha)return unavailable("receipt_digest_mismatch");
    for(const k of ["modelSha","protocolSha","sourceSetSha","externalAcceptanceSha","source"])
      if(p[k]!==config[k])return unavailable("unexpected_source_or_protocol");
    if(!verify("RSA-SHA256",bytes,key,Buffer.from(receipt.signature,"base64")))
      return unavailable("invalid_signature");
    if(now<p.issuedAt)return unavailable("future_issued_receipt");
    if(now>=p.expiresAt)return unavailable("stale_receipt");
    return {version:VERSION,status:"authenticated_uncalibrated_research_preview",reason:"shadow_only_not_a_trade",
      action:"WAIT",productionEligible:false,calibrated:false,source:p.source,decisionAt:p.decisionAt,
      sourceObservedAt:p.sourceObservedAt,issuedAt:p.issuedAt,expiresAt:p.expiresAt,
      distinctDays:p.distinctDays,paths:p.paths.map(q=>({...q})),payloadSha:receipt.payloadSha};
  }catch(e){return unavailable("external_acceptance_or_schema_missing");}
}
export {VERSION,canonicalPayload,readDisplay};
