import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,canonicalPayload,readDisplay} from './aurum_display_receipt.mjs';
import {MIN,HORIZONS} from './aurum_shadow.mjs';

let checks=0;
const check=(x,y)=>{assert.equal(x,y);checks++;};
const hash=x=>createHash('sha256').update(x).digest('hex');
const {privateKey,publicKey}=generateKeyPairSync('rsa',{modulusLength:2048});
const t=1800000000000;
const payload={version:VERSION,status:'observed_shadow_only',instrument:'XAU/USD',source:'synthetic-test-identity',
 decisionAt:t,lastClosedAt:t-MIN,sourceObservedAt:t-1,issuedAt:t+1000,expiresAt:t+100000,
 modelSha:hash('test model'),protocolSha:hash('test protocol'),sourceSetSha:hash('test source set'),
 inputSha:hash('test input'),externalAcceptanceSha:hash('test acceptance'),
 paths:HORIZONS.map(minutes=>({minutes,upFraction:.5,p10Bps:-3,medianBps:0,p90Bps:3})),
 distinctDays:24,synthetic:false,proxy:false,productionEligible:false,action:'WAIT',calibrated:false,renderUsed:false};
// Synthetic test-only trust configuration. No deployed signer, accepted market source or actual shadow assertion.
const config={independentAcceptanceVerified:true,source:payload.source,modelSha:payload.modelSha,
 protocolSha:payload.protocolSha,sourceSetSha:payload.sourceSetSha,externalAcceptanceSha:payload.externalAcceptanceSha,
 publicKey:publicKey.export({type:'spki',format:'pem'}),publicKeySha:hash(publicKey.export({type:'spki',format:'der'}))};
const receipt=p=>{const bytes=canonicalPayload(p);return {payload:p,payloadSha:hash(bytes),signature:sign('RSA-SHA256',bytes,privateKey).toString('base64')};};
const r=receipt(payload),now=t+2000;
const valid=readDisplay(r,config,now);
check(valid.status,'authenticated_uncalibrated_research_preview');
check(valid.action,'WAIT');check(valid.productionEligible,false);check(valid.calibrated,false);
check(valid.paths.length,7);check(valid.paths[0].minutes,1);check(valid.payloadSha,r.payloadSha);
const blocked=(rr,cc=config,tt=now)=>{const v=readDisplay(rr,cc,tt);check(v.status,'unavailable');check(v.productionEligible,false);check(v.paths,null);check(v.action,'WAIT');};
blocked(r,null);blocked(r,{...config,independentAcceptanceVerified:false});
for(const field of ['source','modelSha','protocolSha','sourceSetSha','externalAcceptanceSha','publicKeySha']) blocked(r,{...config,[field]:hash('wrong')});
blocked(r,config,t);blocked(r,config,payload.expiresAt);
blocked({...r,payloadSha:hash('wrong')});blocked({...r,signature:'AAAA'});
blocked({...r,payload:{...payload,inputSha:hash('tampered')}});
for(const update of [{synthetic:true},{proxy:true},{renderUsed:true},{productionEligible:true},{action:'LONG'},
 {calibrated:true},{distinctDays:19},{distinctDays:49},{status:'production'}, {instrument:'GOLD'},
 {source:'https://example.invalid'},{sourceObservedAt:t+1},{lastClosedAt:t-2*MIN},{expiresAt:t+3*MIN},
 {holdoutPassed:true},{paths:[]},{paths:payload.paths.map(x=>({...x,upFraction:1.1}))},
 {paths:payload.paths.map(x=>({...x,p10Bps:4}))},{paths:payload.paths.map(x=>({...x,medianBps:NaN}))}]) {
 const changed={...payload,...update};let threw=false;
 try{canonicalPayload(changed);}catch{threw=true;}
 check(threw,true);blocked({...r,payload:changed});
}
blocked({...r,extra:'x'});
console.log('aurum display receipt:',checks,'synthetic assertions passed');
