/* AURUM experimental paired spot/reaction analog comparison. Pure, bounded, no network or execution. */
import {createHash} from 'node:crypto';
import {VERSION,MIN,DAY,state,validateSession,validateRecord,summarizeNeighbors} from './aurum_shadow.mjs';
import {fitReaction,KEYS} from './aurum_reaction.mjs';
const REVISION="aurum-joint-v1", MAX_RECORDS=50000, MAX_NEIGHBORS=48;
const sha=x=>typeof x==="string"&&/^[0-9a-f]{64}$/.test(x);
const hash=x=>createHash("sha256").update(JSON.stringify(x),"utf8").digest("hex");
const stateDigest=(source,at,vector)=>hash(["aurum-spot-state-v1",source,at,vector]);
const spotRevisionDigest=raw=>hash(["aurum-spot-revision-v1",raw.slice(-61).map(b=>[b.instrument,b.source,b.openTime,b.availableAt,b.open,b.high,b.low,b.close])]);
const sourceSetDigest=specs=>hash(["aurum-factor-source-set-v1",KEYS.map(k=>[k,specs[k].instrument,specs[k].source,specs[k].unit])]);
const snapshotProjection=s=>[s.version,s.decisionAt,s.anchor,s.availability,KEYS.map(k=>[k,s.provenance[k].instrument,s.provenance[k].source,s.provenance[k].unit,s.provenance[k].contract??null,s.values[k]])];
const receiptDigest=r=>hash(["aurum-reaction-receipt-v1",r.version,r.decisionAt,r.recordedAt,r.stateSha,r.spotRevisionSha,
  r.factorSnapshotSha,r.fitHistorySha,r.sourceSetSha,r.protocolSha,r.modelSha,r.futuresContract,r.fingerprint]);
const bounded=v=>Array.isArray(v)&&v.length===3&&v.every(x=>typeof x==="number"&&Number.isFinite(x)&&Math.abs(x)<=1);
const blocked=reason=>({version:REVISION,status:reason,action:"WAIT",productionEligible:false});
function verifyReceipt(r,c,source,at,vector){
  if(!r||r.version!=="aurum-reaction-receipt-v1"||r.decisionAt!==at||
    !Number.isSafeInteger(r.recordedAt)||r.recordedAt<at||r.recordedAt>=at+MIN||
    ![r.stateSha,r.spotRevisionSha,r.factorSnapshotSha,r.fitHistorySha,r.receiptSha].every(sha)||
    r.sourceSetSha!==c.sourceSetSha||r.protocolSha!==c.protocolSha||r.modelSha!==c.modelSha||
    typeof r.futuresContract!=="string"||!r.futuresContract||r.futuresContract.length>80||
    !bounded(r.fingerprint)||r.stateSha!==stateDigest(source,at,vector)||r.receiptSha!==receiptDigest(r))
    throw Error("reaction receipt mismatch or unavailable");
}
// Build the receipt on the original observed window; recordedAt is supplied by the
// independently authenticated observation path, never inferred from bar time.
function makeReactionReceipt(raw,current,history,specs,c,recordedAt){
  validateSession(raw,c.source);
  const at=raw.at(-1).openTime+2*MIN,s=state(raw,raw.length-1);
  if(!s||current.decisionAt!==at||sourceSetDigest(specs)!==c.sourceSetSha||
    specs.gold.source!==c.source||!Number.isSafeInteger(recordedAt)||recordedAt<at||recordedAt>=at+MIN)
    throw Error("invalid aligned reaction input");
  // Confirm that the factor's gold movement is the identical spot history.
  const expected=[5,15,30].map(h=>(raw.at(-1).close/raw.at(-1-h).close-1)*10000);
  if(expected.some((v,i)=>Math.abs(v-current.values.gold[i])>1e-9))throw Error("gold movement disagreement");
  if(!Array.isArray(history)||history.length>365||history.some(x=>x?.provenance?.futures?.contract!==current.provenance.futures.contract))
    throw Error("mixed futures contract fit history");
  const fit=fitReaction(current,history,specs);
  if(fit.status!=="descriptive_observed_reaction"||!bounded(fit.fingerprint))throw Error("unavailable reaction fit");
  const r={version:"aurum-reaction-receipt-v1",decisionAt:at,recordedAt,stateSha:stateDigest(c.source,at,s.vector),
    spotRevisionSha:spotRevisionDigest(raw),factorSnapshotSha:hash(snapshotProjection(current)),
    fitHistorySha:hash([...history].sort((a,b)=>a.decisionAt-b.decisionAt).map(snapshotProjection)),
    sourceSetSha:c.sourceSetSha,protocolSha:c.protocolSha,modelSha:c.modelSha,
    futuresContract:current.provenance.futures.contract,fingerprint:fit.fingerprint};
  r.receiptSha=receiptDigest(r);verifyReceipt(r,c,c.source,at,s.vector);return r;
}
const dist=(a,b)=>Math.sqrt(a.reduce((s,x,i)=>s+(x-b[i])**2,0)/a.length);
const better=(a,b)=>a.d<b.d||a.d===b.d&&a.record.decisionAt<b.record.decisionAt;
function add(map,record,d){
  if(!Number.isFinite(d)||d>.35)return;
  const candidate={record,d},old=map.get(record.day);
  if(old){if(better(candidate,old))map.set(record.day,candidate);return;}
  if(map.size<MAX_NEIGHBORS){map.set(record.day,candidate);return;}
  let worst;
  for(const x of map.values())if(!worst||better(worst,x))worst=x;
  if(better(candidate,worst)){map.delete(worst.record.day);map.set(record.day,candidate);}
}
function ordered(map){return [...map.values()].sort((a,b)=>a.d-b.d||a.record.decisionAt-b.record.decisionAt).map(x=>x.record);}
async function compareJoint(raw,rows,current,c){
  try{
    if(!c||![c.sourceSetSha,c.protocolSha,c.modelSha].every(sha)||
      !Number.isSafeInteger(c.asOf)||!Number.isFinite(c.costBps)||c.costBps<0||c.costBps>100)
      return blocked("invalid_frozen_protocol");
    validateSession(raw,c.source);
    const at=raw.at(-1).openTime+2*MIN, s=state(raw,raw.length-1);
    if(!s||c.asOf<at||c.asOf>=at+MIN)return blocked("invalid_current_market");
    verifyReceipt(current,c,c.source,at,s.vector);
    if(current.spotRevisionSha!==spotRevisionDigest(raw))return blocked("current_spot_revision_mismatch");
    if(current.recordedAt>c.asOf)return blocked("current_reaction_not_observed");
    const baseline=new Map(),joint=new Map();
    let previous=-1,count=0,eligible=0,missing=0,otherContract=0;
    for await(const row of rows){
      if(++count>MAX_RECORDS)throw Error("stream budget");
      const record=row.record;
      validateRecord(record,c.source,c.costBps,at);
      if(record.decisionAt<=previous)throw Error("unordered or duplicate record");
      previous=record.decisionAt;
      // Missing factor evidence is not a zero feature and is excluded from BOTH arms.
      // Invalid non-null receipts fail closed, unlike an explicitly missing observation.
      if(row.reaction==null){missing++;continue;}
      verifyReceipt(row.reaction,c,c.source,record.decisionAt,record.vector);
      if(row.spotRevisionSha!==row.reaction.spotRevisionSha)throw Error("historical spot revision mismatch");
      if(record.day>=Math.floor(at/DAY))continue;
      if(row.reaction.futuresContract!==current.futuresContract){otherContract++;continue;}
      eligible++;
      const spotD=dist(record.vector,s.vector),reactionD=dist(row.reaction.fingerprint,current.fingerprint);
      // Fixed prior weights. Select from exactly the same eligible rows; no outcome-based tuning.
      add(baseline,record,spotD);
      add(joint,record,Math.sqrt(.75*spotD**2+.25*reactionD**2));
    }
    const b=ordered(baseline),j=ordered(joint);
    if(b.length<20||j.length<20)return {...blocked("insufficient_paired_analog_days"),eligible,missing,otherContract,baselineDays:b.length,jointDays:j.length};
    const result=arm=>summarizeNeighbors(s,arm,at,c.costBps);
    // Distinct neighbor populations of the two frozen alternatives. Future paired forecasts
    // must be scored on the same untouched dates; these are not performance claims.
    return {...blocked("experimental_joint_comparison_only"),decisionAt:at,eligible,missing,otherContract,
      baselineDays:b.length,jointDays:j.length,spotOnly:result(b),spotAndReaction:result(j),
      validated:false,method:{spotWeight:.75,reactionWeight:.25,maxDistance:.35}};
  }catch(e){return blocked("joint_input_or_provenance_invalid");}
}
export {compareJoint,makeReactionReceipt,stateDigest,spotRevisionDigest,sourceSetDigest,receiptDigest,REVISION};
