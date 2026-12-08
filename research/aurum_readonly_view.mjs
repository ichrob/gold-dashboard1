/* AURUM phase-7 display contract. It is intentionally incapable of trading. */
import {createHash,verify} from 'node:crypto';

const VERSION='aurum-readonly-view-v1';
const HORIZONS=Object.freeze([5,15,30,60,120,180,300]);
const SHA=/^[0-9a-f]{64}$/;
const MAX_AGE=15*60_000;
const PAYLOAD_KEYS=['version','modelSha','protocolSha','sourceSetSha','prospectivePlanSha','phase6ReceiptSha',
  'resourceReceiptSha','issuedAt','expiresAt','observedThrough','independentPhase6Accepted','sourceRightsAccepted',
  'shadowAccepted','holdoutOpened','productionEligible','liveSignal','accountMutation','renderCalls','d1Reads',
  'd1Writes','aivenUsed','externalPeakRssBytes','externalInputBytes','externalOutputBytes','externalStorageBytes',
  'freeQuotaEvidenceSha','syntheticFixture','paths'];
const PATH_KEYS=['horizonMinutes','pairs','upProbabilityPpm','medianReturnNano','lowerReturnNano','upperReturnNano',
  'brierImprovementPpm','maeImprovementNano','intervalCoveragePpm'];
const CONFIG_KEYS=['independentAcceptanceVerified','witnessPublicKey','witnessKeySha','modelSha','protocolSha',
  'sourceSetSha','prospectivePlanSha','phase6ReceiptSha','resourceReceiptSha','freeQuotaEvidenceSha','syntheticFixture'];

function exactKeys(value,keys){
  if(!value||Object.getPrototypeOf(value)!==Object.prototype)return false;
  const actual=Object.keys(value).sort(),expected=[...keys].sort();
  return actual.length===expected.length&&actual.every((x,i)=>x===expected[i]);
}
function canonical(value){
  if(value===null)return 'null';
  if(typeof value==='boolean'||typeof value==='string')return JSON.stringify(value);
  if(typeof value==='number'){
    if(!Number.isSafeInteger(value))throw Error('non-integer canonical value');
    return String(value);
  }
  if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
  if(!value||Object.getPrototypeOf(value)!==Object.prototype)throw Error('non-plain canonical value');
  return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';
}
function receiptBytes(payload,config){
  if(!exactKeys(payload,PAYLOAD_KEYS)||!exactKeys(config,CONFIG_KEYS))throw Error('unexpected display contract field');
  return Buffer.from(canonical(payload),'utf8');
}
function invalid(reason='shadow_view_not_accepted'){
  return {version:VERSION,status:'WAIT',action:'WAIT',tradeAction:null,productionEligible:false,readOnly:true,reason};
}
function accepted(receipt,config,now){
  if(!receipt||!exactKeys(receipt,['payload','payloadSha','signature'])||!SHA.test(receipt.payloadSha||'')||
    typeof receipt.signature!=='string'||receipt.signature.length>8192||!Number.isSafeInteger(now))throw Error('bad receipt envelope');
  if(config.independentAcceptanceVerified!==true||typeof config.syntheticFixture!=='boolean'||typeof config.witnessPublicKey!=='string'||config.witnessPublicKey.length>8192||
    !SHA.test(config.witnessKeySha||'')||createHash('sha256').update(config.witnessPublicKey).digest('hex')!==config.witnessKeySha)
    throw Error('unaccepted witness');
  const p=receipt.payload,b=receiptBytes(p,config),digest=createHash('sha256').update(b).digest('hex');
  if(digest!==receipt.payloadSha||!verify('RSA-SHA256',b,config.witnessPublicKey,Buffer.from(receipt.signature,'base64')))
    throw Error('invalid signature');
  if(p.version!==VERSION||![p.modelSha,p.protocolSha,p.sourceSetSha,p.prospectivePlanSha,p.phase6ReceiptSha,
    p.resourceReceiptSha,p.freeQuotaEvidenceSha].every(x=>SHA.test(x||'')))throw Error('bad identifiers');
  if(typeof p.syntheticFixture!=='boolean'||p.syntheticFixture!==config.syntheticFixture)throw Error('fixture binding mismatch');
  for(const key of ['modelSha','protocolSha','sourceSetSha','prospectivePlanSha','phase6ReceiptSha','resourceReceiptSha','freeQuotaEvidenceSha'])
    if(p[key]!==config[key])throw Error('acceptance binding mismatch');
  if(!Number.isSafeInteger(p.issuedAt)||!Number.isSafeInteger(p.expiresAt)||!Number.isSafeInteger(p.observedThrough)||
    p.observedThrough>p.issuedAt||p.issuedAt>now||p.expiresAt<=p.issuedAt||p.expiresAt-p.issuedAt>MAX_AGE||now>=p.expiresAt)
    throw Error('invalid display time');
  if(p.independentPhase6Accepted!==true||p.sourceRightsAccepted!==true||p.shadowAccepted!==true||
    p.holdoutOpened!==false||p.productionEligible!==false||p.liveSignal!==false||p.accountMutation!==false||
    p.renderCalls!==0||p.d1Reads!==0||p.d1Writes!==0||p.aivenUsed!==false)throw Error('unsafe gate state');
  for(const x of ['externalPeakRssBytes','externalInputBytes','externalOutputBytes','externalStorageBytes'])
    if(!Number.isSafeInteger(p[x])||p[x]<0||p[x]>2_000_000_000)throw Error('invalid resource evidence');
  if(!p.externalPeakRssBytes||!p.externalInputBytes||!p.externalOutputBytes)throw Error('unmeasured external execution');
  if(!Array.isArray(p.paths)||p.paths.length!==HORIZONS.length)throw Error('incomplete path set');
  p.paths.forEach((x,i)=>{
    if(!exactKeys(x,PATH_KEYS)||x.horizonMinutes!==HORIZONS[i]||!Number.isSafeInteger(x.pairs)||x.pairs<30||x.pairs>1_000_000||
      !Number.isSafeInteger(x.upProbabilityPpm)||x.upProbabilityPpm<0||x.upProbabilityPpm>1_000_000||
      ![x.medianReturnNano,x.lowerReturnNano,x.upperReturnNano,x.brierImprovementPpm,x.maeImprovementNano].every(Number.isSafeInteger)||
      x.lowerReturnNano>x.medianReturnNano||x.medianReturnNano>x.upperReturnNano||
      !Number.isSafeInteger(x.intervalCoveragePpm)||x.intervalCoveragePpm<0||x.intervalCoveragePpm>1_000_000)
      throw Error('invalid path display');
  });
  return p;
}
function buildReadOnlyView(receipt,config,now){
  try{
    const p=accepted(receipt,config,now);
    return {version:VERSION,status:p.syntheticFixture?'SYNTHETIC_READ_ONLY_CONTRACT':'ACCEPTED_SHADOW_READ_ONLY',
      action:'WAIT',tradeAction:null,productionEligible:false,readOnly:true,
      display:{badge:'AURUM RESEARCH · READ ONLY',issuedAt:p.issuedAt,observedThrough:p.observedThrough,
        paths:p.paths.map(x=>({...x,action:null,orderEnabled:false}))},
      resources:{peakRssBytes:p.externalPeakRssBytes,inputBytes:p.externalInputBytes,outputBytes:p.externalOutputBytes,
        storageBytes:p.externalStorageBytes,renderCalls:0,d1Reads:0,d1Writes:0,aivenUsed:false}};
  }catch(e){return invalid();}
}

export {VERSION,HORIZONS,canonical,receiptBytes,buildReadOnlyView};
