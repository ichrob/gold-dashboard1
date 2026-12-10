// Private, bounded provenance reader. No product price promises, financial
// state, public URL, new schedule, direct Render call or broker access.
import {memberIds,observeMembers} from './research-input.mjs';
const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'});
export async function modelTermsResponse(db,read,refresh,now=Date.now(),observe=observeMembers){
  const row=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
  if(!row||!/^[a-f0-9]{64}$/.test(row.digest))return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};
  const ids=await memberIds(row,now);
  if(!ids.length)return {scope:'model-price-terms-v1',status:'no-current-list',modelOnly:true,executable:false,realOrders:false};
  const base={scope:'model-price-terms-v1',status:'list-ready',modelOnly:true,executable:false,realOrders:false,day:day.format(now),listDigest:row.digest};
  if(!refresh)return base;
  // Reuse the existing independently verified issuer terms path. Suppress
  // redundant spot/FX fetch: the model cycle uses one shared original pair.
  const result=await observe(row,async()=>null,undefined,now,Date.now,read);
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
  const latest=await db.prepare('SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
  if(latest?.digest!==row.digest)return {...base,status:'list-changed'};
  return {...base,status:Object.keys(terms).length?'terms-ready':'no-eligible-terms',terms};
}
