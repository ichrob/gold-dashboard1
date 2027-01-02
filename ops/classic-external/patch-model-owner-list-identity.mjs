// Exact-version offline patch for the existing Cloudflare source-state module.
// No network, settings, schedule, or provider actions. Keep the owner budget unchanged.
import {createHash} from "node:crypto";
const EXPECTED="96c58c089b85189b632fbc43de626ea4b07a462025e3ecd324dd90dc84d2ba25";
const anchor="export async function modelTermsResponse(db,read,refresh,now=Date.now(),observe=observeMembers){";
const helper="// A finished targeted detail run is NOT a new whole list. Only reuse one\n// independently hash-validated, complete earlier receipt of the identical\n// original owner list. No synthetic union, old-batch fallback, or new provider read.\n// Activation starts next Zurich trading date: don't spend/rebind today's exhausted\n// terms budget or interrupt the single authoritative writer.\nlet ownerListMemo=null;\nexport async function selectModelOwnerList(db,now){\n  const row=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();\n  const list=await checkedList(row,now);\n  if(!list)return null;\n  const latest={row,list,headReceipt:row.digest};\n  if(day.format(now)<'2026-12-15'||!list.settled)return latest;\n  const packet=JSON.parse(row.payload),original=packet.originalList;\n  if(ownerListMemo?.digest===row.digest&&now>=ownerListMemo.at&&now<ownerListMemo.until)\n    return ownerListMemo.selected;\n  const candidates=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 24').all();\n  const requested=new Set(packet.isins),eligible=[];\n  for(const candidate of candidates?.results??[]){\n    if(candidate.digest===row.digest)continue;\n    let p;try{p=JSON.parse(candidate.payload)}catch{continue}\n    if(p?.originalList?.batchId!==original.batchId||\n      p.originalList.uploadedAt!==original.uploadedAt||\n      !Array.isArray(p.isins)||p.isins.length<=requested.size||\n      Date.parse(p.receivedAt)>Date.parse(packet.receivedAt)||\n      [...requested].some(id=>!p.isins.includes(id)))continue;\n    const c=await checkedList(candidate,now);\n    if(c?.complete===true&&c.settled===true)eligible.push({row:candidate,list:c,headReceipt:row.digest});\n  }\n  // Pick a single original superset of all qualifying rows; never concatenate\n  // rows or choose between incomparable membership sets. Latest receipt wins ties.\n  const selected=eligible.find(c=>eligible.every(other=>other.list.ids.every(id=>c.list.ids.includes(id))))??latest;\n  const resolved=JSON.parse(selected.row.payload);\n  const until=Math.min(Date.parse(resolved.originalList.uploadedAt)+14*3600000,\n    Date.parse(resolved.receivedAt)+14*3600000);\n  if(until>now)ownerListMemo={digest:row.digest,at:now,until,selected};\n  return selected;\n}\n\n";
const oldFirst="  const row=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();\n  if(!row||!/^[a-f0-9]{64}$/.test(row.digest))return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};\n  const list=await checkedList(row,now);\n  if(!list)return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};";
const newFirst="  const selected=await selectModelOwnerList(db,now);\n  if(!selected)return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};\n  const {row,list,headReceipt}=selected;";
const oldLast="  const latest=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();\n  if(latest?.digest!==row.digest){\n    const current=await checkedList(latest,Date.now());\n    if(!current?.settled||current.key!==list.key)return {...base,status:'list-changed'};\n  }";
const newLast="  const latest=await selectModelOwnerList(db,Date.now());\n  if(!latest?.list?.settled||latest.list.key!==list.key)return {...base,status:'list-changed'};";
// The selected provenance receipt may be older than the actual latest row.
// Keep them separate throughout the existing atomic reservation and save.
// Both operations still compare the current head against the captured head.
const reserveSignature="export async function reserveLateCheck(db,read,row,list,now){";
const reserveNew="export async function reserveLateCheck(db,read,row,list,now,headReceipt=row.digest){";
const reservationOld="const reservation={key:list.key,receipt:row.digest,used:used+ids.length,attempted:[...attempted,...ids],claiming:true};";
const reservationNew="const reservation={key:list.key,receipt:row.digest,headReceipt,used:used+ids.length,attempted:[...attempted,...ids],claiming:true};";
const bindOld="const bind=(payload)=>[day.format(now),original.batchId,morning.at,payload,row.digest];";
const bindNew="const bind=(payload)=>[day.format(now),original.batchId,morning.at,payload,headReceipt];";
const callOld="await reserveLateCheck(db,read,row,list,now):null";
const callNew="await reserveLateCheck(db,read,row,list,now,headReceipt):null";
// A spent recovery may only continue on its original captured head. A legacy
// proof without headReceipt is tied to its own receipt, never an invalid value.
// Completed, verified terms may still be read on the same validated list key
// and provenance; that path never calls observe, reserves, or rebinds the proof.
const resumeOld="  if(morning.daily===3){\n    if(saved?.key===list.key&&saved?.receipt===row.digest&&saved?.terms&&\n       Object.keys(saved.terms).length&&Object.keys(saved.terms).every(id=>list.ids.includes(id)))return {terms:saved.terms};\n    if(saved?.key!==list.key||saved.receipt!==row.digest||!Number.isSafeInteger(saved.used)||";
const resumeNew="  if(morning.daily===3){\n    const savedHead=Object.hasOwn(saved??{},'headReceipt')?saved.headReceipt:saved?.receipt;\n    if(typeof savedHead!=='string'||!/^[a-f0-9]{64}$/.test(savedHead))return {reason:'morning-slot-used'};\n    if(saved?.key===list.key&&saved?.receipt===row.digest&&saved.claiming!==true&&saved?.terms&&\n       Object.keys(saved.terms).length&&Object.keys(saved.terms).every(id=>list.ids.includes(id)))return {terms:saved.terms};\n    if(savedHead!==headReceipt||saved?.key!==list.key||saved.receipt!==row.digest||!Number.isSafeInteger(saved.used)||";

export function patchModelOwnerList(source){
  if(typeof source!=="string"||createHash("sha256").update(source).digest("hex")!==EXPECTED)throw Error("live version changed; rebase and review required");
  for(const key of [anchor,oldFirst,oldLast,reserveSignature,reservationOld,bindOld,callOld,resumeOld])if(source.split(key).length!==2)throw Error("patch anchor mismatch");
  return source.replace(anchor,helper+anchor).replace(oldFirst,newFirst).replace(oldLast,newLast)
    .replace(reserveSignature,reserveNew).replace(reservationOld,reservationNew).replace(bindOld,bindNew).replace(callOld,callNew).replace(resumeOld,resumeNew);
}
export const expectedSourceSha=EXPECTED;


// The existing learning writer retains the selected source receipt as proof,
// but its unchanged SQL CAS must check the captured head. A later head change
// still fails closed; no rebind, extra lookup, or extra write. Historic proofs
// without a separate head retain the old exact-receipt behavior.
const LEARNING_EXPECTED="24ab3e5789f04e29dab89927fcdf5de0cdfabc7c3e5f08bec7195ad3ed7a5dd3";
const proofAnchor="const src=JSON.parse(row.payload||'null'),proof=src?.modelTermsRecovery;";
const proofNew=proofAnchor+"\n  const proofHead=Object.hasOwn(proof??{},'headReceipt')?proof.headReceipt:proof?.receipt;";
const gateOld="proof?.key!==p.key||!sha(proof.receipt)||!proof.terms";
const gateNew="proof?.key!==p.key||!sha(proof.receipt)||!sha(proofHead)||!proof.terms";
const pairBindOld=".bind(JSON.stringify(anchor),row.day,row.batch,row.payload,proof.receipt).run();";
const pairBindNew=".bind(JSON.stringify(anchor),row.day,row.batch,row.payload,proofHead).run();";
export function patchLearningPair(source){
  if(typeof source!=="string"||createHash("sha256").update(source).digest("hex")!==LEARNING_EXPECTED)throw Error("live learning version changed; rebase and review required");
  for(const key of [proofAnchor,gateOld,pairBindOld])if(source.split(key).length!==2)throw Error("learning patch anchor mismatch");
  return source.replace(proofAnchor,proofNew).replace(gateOld,gateNew).replace(pairBindOld,pairBindNew);
}
export const expectedLearningSourceSha=LEARNING_EXPECTED;
// Release both changed modules together or fail before deployment.
export function patchModelOwnerListBundle({modelTerms,learningPair}){
  return {modelTerms:patchModelOwnerList(modelTerms),learningPair:patchLearningPair(learningPair)};
}
