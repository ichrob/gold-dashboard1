import assert from 'node:assert/strict';
import run from './backward-learning-v2-otc.mjs';
const MIN=60000, LEARN='backward-learning-v1';
globalThis.accountId='synthetic';
const state=new Map();let bridgeFixture=null;let ownerRows=[], ownerUnconfirmed=false, handsetRow=null;let now=0,writes=0, gap=false, future=false, alt='none', gapAt=null, two=true, shockAt=null, shock='', short=false;
const dayAt=t=>new Date(t).toISOString().slice(0,10);
const dayKey=d=>'day-'+(Math.floor(Date.parse(d+'T00:00:00Z')/86400000)%120);
const k=(name,key)=>name+':'+key;
Date.now=()=>now;
function rows(a,b,isAlt=false){if(isAlt&&alt==='none')return [];const out=[];for(let at=a;at<b;at+=MIN){if(!isAlt&&((gap&&at===b-10*MIN)||at===gapAt))continue;const j=(at-a)/MIN,v=3800+j*.01+j*j*.00005;out.push({open_time:at,d1_first_seen_ms:at+MIN+500+(isAlt&&alt==='late'?10*MIN:0),digest:'test-'+at,payload:JSON.stringify({instrument:'XAU/USD',openTime:at,isOpen:false,open:v,close:v+.01,low:at===shockAt?(shock==='ko'?3499:v-10):v-.02,high:at===shockAt?v+30:v+.02})});}return out}
function product(){const at=future?now+MIN:now-90*MIN,day=dayAt(now),t=new Date(at).toISOString();return {day,at,state:'modeled',payload:JSON.stringify({scope:'handset-membership-model-only',realOrders:false,executable:false,listReferenceAt:t,recordedAt:t,items:[{isin:'DE000TEST009',state:'intrinsic-only',currency:'EUR',termsBasis:'dated-issuer',termsDate:day,basis:{direction:'LONG',ko:3500,strike:3500,ratio:.1,usdEur:.92},goldAt:t,fxAt:t,fxEffectiveAt:t},...(two?[{isin:'DE000TEST019',state:'intrinsic-only',currency:'EUR',termsBasis:'dated-issuer',termsDate:day,basis:{direction:'LONG',ko:3700,strike:3700,ratio:.1,usdEur:.92},goldAt:t,fxAt:t,fxEffectiveAt:t}]:[]),...(short?[{isin:'DE000TEST029',state:'intrinsic-only',currency:'EUR',termsBasis:'dated-issuer',termsDate:day,basis:{direction:'SHORT',ko:4500,strike:4500,ratio:.1,usdEur:.92},goldAt:t,fxAt:t,fxEffectiveAt:t}]:[]),...(ownerUnconfirmed?[{isin:'DE000TEST039',state:'issuer-terms-unconfirmed'}]:[])]})}}
globalThis.cloudflare={request:async({body:{sql,params=[]}})=>{let results=[],n=0;
if(sql.includes("name='backward-short-handset-evidence'"))results=[...ownerRows];
else if(sql.includes("FROM bob_handset_runs_v1"))results=Array.isArray(handsetRow)?handsetRow.slice(0,Number(sql.match(/LIMIT (\d+)/)?.[1]??1)):handsetRow?[handsetRow]:[];
else if(sql.includes("name='backward-analyst-learning-v2' AND key IN"))results=[params[0],'latest'].map(key=>({key,payload:state.get(k('v2',key))})).filter(x=>x.payload);
else if(sql.includes("name='backward-analyst-learning-v2' AND key LIKE"))results=[...state].filter(([a])=>a.startsWith('v2:day-')).map(([a,payload])=>({key:a.slice(3),payload}));
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning-v2',?,?,?")){state.set(k('v2',params[0]),params[2]);n=1;}
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning-v2','latest'")){state.set(k('v2','latest'),params[1]);n=1;}
else if(sql.includes("name='backward-analyst-learning-v2' AND key='latest'")){let p=state.get(k('v2','latest'));if(p)results=[{payload:p}]}
else if(sql.includes("name='backward-analyst-learning' AND key IN"))results=[params[0],'latest'].map(key=>({key,payload:state.get(k('learn',key))})).filter(x=>x.payload);
else if(sql.includes("name='backward-analyst-learning' AND key LIKE"))results=[...state].filter(([a])=>a.startsWith('learn:day-')).map(([a,payload])=>({key:a.slice(6),payload}));
else if(sql.includes("FROM bob_candle_d1_head"))results=[{latest:Math.floor((now-2*MIN)/MIN)*MIN-MIN,revision:1,digest:'test'}];
else if(sql.includes("FROM bob_classic_morning"))results=[bridgeFixture??product()];
else if(sql.includes("FROM bob_candle_d1_revision"))results=rows(...params,sql.includes("source_key='xaus/1m'"));
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning',?,?,?")){state.set(k('learn',params[0]),params[2]);n=1;}
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning','latest'")){state.set(k('learn','latest'),params[1]);n=1;}
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst'")){const old=state.get(k('original',params[0]));if(!old||JSON.parse(old).hourKey!==params[5]||JSON.parse(old).status!=='evaluated'){state.set(k('original',params[0]),params[2]);n=2;}}
else if(sql.includes("name='backward-analyst-learning' AND key='latest'")){let p=state.get(k('learn','latest'));if(p)results=[{payload:p}]}
else if(sql.includes("name='backward-analyst' AND key=?")){let p=state.get(k('original',params[0]));if(p)results=[{payload:p}]}
else throw Error(sql);
writes+=n;return {result:[{success:true,results,meta:{rows_read:results.length,rows_written:n}}]}}};
function getLearning(){return JSON.parse(state.get(k('learn','latest')))}
function setDaily(d,vals){const days={schema:LEARN,day:d,slots:Array.from({length:12},(_,i)=>({at:Date.parse(d+'T08:00:00Z')+i*30*MIN,sides:{LONG:{state:'paired',results:vals.map(v=>({entered:true,net:v,stress:v,ko:false}))},SHORT:{state:'no-eligible-product'}}}))};state.set(k('learn',dayKey(d)),JSON.stringify(days))}
const dates=(start,n)=>Array.from({length:n},(_,i)=>dayAt(Date.parse(start+'T00:00:00Z')+i*86400000));
const getV2=()=>JSON.parse(state.get(k('v2','latest')));
const readDay=d=>JSON.parse(state.get(k('v2',dayKey(d))));
const initialize=async()=>{state.clear();gap=false;gapAt=null;alt='none';future=false;shockAt=null;shock='';now=Date.parse('2026-12-10T15:28:00Z');await run();assert.equal(getV2().snapshotCount,1);assert.equal(getV2().today.LONG.states.paired??0,0);now=Date.parse('2026-12-10T16:58:00Z');};
await initialize();await run();let v=getV2();assert.equal(v.arms.length,10);assert.equal(Object.keys(v.cohorts).length,8);assert.equal(v.realOrders,false);assert.equal(v.booking,false);assert.ok(v.today.LONG.states.paired>0);assert.equal(v.today.SHORT.states.paired??0,0);assert.ok(v.today.LONG.arms[0].slots>0);assert.equal(v.today.LONG.arms.length,10);assert.ok(v.today.LONG.risk.paired>0);assert.equal(v.recovery.estimatedNeverUsedForSignals,true);assert.equal(v.openReceipt.arms[0].indicatorPathsComputed,10);assert.equal(v.openReceipt.arms[1].indicatorPathsComputed,10);assert.ok(v.openReceipt.arms[0].eligibleProduct);assert.equal(v.openReceipt.arms[1].eligibleProduct,null);assert.ok(v.openReceipt.arms[1].states.every(x=>x.state==='no-eligible-product'));assert.equal(v.openReceipt.booking,false);assert.equal(v.openReceipt.realOrders,false);
const savedPreMigration=getV2();delete savedPreMigration.operationalEvidence;state.set(k('v2','latest'),JSON.stringify(savedPreMigration));await run();assert.equal(getV2().operationalEvidence.schema,'v2-hourly-proof-v1');
const entries=readDay('2026-12-10').slots;assert.equal(new Set(entries.map(x=>x.at)).size,entries.length);assert.ok(entries.filter(x=>x.sides.LONG.state==='paired').every(x=>x.sides.LONG.knownAt<x.at&&x.sides.LONG.results.length===10));const w=writes;await run();assert.equal(writes,w);
await initialize();gapAt=Date.parse('2026-12-10T16:10:00Z');alt='causal';await run();v=getV2();assert.equal(v.recovery.backupRead,true);assert.ok(v.recovery.originalBackupCloses>0);let slot=readDay('2026-12-10').slots.find(x=>x.at===Date.parse('2026-12-10T16:00:00Z'));assert.equal(slot.source,'xaus/1m');assert.equal(slot.sides.LONG.state,'paired');
await initialize();gapAt=Date.parse('2026-12-10T16:10:00Z');alt='late';await run();v=getV2();assert.ok(v.recovery.originalBackupCloses>0);slot=readDay('2026-12-10').slots.find(x=>x.at===Date.parse('2026-12-10T16:00:00Z'));assert.equal(slot.source,'gap');assert.equal(slot.sides.LONG.state,'source-gap');
await initialize();gapAt=Date.parse('2026-12-10T16:10:00Z');await run();v=getV2();assert.equal(v.recovery.estimatedCloses,1);const est=readDay('2026-12-10').recovery.estimatedCloses[0];assert.equal(est.causalEligible,false);assert.equal(est.source,'retrospective-linear-estimate');assert.equal(readDay('2026-12-10').slots.find(x=>x.at===Date.parse('2026-12-10T16:00:00Z')).sides.LONG.state,'source-gap');
await initialize();shockAt=Date.parse('2026-12-10T15:35:00Z');shock='stop';await run();let first=readDay('2026-12-10').slots.find(x=>x.at===Date.parse('2026-12-10T15:30:00Z'));assert.equal(first.sides.LONG.results[9].exit,'stop');
await initialize();shockAt=Date.parse('2026-12-10T15:35:00Z');shock='ko';await run();first=readDay('2026-12-10').slots.find(x=>x.at===Date.parse('2026-12-10T15:30:00Z'));assert.equal(first.sides.LONG.results[9].exit,'ko');assert.equal(first.sides.LONG.results[9].k,1);
shockAt=null;shock='';
short=true;await initialize();await run();let proof=getV2().operationalEvidence;assert.equal(proof.sides.LONG.consecutiveCompleteHours,1);assert.equal(proof.sides.SHORT.consecutiveCompleteHours,1);assert.equal(proof.allDirectionsVerified,false);
now=Date.parse('2026-12-10T17:58:00Z');await run();proof=getV2().operationalEvidence;assert.equal(proof.sides.LONG.consecutiveCompleteHours,2);
now=Date.parse('2026-12-10T18:58:00Z');await run();proof=getV2().operationalEvidence;assert.equal(proof.sides.LONG.consecutiveCompleteHours,3);assert.equal(proof.sides.SHORT.consecutiveCompleteHours,3);assert.equal(proof.allDirectionsVerified,true);
const writesBefore=writes;await run();assert.equal(writes,writesBefore);
now=Date.parse('2026-12-10T20:58:00Z');await run();assert.equal(getV2().operationalEvidence.allDirectionsVerified,false);assert.equal(getV2().operationalEvidence.sides.LONG.consecutiveCompleteHours,1);short=false;
state.clear();ownerUnconfirmed=true;short=false;gapAt=null;alt='none';shockAt=null;now=Date.parse('2026-12-10T16:10:00Z');
const owner={schema:'owner-screenshot-short-proof-v1',isin:'DE000TEST039',source:'user-supplied DEGIRO screenshots',quoteDisplayedAt:'2026-12-10T16:06:00Z',recordedAt:'2026-12-10T16:07:00Z',quoteTimePrecision:'minute',currency:'EUR',bid:27.00,ask:27.01,contractDisplay:{type:'Gold Turbo Classic Put',direction:'SHORT',venue:'Societe Generale OTC',barrierUSD:4100,strikeUSD:4100,ratioDisplay:'10',evaluationDateDisplay:'18/12/2026'},originalEvidence:['libfile_synthetic_a','libfile_synthetic_b'],scope:'displayed historical observation, research/calibration only',tradeApproved:false,realOrders:false,booking:false};
ownerRows=[{key:'synthetic-owner',at:Date.parse(owner.recordedAt)/1000,payload:JSON.stringify(owner)}];await run();let oe=getV2();assert.equal(oe.otcModelEvidence.models.length,1);assert.equal(oe.otcModelEvidence.models[0].issuerTermsVerified,false);assert.equal(oe.openReceipt.arms[1].eligibleProduct,null); // never backdate before observation.
now=Date.parse('2026-12-10T17:58:00Z');await run();oe=getV2();assert.ok(oe.today.SHORT.ownerModelPaired>0);assert.equal(oe.today.SHORT.strictPaired,0);assert.equal(oe.today.SHORT.ownerModelArms.length,10);assert.ok(oe.today.SHORT.ownerModelArms.every(x=>x.slots>0));assert.equal(oe.operationalEvidence.sides.SHORT.current.productKnown,false);assert.equal(oe.operationalEvidence.sides.SHORT.current.researchProductKnown,true);assert.equal(oe.operationalEvidence.sides.SHORT.consecutiveCompleteHours,0);assert.ok(oe.operationalEvidence.sides.SHORT.researchModelConsecutiveHours>0);assert.equal(oe.operationalEvidence.allDirectionsVerified,false);assert.ok(Object.values(oe.cohorts).filter(x=>x.phase==='development').length>0);assert.ok(Object.values(oe.ownerResearch.regimes).some(x=>x.slots>0));
state.clear();now=Date.parse('2026-12-10T16:10:00Z');ownerRows=[{key:'invalid',at:Date.parse(owner.recordedAt)/1000,payload:JSON.stringify({...owner,tradeApproved:true})}];await run();assert.equal(getV2().otcModelEvidence.models.length,0);
state.clear();now=Date.parse('2026-12-11T11:10:00Z');ownerRows=[{key:'old-owner',at:Date.parse(owner.recordedAt)/1000,payload:JSON.stringify(owner)}];ownerUnconfirmed=true;
const hand={scope:'unverified-app-observations-not-market-inputs',realOrders:false,tradeApproved:false,receivedAt:'2026-12-11T11:07:00Z',originalList:{uploadedAt:'2026-12-11T11:05:00Z'},isins:['DE000TEST039'],results:[{isin:'DE000TEST039',matchedCurrentList:true,observation:{source:'DEGIRO-App',observedAt:'2026-12-11T11:06:20Z',tradeApproved:false,executable:false,fields:{Handelsplatz:'SOCIETE GENERALE OTC','Währung':'EUR','KO-Schwelle':'4100',Basispreis:'4100',Bv:'10',Anzeigezeit:'11/12/2026 12:06',Geld:'27,00',Brief:'27,01'}}}]};
async function signedHand(x){const payload=JSON.stringify(x),digest=Buffer.from(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(payload))).toString('hex');return {digest,payload}}
handsetRow=await signedHand(hand);await run();assert.equal(getV2().otcModelEvidence.models.length,1);assert.equal(getV2().otcModelEvidence.models[0].anchorSource,'authorized normal DEGIRO handset observation');
// A later unrelated read must not hide the earlier genuine in-window run.
const validHandset=handsetRow;
state.clear();
handsetRow=[await signedHand({...hand,receivedAt:'2026-12-11T11:08:00Z',isins:[],results:[]}),validHandset];
await run();
assert.equal(getV2().otcModelEvidence.models.length,1,'fresh matching handset run hidden by latest unrelated import');
assert.equal(getV2().otcModelEvidence.models[0].anchorSource,'authorized normal DEGIRO handset observation');
assert.equal(getV2().otcModelEvidence.models[0].issuerTermsVerified,false);
assert.equal(getV2().operationalEvidence.allDirectionsVerified,false);
// Corrupt newest receipt and rejected fresh manual evidence do not suppress a valid earlier source.
state.clear();
handsetRow=[{digest:'f'.repeat(64),payload:'{broken json'},validHandset];
await run();
assert.equal(getV2().otcModelEvidence.models.length,1);
state.clear();
const oldOwnerRows=ownerRows;
const rejectedRecent={...owner,quoteDisplayedAt:'2026-12-11T11:06:00Z',recordedAt:'2026-12-11T11:07:00Z',tradeApproved:true};
ownerRows=[{key:'rejected-fresh',at:Date.parse(rejectedRecent.recordedAt)/1000,payload:JSON.stringify(rejectedRecent)},...oldOwnerRows];
handsetRow=validHandset;
await run();
assert.equal(getV2().otcModelEvidence.models.length,1,'an invalid recent screenshot must not suppress a valid normal receipt');
assert.equal(getV2().otcModelEvidence.models[0].issuerTermsVerified,false);
ownerRows=oldOwnerRows;
// A stale original must remain blocked even when a later unrelated receipt exists.
state.clear();
handsetRow=[await signedHand({...hand,receivedAt:'2026-12-11T11:08:00Z',isins:[],results:[]}),await signedHand({...hand,receivedAt:'2026-12-11T10:20:00Z'})];
await run();
assert.equal(getV2().otcModelEvidence.models.length,0);
handsetRow=validHandset;
state.clear();handsetRow={...handsetRow,digest:'0'.repeat(64)};await run();assert.equal(getV2().otcModelEvidence.models.length,0);
state.clear();hand.results[0].observation.fields['KO-Schwelle']='4090';handsetRow=await signedHand(hand);await run();assert.equal(getV2().otcModelEvidence.models.length,0);
handsetRow=null;
ownerRows=[];ownerUnconfirmed=false;
function v2Day(d,vals){const record={schema:'backward-learning-v2',day:d,slots:Array.from({length:12},(_,i)=>({at:Date.parse(d+'T08:00:00Z')+i*30*MIN,source:'biquote/1m',regime:'uptrend',sides:{LONG:{state:'paired',results:vals.map(v=>({e:1,n:v,s:v,k:0,exit:'time'})),benchmark:{e:1,n:1,s:1,k:0}},SHORT:{state:'no-eligible-product'}}}))};state.set(k('v2',dayKey(d)),JSON.stringify(record))}
state.clear();gapAt=null;alt='none';
for(const d of dates('2026-12-10',10))v2Day(d,[-2,5,1,1,1,1,1,1,1,1]);
now=Date.parse('2026-12-21T15:58:00Z');await run();v=getV2();let c=v.cohorts['LONG/uptrend'];assert.equal(c.frozen.arm,'ema-adx-dmi');assert.equal(c.final,null);assert.equal(c.holdoutSlots,0);
for(const d of dates('2026-12-22',10))v2Day(d,[0,5,100,100,100,100,100,100,100,100]);
now=Date.parse('2027-01-04T15:58:00Z');await run();v=getV2();c=v.cohorts['LONG/uptrend'];assert.equal(c.frozen.arm,'ema-adx-dmi');assert.equal(c.final.status,'historically-superior-model-candidate');assert.equal(c.final.realTradingApproved,false);
for(const d of dates('2027-01-05',5))v2Day(d,[1,-2,100,100,100,100,100,100,100,100]);
now=Date.parse('2027-01-11T15:58:00Z');await run();c=getV2().cohorts['LONG/uptrend'];assert.equal(c.drift.status,'degraded');
now=Date.parse('2027-01-12T15:58:00Z');await run();c=getV2().cohorts['LONG/uptrend'];assert.equal(c.phase,'development');assert.equal(c.cycleStart,'2027-01-12');assert.equal(c.history.length,1);assert.equal(c.devSlots,0);
console.log('PASS V2: independent slots, all ten arms, eight regimes/sides, source fallback, late quarantine, interpolation noncausal, freeze/holdout, drift and fresh cycle, zero orders.');

// At 16:10 only 15:30 could use the 15:28 anchor. Never count 15:00.
ownerRows=[];handsetRow=null;ownerUnconfirmed=false;short=true;
await initialize();now=Date.parse('2026-12-10T16:10:00Z');await run();
assert.equal(getV2().operationalEvidence.sides.SHORT.consecutiveCompleteHours,0,'late first anchor');
assert.equal(getV2().operationalEvidence.sides.SHORT.researchModelConsecutiveHours,0);
for(const missing of ['15:35','16:05']){
  await initialize();gapAt=Date.parse('2026-12-10T'+missing+':00Z');await run();
  assert.equal(getV2().operationalEvidence.sides.SHORT.consecutiveCompleteHours,0);
}
for(const change of ['legacy','duplicate','mixed','shift']){
  await initialize();await run();
  const date='2026-12-10',day=readDay(date),h=day.hourReceipts.at(-1),side=h.sides.SHORT;
  assert.equal(side.closedTimes.length,2);
  if(change==='legacy')delete h.fullPair;
  if(change==='duplicate')side.closedTimes[1]=side.closedTimes[0];
  if(change==='mixed')side.modelEvidence='owner-screenshot-otc-model';
  if(change==='shift')side.closedTimes=side.closedTimes.map(t=>t+30*MIN);
  state.set(k('v2',dayKey(date)),JSON.stringify(day));
  now=Date.parse('2026-12-10T17:58:00Z');await run();
  assert.equal(getV2().operationalEvidence.sides.SHORT.consecutiveCompleteHours,1,change);
}
now=Date.parse('2026-12-11T08:10:00Z');await run();
assert.equal(getV2().operationalEvidence.sides.SHORT.consecutiveCompleteHours,0);
const freshLong=async(mode)=>{
 state.clear();future=false;gap=false;gapAt=null;alt='none';shockAt=null;ownerRows=[];handsetRow=null;
 now=Date.parse('2026-12-10T16:58:00Z');
 const day=dayAt(now),minute=Date.parse('2026-12-10T15:29:00Z'),id='DE000TEST009',key='a'.repeat(64),receipt='b'.repeat(64);
 const checked=minute-10*MIN,anchor={schema:'classic-live-long-pair-v1',key,receipt,inputSha:key,ledgerSha:receipt,observedAt:minute+35000,minute,gold:3800,goldSource:'https://api.gold-api.com/price/XAU',goldAt:minute+20000,usdEur:.92,fxAt:minute+25000,fxSource:'BiQuote EUR/USD',ids:[id]};
 const terms={direction:'LONG',currency:'EUR',underlying:'XAU/USD',contractClockVersion:2,ko:3500,strike:3500,ratio:.1,checked,validBefore:null,termsBasis:'dated-issuer',termsDate:day};
 if(mode==='changed-list')anchor.receipt='0'.repeat(64);
 if(mode==='late-fx')anchor.fxAt-=30000;
 if(mode==='barrier'){shock='ko';shockAt=checked+2*MIN;}
 if(mode==='old-terms')terms.termsDate='2026-12-09';
 const packet={scope:'handset-membership-model-only',realOrders:false,executable:false,listReferenceAt:new Date(checked-MIN).toISOString(),items:[{isin:id,state:'issuer-terms-unconfirmed'}],modelTermsRecovery:{key,receipt,terms:{[id]:terms}},learningLongPair:anchor};
 bridgeFixture={day,at:checked,state:'no-eligible-model',payload:JSON.stringify(packet)};
 await run();const slots=readDay(day).slots.filter(x=>x.sides.LONG.state==='paired');
 if(mode==='good'){assert.ok(slots.length>0);assert.ok(slots.every(x=>x.at>anchor.observedAt&&x.sides.LONG.knownAt===anchor.observedAt&&x.sides.LONG.results.length===10));}
 else assert.equal(slots.length,0);
};
for(const mode of ['good','changed-list','late-fx','barrier','old-terms'])await freshLong(mode);
