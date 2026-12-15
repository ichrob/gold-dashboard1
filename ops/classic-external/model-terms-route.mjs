// Private, bounded provenance reader. No product price promises, financial
// state, public URL, new schedule, direct Render call or broker access.
import {memberIds,observeMembers,auditItems,staticAudit} from './research-input.mjs';
const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'});
// Share the unused third morning-research attempt with the existing paper
// writer. Reserve it atomically only after a newer independent audit agrees.
export async function reserveLateCheck(db,read,row,list,now,headReceipt=row.digest){
  const packet=JSON.parse(row.payload),original=packet.originalList;
  const morning=await db.prepare("SELECT at,payload,daily FROM bob_classic_morning_research_v1 WHERE id=1 AND day=? AND batch=? AND daily IN (2,3) AND attempts=2 AND state='no-eligible-model'").bind(day.format(now),original.batchId).first();
  if(!morning||!Number.isSafeInteger(morning.at)||now-morning.at<3600000)return {reason:'morning-slot-unavailable'};
  const previous=JSON.parse(morning.payload);
  const saved=previous?.modelTermsRecovery;
  let used=0,attempted=[];
  if(morning.daily===3){
    const savedHead=Object.hasOwn(saved??{},'headReceipt')?saved.headReceipt:saved?.receipt;
    if(typeof savedHead!=='string'||!/^[a-f0-9]{64}$/.test(savedHead))return {reason:'morning-slot-used'};
    if(saved?.key===list.key&&saved?.receipt===row.digest&&saved.claiming!==true&&saved?.terms&&
       Object.keys(saved.terms).length&&Object.keys(saved.terms).every(id=>list.ids.includes(id)))return {terms:saved.terms};
    if(savedHead!==headReceipt||saved?.key!==list.key||saved.receipt!==row.digest||!Number.isSafeInteger(saved.used)||
       saved.used<1||saved.used>=list.ids.length||!Array.isArray(saved.attempted)||saved.attempted.length>saved.used||
       saved.attempted.some(id=>!list.ids.includes(id))||saved.claiming===true)return {reason:'morning-slot-used'};
    used=saved.used;attempted=saved.attempted;
  }
  if(previous.listReferenceAt!==original.uploadedAt||previous.scope!=='handset-membership-model-only'||previous.realOrders!==false||
     previous.executable!==false||!previous.items?.some(i=>i.state==='issuer-terms-unconfirmed')||
     previous.items.some(i=>i.state==='missing-current-gold-or-fx'))return {reason:'morning-record-ineligible'};
  const cache=new Map();
  const cachedRead=async(name,key)=>{
    if(!cache.has(key))cache.set(key,await read(name,key));
    return cache.get(key);
  };
  const audit=await auditItems(cachedRead,original.uploadedAt,now);
  const ids=audit.filter(item=>{
    if(!list.ids.includes(item.isin)||attempted.includes(item.isin)||item.issuerVenue==='Swiss DOTS (CHF)'||
       !previous.items.some(i=>i.isin===item.isin&&i.state==='issuer-terms-unconfirmed'))return false;
    const f=item.fieldRecovery,issuer=f?.observations?.issuer?.value,ratio=f?.observations?.ratio?.value;
    if(!['BNP Paribas','Société Générale'].includes(issuer)||!(ratio>0)||
       !(Date.parse(f.checkedAt)>morning.at)||!staticAudit(item,item.isin,issuer,item.direction,ratio,now))return false;
    if(issuer==='Société Générale')return true;
    const today=day.format(now).split('-').reverse().join('.');
    return ['ko','strike'].every(k=>{const v=item.timeEvidence?.terms?.[k];return v?.sourceField==='dated-terms-row'&&
      v.conditionVerified===true&&!v.conflict&&v.dateText===today&&v.sourceTimeRaw===today&&v.value>0;});
  }).map(i=>i.isin).slice(0,list.ids.length-used);
  if(!ids.length)return {reason:audit.length?'no-new-contract-proof':'current-audit-unavailable'};
  const reservation={key:list.key,receipt:row.digest,headReceipt,used:used+ids.length,attempted:[...attempted,...ids],claiming:true};
  const locked=JSON.stringify({...previous,modelTermsRecovery:reservation});
  const guard=" WHERE id=1 AND day=? AND batch=? AND at=? AND attempts=2 AND state='no-eligible-model' AND payload=? AND (SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1)=?";
  const bind=(payload)=>[day.format(now),original.batchId,morning.at,payload,headReceipt];
  const held=await db.prepare("UPDATE bob_classic_morning_research_v1 SET daily=3,payload=?"+guard+" AND daily=?")
    .bind(locked,...bind(morning.payload),morning.daily).run();
  if(held.meta?.changes!==1)return {reason:'list-or-budget-changed'};
  const save=terms=>db.prepare("UPDATE bob_classic_morning_research_v1 SET payload=?"+guard+" AND daily=3")
    .bind(JSON.stringify({...previous,modelTermsRecovery:{...reservation,claiming:false,terms}}),...bind(locked)).run();
  return {read:cachedRead,ids,save};
}
// This order matches model-owner-list-index.sql; the index adds no schedule or
// new table. A delayed detail receipt cannot outrank a newer original upload.
const upload="julianday(json_extract(payload,'$.originalList.uploadedAt'))";
const width="json_array_length(payload,'$.isins')";
const eligible="CASE WHEN json_valid(payload) THEN json_extract(payload,'$.scope') END='unverified-app-observations-not-market-inputs'";
const recent="SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1";
const ownerRows=`SELECT digest,payload FROM bob_handset_runs_v1 WHERE ${eligible}
  AND ${upload}<=julianday(?) AND ${width} BETWEEN 1 AND 12
  ORDER BY ${upload} DESC,${width} DESC,rowid DESC LIMIT 16 OFFSET ?`;

let ownerListMemo=null;
export async function selectModelOwnerList(db,now){
  const head=await db.prepare(recent).first();
  if(!head)return null;
  if(ownerListMemo?.db===db&&ownerListMemo.head===head.digest&&now>=ownerListMemo.at&&now<ownerListMemo.at+60000)
    return ownerListMemo.selected;
  const found=new Map();
  let selected=null, bestUpload=NaN;
  // Scan in upload order, not read receipt order. Among receipts for the same
  // generation retain only its widest authenticated request, never a union.
  // If a new request is incomplete, the previous complete generation remains.
  for(let offset=0;offset<192;offset+=16){
    const {results=[]}=await db.prepare(ownerRows).bind(new Date(now).toISOString(),offset).all();
    for(const row of results){
      const ids=await memberIds(row,now,{listOnly:true});
      let packet;try{packet=JSON.parse(row.payload)}catch{continue}
      const original=packet?.originalList,t=Date.parse(original?.uploadedAt);
      if(selected&&t<bestUpload)break;
      if(!ids.length)continue;
      const group=original.batchId+'|'+original.uploadedAt;
      const same=found.get(group);
      if(same&&same.length>packet.isins.length)continue;
      if(!same)found.set(group,packet.isins);
      else if(same.length!==packet.isins.length||same.some(id=>!packet.isins.includes(id)))continue;
      if(ids.length!==packet.isins.length)continue;
      if(selected)continue;
      const data=JSON.stringify(['model-list-v2',original.batchId,original.uploadedAt,packet.isins,null]);
      const key=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(data))),b=>b.toString(16).padStart(2,'0')).join('');
      selected={row,headReceipt:head.digest,list:{ids,key,complete:true,uploadedAt:original.uploadedAt}};
      bestUpload=t;
    }
    if(selected||results.length<16)break;
  }
  if(selected)ownerListMemo={db,head:head.digest,at:now,selected};
  return selected;
}

export async function modelTermsResponse(db,read,refresh,now=Date.now(),observe=observeMembers){
  const selected=await selectModelOwnerList(db,now);
  if(!selected)return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};
  const {row,list,headReceipt}=selected;
  const base={scope:'model-price-terms-v1',status:'list-ready',modelOnly:true,executable:false,realOrders:false,day:day.format(now),listDigest:list.key,sourceReceipt:row.digest,members:list.ids,completeMembership:list.complete,listUploadedAt:list.uploadedAt,carriedList:day.format(Date.parse(list.uploadedAt))!==day.format(now)};
  const ids=list.ids;
  if(!refresh)return base;
  // Reuse the existing independently verified issuer terms path. Suppress
  // redundant spot/FX fetch: the model cycle uses one shared original pair.
  const recovery=refresh==='recovery'?await reserveLateCheck(db,read,row,list,now,headReceipt):null;
  if(recovery?.reason){
    console.log('BOB_MODEL_TERMS_RECOVERY',{reason:recovery.reason});
    return {...base,status:'no-late-proof'};
  }
  if(recovery?.terms)return {...base,status:'terms-ready',terms:recovery.terms};
  const result=await observe(row,async()=>null,undefined,now,Date.now,recovery?.read??read,recovery?.ids??null,{listOnly:true});
  const terms={};
  for(const i of result.items??[]){
    const t=i.researchTerms;
    if(!ids.includes(i.isin)||i.state!=='missing-current-gold-or-fx'||t?.contractClockVersion!==2||
      !Number.isSafeInteger(t.checked)||day.format(t.checked)!==base.day||
      !Object.hasOwn(t,'validBefore')||(t.validBefore!==null&&(!Number.isSafeInteger(t.validBefore)||t.validBefore<=t.checked))||
      ![t.ko,t.strike,t.ratio].every(v=>Number.isFinite(v)&&v>0))continue;
    terms[i.isin]={...t,currency:'EUR',underlying:'XAU/USD'};
  }
  // Prevent a concurrent new import from being silently attributed to this
  // old list. At most two small reads on a bounded refresh, never a write.
  const latest=await selectModelOwnerList(db,Date.now());
  if(latest?.list?.key!==list.key)return {...base,status:'list-changed'};
  if(recovery){
    const saved=await recovery.save(terms);
    console.log('BOB_MODEL_TERMS_RECOVERY',{candidates:recovery.ids.length,verified:Object.keys(terms).length,saved:saved.meta?.changes===1});
    if(saved.meta?.changes!==1)return {...base,status:'list-changed'};
  }
  return {...base,status:Object.keys(terms).length?'terms-ready':'no-eligible-terms',terms};
}
