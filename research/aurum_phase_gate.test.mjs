import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,ZERO_SHA,PHASES,DETAIL_KEYS,receiptBytes,receiptChainSha,evaluatePhaseGate} from './aurum_phase_gate.mjs';

let n=0;const check=(v,m)=>{assert.ok(v,m);n++;};
const hash=b=>createHash('sha256').update(b).digest('hex');
const pair=generateKeyPairSync('rsa',{modulusLength:2048});
const pem=pair.publicKey.export({type:'spki',format:'pem'}).toString();
const ids={modelSha:'1'.repeat(64),protocolSha:'2'.repeat(64),sourceSetSha:'3'.repeat(64),holdoutPlanSha:'4'.repeat(64)};
const config={...ids,witnessPublicKey:pem,witnessKeySha:hash(pem),syntheticFixture:true};
const now=Date.UTC(2026,11,8,7,30);
function details(i){
  const x={observations:i===2?210:(i===3?20:((i===4||i===5)?30:1))};
  DETAIL_KEYS[i].filter(k=>k!=='observations').forEach((k,j)=>x[k]=String((i+j+5)%10).repeat(64));
  return x;
}
function payload(i,priorReceiptSha){return {version:VERSION,phase:PHASES[i],ordinal:i+1,priorReceiptSha,...ids,
  evidenceSha:'5'.repeat(64),sourceRightsSha:'6'.repeat(64),independentReviewSha:'7'.repeat(64),
  resourceReceiptSha:'8'.repeat(64),issuedAt:now-10_000+i,syntheticFixture:true,independentAccepted:true,
  sourceRightsAccepted:true,originalDataAccepted:true,externalExecutionMeasured:true,freeQuotaAccepted:true,
  renderCalls:0,d1Reads:0,d1Writes:0,aivenUsed:false,holdoutOpened:false,tradingEligible:false,
  accountMutation:false,liveSignal:false,externalPeakRssBytes:50_000_000+i,externalInputBytes:1_000_000+i,
  externalOutputBytes:10_000+i,externalStorageBytes:20_000+i,details:details(i)};}
function wrap(p){const b=receiptBytes(p);return {payload:p,payloadSha:hash(b),signature:sign('RSA-SHA256',b,pair.privateKey).toString('base64')};}
function build(){const out=[];let prior=ZERO_SHA;for(let i=0;i<PHASES.length;i++){
  const r=wrap(payload(i,prior));out.push(r);prior=receiptChainSha(r);
}return out;}
const receipts=build(),accepted=evaluatePhaseGate(receipts,config,now);
check(accepted.status==='SYNTHETIC_GATE_ONLY','synthetic gate labelled');
check(accepted.action==='WAIT'&&accepted.tradeAction===null&&!accepted.tradingEligible,'never trading');
check(accepted.readOnly&&accepted.holdoutOpened===false,'read only and holdout sealed');
check(accepted.acceptedPhases===7&&accepted.firstBlockedPhase===null,'all synthetic phases structurally complete');
check(accepted.reason==='synthetic_receipts_never_authorize_production','synthetic never production');
check(/^[0-9a-f]{64}$/.test(accepted.finalReceiptSha),'final chain digest');
check(JSON.stringify(evaluatePhaseGate(receipts,config,now))===JSON.stringify(accepted),'deterministic');
for(let i=0;i<PHASES.length;i++){
  const r=evaluatePhaseGate(receipts.slice(0,i),config,now);
  check(r.status==='WAIT'&&r.firstBlockedPhase===PHASES[i]&&r.acceptedPhases===i,'first missing phase '+(i+1));
}
const reject=(list=receipts,c=config,t=now,phase=0)=>{const r=evaluatePhaseGate(list,c,t);check(r.status==='WAIT'&&r.firstBlockedPhase===PHASES[phase],'unsafe gate rejected');};
reject(null);reject(receipts,{...config,witnessKeySha:'0'.repeat(64)});reject(receipts,{...config,syntheticFixture:false});
reject(receipts,config,now-20_000);
const mutate=(i,change)=>{const out=build(),p={...out[i].payload,...change};out[i]=wrap(p);return out;};
for(const change of [{phase:PHASES[1]},{ordinal:2},{priorReceiptSha:'9'.repeat(64)},{modelSha:'9'.repeat(64)},
  {evidenceSha:'bad'},{syntheticFixture:false},{independentAccepted:false},{sourceRightsAccepted:false},
  {originalDataAccepted:false},{externalExecutionMeasured:false},{freeQuotaAccepted:false},{renderCalls:1},
  {d1Reads:1},{d1Writes:1},{aivenUsed:true},{holdoutOpened:true},{tradingEligible:true},{accountMutation:true},
  {liveSignal:true},{externalPeakRssBytes:0},{externalInputBytes:0},{externalOutputBytes:0},{externalStorageBytes:0},
  {issuedAt:now+1}])reject(mutate(0,change));
const brokenSig=build();brokenSig[0]={...brokenSig[0],signature:'AAAA'};reject(brokenSig);
const brokenPayload=build();brokenPayload[0]={...brokenPayload[0],payload:{...brokenPayload[0].payload,liveSignal:true}};reject(brokenPayload);
for(const [i,count] of [[2,209],[3,19],[4,29],[5,29]]){
  const out=build(),p={...out[i].payload,details:{...out[i].payload.details,observations:count}};out[i]=wrap(p);reject(out,config,now,i);
}
for(let i=0;i<PHASES.length;i++){
  const out=build(),key=DETAIL_KEYS[i].find(k=>k!=='observations'),p={...out[i].payload,details:{...out[i].payload.details,[key]:'bad'}};
  out[i]=wrap(p);reject(out,config,now,i);
}
const extra=build();extra.push(extra[6]);const extraResult=evaluatePhaseGate(extra,config,now);
check(extraResult.status==='WAIT'&&extraResult.reason==='unexpected_extra_phase_receipt','extra phase rejected');
let extraField=false;try{wrap({...receipts[0].payload,orderEnabled:true});}catch(e){extraField=true}check(extraField,'action field impossible');
let floatField=false;try{wrap({...receipts[0].payload,externalStorageBytes:1.5});}catch(e){floatField=true}check(floatField,'float resource impossible');
console.log('AURUM phase-gate assertions passed: '+n);
