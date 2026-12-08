import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,HORIZONS,receiptBytes,buildReadOnlyView} from './aurum_readonly_view.mjs';

let n=0;const check=(v,m)=>{assert.ok(v,m);n++;};
const hash=b=>createHash('sha256').update(b).digest('hex');
const pair=generateKeyPairSync('rsa',{modulusLength:2048});
const pem=pair.publicKey.export({type:'spki',format:'pem'}).toString();
const ids={modelSha:'1'.repeat(64),protocolSha:'2'.repeat(64),sourceSetSha:'3'.repeat(64),
  prospectivePlanSha:'4'.repeat(64),phase6ReceiptSha:'5'.repeat(64),resourceReceiptSha:'6'.repeat(64),
  freeQuotaEvidenceSha:'7'.repeat(64)};
const config={independentAcceptanceVerified:true,witnessPublicKey:pem,witnessKeySha:hash(pem),...ids,syntheticFixture:true};
const now=Date.UTC(2026,0,2,12);
const paths=HORIZONS.map((h,i)=>({horizonMinutes:h,pairs:30+i,upProbabilityPpm:500000+i,
  medianReturnNano:i,lowerReturnNano:i-10,upperReturnNano:i+10,brierImprovementPpm:i-3,
  maeImprovementNano:i-4,intervalCoveragePpm:800000+i}));
const payload={version:VERSION,...ids,issuedAt:now-1000,expiresAt:now+60_000,observedThrough:now-2000,
  independentPhase6Accepted:true,sourceRightsAccepted:true,shadowAccepted:true,holdoutOpened:false,
  productionEligible:false,liveSignal:false,accountMutation:false,renderCalls:0,d1Reads:0,d1Writes:0,aivenUsed:false,
  externalPeakRssBytes:55_000_000,externalInputBytes:10_000_000,externalOutputBytes:10_000,
  externalStorageBytes:20_000,syntheticFixture:true,paths};
function wrap(p=payload,c=config){const b=receiptBytes(p,c);return {payload:p,payloadSha:hash(b),signature:sign('RSA-SHA256',b,pair.privateKey).toString('base64')};}
const receipt=wrap(),view=buildReadOnlyView(receipt,config,now);
check(view.status==='SYNTHETIC_READ_ONLY_CONTRACT','synthetic contract labelled');
check(view.action==='WAIT'&&view.tradeAction===null&&!view.productionEligible&&view.readOnly,'never trading');
check(view.display.badge==='AURUM RESEARCH · READ ONLY','research badge');
check(view.display.paths.length===7&&view.display.paths.every(x=>x.action===null&&!x.orderEnabled),'seven non-action paths');
check(view.resources.renderCalls===0&&view.resources.d1Reads===0&&view.resources.d1Writes===0&&!view.resources.aivenUsed,'zero forbidden resources');
check(view.resources.peakRssBytes===55_000_000&&view.resources.storageBytes===20_000,'measured resources preserved');
check(JSON.stringify(buildReadOnlyView(receipt,config,now))===JSON.stringify(view),'deterministic');
const reject=(r=receipt,c=config,t=now)=>check(buildReadOnlyView(r,c,t).status==='WAIT','unsafe receipt rejected');
const rejectPayload=(p,c=config)=>{try{reject(wrap(p,c),c);}catch(e){check(true,'uncanonical payload rejected');}};
reject({...receipt,signature:'AAAA'});reject({...receipt,payloadSha:'0'.repeat(64)});
reject({...receipt,payload:{...payload,externalStorageBytes:20_001}});
reject(receipt,{...config,independentAcceptanceVerified:false});reject(receipt,{...config,syntheticFixture:'yes'});
reject(receipt,{...config,syntheticFixture:false});reject(wrap({...payload,syntheticFixture:false}),config);
reject(receipt,{...config,witnessKeySha:'0'.repeat(64)});reject(receipt,{...config,modelSha:'0'.repeat(64)});
reject(receipt,config,payload.expiresAt);reject(receipt,config,payload.issuedAt-1);
for(const change of [{observedThrough:now},{issuedAt:now+1},{expiresAt:now-1000},{expiresAt:now+16*60_000},
  {independentPhase6Accepted:false},{sourceRightsAccepted:false},{shadowAccepted:false},{holdoutOpened:true},
  {productionEligible:true},{liveSignal:true},{accountMutation:true},{renderCalls:1},{d1Reads:1},{d1Writes:1},{aivenUsed:true},
  {externalPeakRssBytes:-1},{externalPeakRssBytes:0},{externalInputBytes:0},{externalInputBytes:2_000_000_001},
  {externalOutputBytes:0},{externalOutputBytes:1.2},{externalStorageBytes:-1}])rejectPayload({...payload,...change});
for(const [i,change] of [
  {horizonMinutes:6},{pairs:29},{pairs:1.5},{upProbabilityPpm:-1},{upProbabilityPpm:1_000_001},
  {medianReturnNano:1.2},{lowerReturnNano:100},{upperReturnNano:-100},{intervalCoveragePpm:-1},{intervalCoveragePpm:1_000_001}
].entries()){
  const bad=paths.map(x=>({...x}));bad[i%bad.length]={...bad[i%bad.length],...change};rejectPayload({...payload,paths:bad});
}
rejectPayload({...payload,paths:paths.slice(0,6)});
let extraFailed=false;try{wrap({...payload,orderEnabled:true});}catch(e){extraFailed=true}check(extraFailed,'extra action field refused');
let floatFailed=false;try{wrap({...payload,externalStorageBytes:1.5});}catch(e){floatFailed=true}check(floatFailed,'non-integer canonical value refused');
const realPayload={...payload,syntheticFixture:false},realConfig={...config,syntheticFixture:false};
const real=buildReadOnlyView(wrap(realPayload,realConfig),realConfig,now);
check(real.status==='ACCEPTED_SHADOW_READ_ONLY'&&real.action==='WAIT','real accepted contract still read only');
console.log('AURUM read-only view assertions passed: '+n);
