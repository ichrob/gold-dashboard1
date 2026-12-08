import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {MIN,HORIZONS} from './aurum_shadow.mjs';
import {VERSION,forecastBytes,observationBytes,evaluateProspective} from './aurum_prospective.mjs';
let n=0;
function check(v,m){assert.ok(v,m);n++;}
const hash=b=>createHash('sha256').update(b).digest('hex');
const keys=()=>generateKeyPairSync('rsa',{modulusLength:2048});
const fk=keys(),ok=keys(),other=keys();
const pub=k=>k.publicKey.export({type:'spki',format:'pem'}).toString();
const keySha=k=>hash(k.publicKey.export({type:'spki',format:'der'}));
const c={source:'TEST_ONLY',protocolSha:'1'.repeat(64),modelSha:'2'.repeat(64),sourceSetSha:'3'.repeat(64),acceptanceSha:'4'.repeat(64),
 forecastPublicKey:pub(fk),observerPublicKey:pub(ok),forecastKeySha:keySha(fk),observerKeySha:keySha(ok),independentAcceptanceVerified:true};
const at=Date.UTC(2026,0,2,12),start=at+MIN,end=start+300*MIN;
const paths=p=>HORIZONS.map(minutes=>({minutes,upFraction:p,medianBps:0,p10Bps:-20,p90Bps:20}));
const fp={version:VERSION,protocolSha:c.protocolSha,modelSha:c.modelSha,sourceSetSha:c.sourceSetSha,source:c.source,
 decisionAt:at,issuedAt:at+1000,inputSha:'5'.repeat(64),factorSha:'6'.repeat(64),spot:paths(.5),joint:paths(.8),
 synthetic:false,proxy:false,renderUsed:false,productionEligible:false,action:'WAIT'};
function wrap(payload,bytes,key){return {payload,payloadSha:hash(bytes),signature:sign('RSA-SHA256',bytes,key.privateKey).toString('base64')};}
// Ephemeral test keys and synthetic rows exclusively in the isolated test process.
// Test flags mimic the accepted wire contract; no actual provider acceptance is claimed.
const f=wrap(fp,forecastBytes(fp,c),fk);
const bars=Array.from({length:300},(_,i)=>{const openTime=start+i*MIN,open=2000+i*.1,close=open+.1;return {instrument:'XAU/USD',source:c.source,openTime,availableAt:openTime+MIN+1000,open,close,high:close+.01,low:open-.01,isOpen:false};});
const op={version:VERSION,protocolSha:c.protocolSha,source:c.source,forecastSha:f.payloadSha,recordedAt:end+1000,bars,synthetic:false,proxy:false,renderUsed:false};
const makeObs=(p,key=ok,conf=c)=>wrap(p,observationBytes(p,conf),key);
const o=makeObs(op),asOf=end+2000;
const run=(F=f,O=o,C=c,T=asOf)=>evaluateProspective(F,O,C,T);
const reject=(F=f,O=o,C=c,T=asOf)=>check(run(F,O,C,T).status==='prospective_source_receipt_or_time_invalid','must reject');
const r=run();
check(r.status==='paired_prospective_research_only'&&r.action==='WAIT'&&!r.productionEligible,'research only');
check(r.startAt===start&&r.startAt>fp.issuedAt,'strict post issuance start');
check(r.paths.length===7&&r.paths[0].closeAt===start+MIN&&r.paths[6].closeAt===end,'correct horizons');
check(Math.abs(r.paths[0].returnBps-.5)<1e-9,'first minute from first future open');
check(Math.abs(r.paths[6].returnBps-150)<1e-9,'300 minute target');
check(r.paths.every(p=>p.joint.brier<p.spot.brier&&p.halfBrier===.25),'paired metrics');
check(r.paths[0].joint.covered&&!r.paths[6].joint.covered,'coverage');
check(!r.calibrated&&!r.productReturnsVerified&&!r.validated,'no promotion');
reject(f,o,{...c,independentAcceptanceVerified:false});
reject(f,o,{...c,observerKeySha:c.forecastKeySha});
reject(f,o,{...c,sourceSetSha:'8'.repeat(64)});
reject({...f,signature:wrap(fp,forecastBytes(fp,c),other).signature});
reject(f,makeObs(op,other));
reject({...f,payload:{...fp,issuedAt:at+MIN}});
reject({...f,payload:{...fp,factorSha:'7'.repeat(64)}});
reject(f,makeObs({...op,forecastSha:'a'.repeat(64)}));
reject(f,o,c,end);
reject(f,makeObs({...op,recordedAt:end}));
reject(f,makeObs({...op,recordedAt:end+3*MIN}),c,end+4*MIN);
const shifted=bars.map(b=>({...b,openTime:b.openTime-MIN,availableAt:b.availableAt-MIN}));
reject(f,makeObs({...op,bars:shifted}));
for(const p of [{...op,bars:bars.slice(1)},{...op,bars:bars.map((b,i)=>i===15?{...b,availableAt:b.openTime+3*MIN}:b)},
 {...op,bars:bars.map((b,i)=>i===15?{...b,openTime:b.openTime+MIN}:b)},
 {...op,bars:bars.map((b,i)=>i===15?{...b,availableAt:undefined}:b)},
 {...op,proxy:true},{...op,renderUsed:true}]){
 let bad=false;try{makeObs(p)}catch(e){bad=true}check(bad,'invalid original window rejected before signature');
}
for(const p of [{...fp,issuedAt:at+MIN},{...fp,synthetic:true},{...fp,proxy:true},{...fp,action:'LONG'},{...fp,joint:paths(1.1)},{...fp,unexpected:'x'}]){
 let bad=false;try{forecastBytes(p,c)}catch(e){bad=true}check(bad,'invalid forecast rejected');
}
check(JSON.stringify(run())===JSON.stringify(r),'deterministic');
console.log('AURUM prospective assertions passed: '+n);
