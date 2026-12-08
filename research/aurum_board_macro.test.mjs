import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,ZERO_SHA,SOURCES,DISCLAIMER,payloadBytes,buildBoardMacroContext} from './aurum_board_macro.mjs';

let n=0;const check=(v,m)=>{assert.ok(v,m);n++;};
const hash=b=>createHash('sha256').update(b).digest('hex');
const pair=generateKeyPairSync('rsa',{modulusLength:2048});
const pem=pair.publicKey.export({type:'spki',format:'pem'}).toString();
const ids={expectedPackageSha:'1'.repeat(64),boardDisclaimerSha:'2'.repeat(64),calendarSha:'3'.repeat(64),rightsReviewSha:'4'.repeat(64)};
const config={sourceKey:'DGS10',...ids,witnessPublicKey:pem,witnessKeySha:hash(pem),rightsAccepted:true,
  independentCalendarAccepted:true,historicalReleaseArchiveAccepted:true,holdoutCutoffDate:'2025-01-01',syntheticFixture:true};
const scheduled=(day,offset=-300)=>Date.parse(day+'T00:00:00Z')+(16*60+15-offset)*60_000;
function row(observationDate,releaseLocalDate,valueNano){
  const holdout=observationDate>='2025-01-01';
  return {observationDate,valueNano:holdout?null:valueNano,sealedValueSha:holdout?'9'.repeat(64):ZERO_SHA,
    releaseLocalDate,releaseUtcOffsetMinutes:-300,scheduledAt:scheduled(releaseLocalDate),
    observedAt:scheduled(releaseLocalDate)+60_000,snapshotSha:'5'.repeat(64),releaseReceiptSha:'6'.repeat(64)};
}
const rows=[row('2024-12-30','2024-12-31',4_380_000_000),row('2024-12-31','2025-01-02',4_410_000_000),
  row('2025-01-02','2025-01-03',4_500_000_000)];
const payload={version:VERSION,sourceKey:'DGS10',seriesId:SOURCES.DGS10.seriesId,unit:SOURCES.DGS10.unit,
  boardDataUrl:SOURCES.DGS10.dataUrl,boardDisclaimerUrl:DISCLAIMER,packageSha:ids.expectedPackageSha,
  boardDisclaimerSha:ids.boardDisclaimerSha,calendarSha:ids.calendarSha,rightsReviewSha:ids.rightsReviewSha,
  syntheticFixture:true,rows};
function wrap(p=payload){const b=payloadBytes(p);return {payload:p,payloadSha:hash(b),signature:sign('RSA-SHA256',b,pair.privateKey).toString('base64')};}
const receipt=wrap(),now=scheduled('2025-01-03')+120_000,out=buildBoardMacroContext(receipt,config,now);
check(out.status==='SYNTHETIC_TEST_ONLY','synthetic labelled');
check(out.action==='WAIT'&&out.tradeAction===null&&!out.productionEligible,'never trading');
check(out.timingClass==='DATED_MACRO_RELEASE_ONLY'&&!out.holdoutOpened,'dated context and sealed holdout');
check(out.development.length===2&&out.sealedHoldoutRows===1,'holdout values withheld');
check(out.development[0].availableAt===rows[0].observedAt,'actual observed receipt retained');
check(!JSON.stringify(out).includes('4500000000'),'holdout number not returned');
check(JSON.stringify(buildBoardMacroContext(receipt,config,now))===JSON.stringify(out),'deterministic');
const reject=(r=receipt,c=config,t=now)=>check(buildBoardMacroContext(r,c,t).status==='WAIT','unsafe source rejected');
reject({...receipt,signature:'AAAA'});reject({...receipt,payloadSha:'0'.repeat(64)});
for(const change of [{seriesId:SOURCES.BROAD_DOLLAR.seriesId},{unit:'percent'},{boardDataUrl:'https://example.invalid'},
  {boardDisclaimerUrl:'https://example.invalid'},{packageSha:'0'.repeat(64)},{syntheticFixture:false},{rows:[]}])
  reject(wrap({...payload,...change}));
for(const change of [{rightsAccepted:false},{independentCalendarAccepted:false},{historicalReleaseArchiveAccepted:false},
  {holdoutCutoffDate:'2026-01-01'},{syntheticFixture:false},{witnessKeySha:'0'.repeat(64)}])reject(receipt,{...config,...change});
function changedRow(index,change){const x=rows.map(v=>({...v}));x[index]={...x[index],...change};return wrap({...payload,rows:x});}
for(const change of [{observationDate:'bad'},{releaseLocalDate:'2025-01-04'},{releaseUtcOffsetMinutes:0},
  {scheduledAt:rows[0].scheduledAt+1},{observedAt:rows[0].scheduledAt-1},{observedAt:rows[0].scheduledAt+8*86_400_000},
  {snapshotSha:'bad'},{releaseReceiptSha:'bad'},{valueNano:31_000_000_000},
  {sealedValueSha:'7'.repeat(64)}])reject(changedRow(0,change));
let float=false;try{changedRow(0,{valueNano:1.2});}catch(e){float=true}check(float,'float value rejected canonically');
reject(changedRow(2,{valueNano:4_500_000_000}));reject(changedRow(2,{sealedValueSha:ZERO_SHA}));
const duplicate=[rows[0],{...rows[0]}];reject(wrap({...payload,rows:duplicate}));
const reversed=[rows[1],rows[0]];reject(wrap({...payload,rows:reversed}));
reject(receipt,config,rows[2].observedAt-1);
const h10config={...config,sourceKey:'BROAD_DOLLAR'};
const h10row={...row('2024-12-27','2024-12-30',124_000_000_000),releaseLocalDate:'2024-12-30',
  scheduledAt:scheduled('2024-12-30'),observedAt:scheduled('2024-12-30')+60_000};
const h10payload={...payload,sourceKey:'BROAD_DOLLAR',seriesId:SOURCES.BROAD_DOLLAR.seriesId,unit:SOURCES.BROAD_DOLLAR.unit,
  boardDataUrl:SOURCES.BROAD_DOLLAR.dataUrl,rows:[h10row]};
const h10=buildBoardMacroContext(wrap(h10payload),h10config,now);
check(h10.status==='SYNTHETIC_TEST_ONLY'&&h10.development.length===1,'weekly H10 accepted structurally');
const badH10={...h10row,releaseLocalDate:'2024-12-31',scheduledAt:scheduled('2024-12-31'),observedAt:scheduled('2024-12-31')+60_000};
reject(wrap({...h10payload,rows:[badH10]}),h10config);
let extra=false;try{wrap({...payload,liveSignal:true});}catch(e){extra=true}check(extra,'extra action field rejected');
console.log('AURUM Board macro assertions passed: '+n);
