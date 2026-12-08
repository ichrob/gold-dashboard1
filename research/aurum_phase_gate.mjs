/* AURUM seven-phase acceptance gate. It can authorize read-only research display, never trading. */
import {createHash,verify} from 'node:crypto';

const VERSION='aurum-phase-gate-v1';
const ZERO_SHA='0'.repeat(64);
const SHA=/^[0-9a-f]{64}$/;
const PHASES=Object.freeze([
  'EXTERNAL_DATA_PIPELINE',
  'REACTION_FINGERPRINT',
  'CALIBRATED_PATHS',
  'DYNAMIC_EXIT',
  'VIRTUAL_PARALLEL',
  'WALKFORWARD_HOLDOUT_SHADOW',
  'READONLY_DISPLAY'
]);
const DETAIL_KEYS=Object.freeze([
  ['manifestSha','checksumReadbackSha','observations'],
  ['factorSetSha','timingReceiptSha','observations'],
  ['calibrationReceiptSha','horizonSetSha','observations'],
  ['exitReceiptSha','pairedOutcomeSha','observations'],
  ['prospectivePlanSha','pairedForecastSha','observations'],
  ['walkforwardReceiptSha','shadowReceiptSha','holdoutSealSha','observations'],
  ['viewContractSha','deviceReadOnlyReceiptSha','observations']
]);
const PAYLOAD_KEYS=['version','phase','ordinal','priorReceiptSha','modelSha','protocolSha','sourceSetSha',
  'holdoutPlanSha','evidenceSha','sourceRightsSha','independentReviewSha','resourceReceiptSha','issuedAt',
  'syntheticFixture','independentAccepted','sourceRightsAccepted','originalDataAccepted',
  'externalExecutionMeasured','freeQuotaAccepted','renderCalls','d1Reads','d1Writes','aivenUsed',
  'holdoutOpened','tradingEligible','accountMutation','liveSignal','externalPeakRssBytes','externalInputBytes',
  'externalOutputBytes','externalStorageBytes','details'];
const CONFIG_KEYS=['modelSha','protocolSha','sourceSetSha','holdoutPlanSha','witnessPublicKey','witnessKeySha',
  'syntheticFixture'];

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
const sha=value=>createHash('sha256').update(value).digest('hex');
function receiptBytes(payload){
  if(!exactKeys(payload,PAYLOAD_KEYS))throw Error('unexpected acceptance field');
  return Buffer.from(canonical(payload),'utf8');
}
function receiptChainSha(receipt){
  if(!receipt||!exactKeys(receipt,['payload','payloadSha','signature']))throw Error('bad receipt envelope');
  return sha(Buffer.from(canonical({payloadSha:receipt.payloadSha,signature:receipt.signature}),'utf8'));
}
function wait(firstBlockedPhase=PHASES[0],reason='missing_or_invalid_phase_receipt',acceptedPhases=0){
  return {version:VERSION,status:'WAIT',action:'WAIT',tradeAction:null,tradingEligible:false,readOnly:true,
    holdoutOpened:false,acceptedPhases,firstBlockedPhase,reason};
}
function validateConfig(config){
  if(!exactKeys(config,CONFIG_KEYS)||typeof config.syntheticFixture!=='boolean'||
    ![config.modelSha,config.protocolSha,config.sourceSetSha,config.holdoutPlanSha,config.witnessKeySha].every(x=>SHA.test(x||''))||
    typeof config.witnessPublicKey!=='string'||config.witnessPublicKey.length>8192||
    sha(Buffer.from(config.witnessPublicKey,'utf8'))!==config.witnessKeySha)throw Error('invalid gate config');
}
function validateDetails(details,index){
  const keys=DETAIL_KEYS[index];
  if(!exactKeys(details,keys))throw Error('invalid phase details');
  for(const key of keys.filter(x=>x!=='observations'))if(!SHA.test(details[key]||''))throw Error('invalid detail sha');
  if(!Number.isSafeInteger(details.observations)||details.observations<1||details.observations>10_000_000)
    throw Error('invalid observation count');
  if(index===2&&details.observations<210)throw Error('incomplete seven-horizon calibration');
  if(index===3&&details.observations<20)throw Error('insufficient exit pairs');
  if((index===4||index===5)&&details.observations<30)throw Error('insufficient prospective pairs');
}
function validateReceipt(receipt,config,index,priorSha,priorIssuedAt,now){
  if(!receipt||!exactKeys(receipt,['payload','payloadSha','signature'])||!SHA.test(receipt.payloadSha||'')||
    typeof receipt.signature!=='string'||receipt.signature.length>8192)throw Error('bad receipt envelope');
  const p=receipt.payload,b=receiptBytes(p);
  if(sha(b)!==receipt.payloadSha||!verify('RSA-SHA256',b,config.witnessPublicKey,Buffer.from(receipt.signature,'base64')))
    throw Error('invalid receipt signature');
  if(p.version!==VERSION||p.phase!==PHASES[index]||p.ordinal!==index+1||p.priorReceiptSha!==priorSha)
    throw Error('broken phase chain');
  for(const key of ['modelSha','protocolSha','sourceSetSha','holdoutPlanSha'])if(p[key]!==config[key])
    throw Error('frozen identity mismatch');
  if(![p.evidenceSha,p.sourceRightsSha,p.independentReviewSha,p.resourceReceiptSha].every(x=>SHA.test(x||'')))
    throw Error('invalid evidence identity');
  if(!Number.isSafeInteger(p.issuedAt)||p.issuedAt<priorIssuedAt||p.issuedAt>now)throw Error('invalid receipt time');
  if(p.syntheticFixture!==config.syntheticFixture)throw Error('synthetic binding mismatch');
  if(p.independentAccepted!==true||p.sourceRightsAccepted!==true||p.originalDataAccepted!==true||
    p.externalExecutionMeasured!==true||p.freeQuotaAccepted!==true||p.renderCalls!==0||p.d1Reads!==0||
    p.d1Writes!==0||p.aivenUsed!==false||p.holdoutOpened!==false||p.tradingEligible!==false||
    p.accountMutation!==false||p.liveSignal!==false)throw Error('unsafe or incomplete phase state');
  for(const key of ['externalPeakRssBytes','externalInputBytes','externalOutputBytes','externalStorageBytes'])
    if(!Number.isSafeInteger(p[key])||p[key]<1||p[key]>2_000_000_000)throw Error('unmeasured external resource');
  validateDetails(p.details,index);
  return p;
}
function evaluatePhaseGate(receipts,config,now){
  try{validateConfig(config);}catch(e){return wait(PHASES[0],'invalid_gate_config',0);}
  if(!Array.isArray(receipts))return wait(PHASES[0],'missing_or_invalid_phase_receipt',0);
  let priorSha=ZERO_SHA,priorIssuedAt=0;
  for(let i=0;i<PHASES.length;i++){
    if(!receipts[i])return wait(PHASES[i],'missing_or_invalid_phase_receipt',i);
    try{
      const p=validateReceipt(receipts[i],config,i,priorSha,priorIssuedAt,now);
      priorSha=receiptChainSha(receipts[i]);priorIssuedAt=p.issuedAt;
    }catch(e){return wait(PHASES[i],'missing_or_invalid_phase_receipt',i);}
  }
  if(receipts.length!==PHASES.length)return wait(null,'unexpected_extra_phase_receipt',PHASES.length);
  return {version:VERSION,status:config.syntheticFixture?'SYNTHETIC_GATE_ONLY':'ACCEPTED_READONLY_ONLY',
    action:'WAIT',tradeAction:null,tradingEligible:false,readOnly:true,holdoutOpened:false,
    acceptedPhases:PHASES.length,firstBlockedPhase:null,reason:config.syntheticFixture?
      'synthetic_receipts_never_authorize_production':'all_external_research_phases_accepted_readonly_only',
    finalReceiptSha:priorSha};
}

export {VERSION,ZERO_SHA,PHASES,DETAIL_KEYS,canonical,receiptBytes,receiptChainSha,evaluatePhaseGate};
