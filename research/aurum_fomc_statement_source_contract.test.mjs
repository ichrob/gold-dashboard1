import assert from 'node:assert/strict';
import {createHash,generateKeyPairSync,sign} from 'node:crypto';
import {VERSION,SOURCE_KEY,RIGHTS_URL,ARCHIVE_URL,CALENDAR_URL,STATEMENT_BASE,canonical,payloadBytes,
  verifyFomcStatementSource} from './aurum_fomc_statement_source_contract.mjs';

let assertions=0;const ok=(actual,expected)=>{assert.equal(actual,expected);assertions++;};
const sha=value=>createHash('sha256').update(value).digest('hex');
const H=char=>char.repeat(64);
const witness=generateKeyPairSync('rsa',{modulusLength:2048});
const other=generateKeyPairSync('rsa',{modulusLength:2048});
const publicKey=witness.publicKey.export({type:'spki',format:'pem'});
const calendar=[
  ['2024-01-31','2024-01-31T19:00:00.000Z'],['2024-03-20','2024-03-20T18:00:00.000Z'],
  ['2024-05-01','2024-05-01T18:00:00.000Z'],['2024-06-12','2024-06-12T18:00:00.000Z'],
  ['2024-07-31','2024-07-31T18:00:00.000Z'],['2024-09-18','2024-09-18T18:00:00.000Z'],
  ['2024-11-07','2024-11-07T19:00:00.000Z'],['2024-12-18','2024-12-18T19:00:00.000Z']
].map(([releaseDay,releaseAt])=>({releaseDay,releaseAt}));
const config={sourceRightsSha:H('1'),calendarSha:sha(Buffer.from(canonical(calendar),'utf8')),calendar,
  holdoutPlanSha:H('2'),witnessPublicKey:publicKey,witnessKeySha:sha(Buffer.from(publicKey,'utf8')),
  rightsAccepted:true,independentCalendarAccepted:true,oneTimeCollectionAccepted:true,syntheticFixture:true};
const collectedAt=Date.parse('2026-12-09T03:00:00Z');
const entries=calendar.map((x,i)=>({...x,statementUrl:STATEMENT_BASE+x.releaseDay.replaceAll('-','')+'a.htm',
  fetchedAt:Date.parse(x.releaseAt)+1,contentSha:String(i+1).repeat(64).slice(0,64),contentBytes:1000+i,receiptSha:'a'.repeat(64)}));
const payload={version:VERSION,sourceKey:SOURCE_KEY,rightsUrl:RIGHTS_URL,archiveUrl:ARCHIVE_URL,
  calendarUrl:CALENDAR_URL,sourceRightsSha:config.sourceRightsSha,calendarSha:config.calendarSha,
  holdoutPlanSha:config.holdoutPlanSha,collectedAt,syntheticFixture:true,entries};
function envelope(value=payload,key=witness.privateKey){const bytes=payloadBytes(value),payloadSha=sha(bytes);
  return {payload:value,payloadSha,signature:sign('RSA-SHA256',bytes,key).toString('base64')}}
const run=(value=payload,c=config,n=collectedAt)=>verifyFomcStatementSource(envelope(value),c,n);
const mutate=(key,value)=>({...payload,[key]:value});
const changeEntry=(index,change)=>entries.map((x,i)=>i===index?{...x,...change}:x);

const accepted=run();
ok(accepted.status,'SYNTHETIC_TEST_ONLY');ok(accepted.action,'WAIT');ok(accepted.tradeAction,null);
ok(accepted.productionEligible,false);ok(accepted.holdoutOpened,false);ok(accepted.intradayFactor,false);
ok(accepted.calibrationEligible,false);ok(accepted.entries.length,8);
ok(accepted.totalContentBytes,entries.reduce((n,x)=>n+x.contentBytes,0));
ok(run(mutate('sourceKey','FOMC_SENTIMENT')).status,'WAIT');
ok(run(mutate('rightsUrl','https://example.invalid/')).status,'WAIT');
ok(run(mutate('entries',changeEntry(0,{statementUrl:STATEMENT_BASE+'20240130a.htm'}))).status,'WAIT');
ok(run(mutate('entries',changeEntry(0,{releaseAt:'2024-01-31T18:00:00.000Z'}))).status,'WAIT');
ok(run(mutate('entries',changeEntry(0,{fetchedAt:Date.parse(calendar[0].releaseAt)-1}))).status,'WAIT');
ok(run(mutate('entries',changeEntry(0,{contentSha:'bad'}))).status,'WAIT');
ok(run(mutate('entries',changeEntry(0,{contentBytes:2_000_001}))).status,'WAIT');
ok(run(mutate('entries',entries.slice(0,7))).status,'WAIT');
ok(run(payload,{...config,rightsAccepted:false}).status,'WAIT');
ok(run(payload,{...config,independentCalendarAccepted:false}).status,'WAIT');
ok(run(payload,{...config,calendarSha:H('3')}).status,'WAIT');
ok(run(payload,{...config,calendar:config.calendar.map((x,i)=>i?x:{...x,releaseAt:'2024-01-31T17:00:00.000Z'})}).status,'WAIT');
ok(verifyFomcStatementSource(envelope(payload,other.privateKey),config,collectedAt).status,'WAIT');
ok(run(payload,config,collectedAt-1).status,'WAIT');
assert.throws(()=>envelope({...payload,extra:true}));assertions++;

console.log(`${assertions} FOMC statement source-contract assertions passed`);
