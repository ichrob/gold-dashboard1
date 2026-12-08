/* Causal adapter for official Federal Reserve Board H.15/H.10 release snapshots. Research only. */
import {createHash,verify} from 'node:crypto';

const VERSION='aurum-board-macro-v1';
const ZERO_SHA='0'.repeat(64);
const SHA=/^[0-9a-f]{64}$/;
const DAY=86_400_000;
const DISCLAIMER='https://www.federalreserve.gov/disclaimer.htm';
const SOURCES=Object.freeze({
  DGS10:{seriesId:'H15/H15/RIFLGFCY10_N.B',unit:'Percent per year',
    dataUrl:'https://www.federalreserve.gov/datadownload/Choose.aspx?rel=h15',releaseWeekday:null,minNano:-10_000_000_000,maxNano:30_000_000_000,maxLagDays:7},
  BROAD_DOLLAR:{seriesId:'H10/H10/JRXWTFB_N.B',unit:'Index: 1997 Jan 100',
    dataUrl:'https://www.federalreserve.gov/datadownload/Choose.aspx?rel=h10',releaseWeekday:1,minNano:10_000_000_000,maxNano:1_000_000_000_000,maxLagDays:10}
});
const PAYLOAD_KEYS=['version','sourceKey','seriesId','unit','boardDataUrl','boardDisclaimerUrl','packageSha',
  'boardDisclaimerSha','calendarSha','rightsReviewSha','syntheticFixture','rows'];
const ROW_KEYS=['observationDate','valueNano','sealedValueSha','releaseLocalDate','releaseUtcOffsetMinutes',
  'scheduledAt','observedAt','snapshotSha','releaseReceiptSha'];
const CONFIG_KEYS=['sourceKey','expectedPackageSha','boardDisclaimerSha','calendarSha','rightsReviewSha',
  'witnessPublicKey','witnessKeySha','rightsAccepted','independentCalendarAccepted',
  'historicalReleaseArchiveAccepted','holdoutCutoffDate','syntheticFixture'];

function exactKeys(value,keys){
  if(!value||Object.getPrototypeOf(value)!==Object.prototype)return false;
  const a=Object.keys(value).sort(),b=[...keys].sort();
  return a.length===b.length&&a.every((x,i)=>x===b[i]);
}
function canonical(value){
  if(value===null)return 'null';
  if(typeof value==='boolean'||typeof value==='string')return JSON.stringify(value);
  if(typeof value==='number'){if(!Number.isSafeInteger(value))throw Error('non-integer canonical value');return String(value);}
  if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
  if(!value||Object.getPrototypeOf(value)!==Object.prototype)throw Error('non-plain canonical value');
  return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';
}
const sha=value=>createHash('sha256').update(value).digest('hex');
function payloadBytes(payload){
  if(!exactKeys(payload,PAYLOAD_KEYS))throw Error('unexpected payload field');
  return Buffer.from(canonical(payload),'utf8');
}
function parseDay(s){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(s))throw Error('invalid date');
  const ms=Date.parse(s+'T00:00:00Z');
  if(!Number.isSafeInteger(ms)||new Date(ms).toISOString().slice(0,10)!==s)throw Error('invalid date');
  return ms;
}
function wait(reason='board_macro_not_accepted'){
  return {version:VERSION,status:'WAIT',action:'WAIT',tradeAction:null,productionEligible:false,
    timingClass:'DATED_MACRO_RELEASE_ONLY',holdoutOpened:false,reason};
}
function validateConfig(c){
  if(!exactKeys(c,CONFIG_KEYS)||!SOURCES[c.sourceKey]||typeof c.syntheticFixture!=='boolean'||
    c.rightsAccepted!==true||c.independentCalendarAccepted!==true||c.historicalReleaseArchiveAccepted!==true||
    c.holdoutCutoffDate!=='2025-01-01'||![c.expectedPackageSha,c.boardDisclaimerSha,c.calendarSha,
      c.rightsReviewSha,c.witnessKeySha].every(x=>SHA.test(x||''))||
    typeof c.witnessPublicKey!=='string'||c.witnessPublicKey.length>8192||
    sha(Buffer.from(c.witnessPublicKey,'utf8'))!==c.witnessKeySha)throw Error('unaccepted config');
}
function validateEnvelope(envelope,c){
  if(!envelope||!exactKeys(envelope,['payload','payloadSha','signature'])||!SHA.test(envelope.payloadSha||'')||
    typeof envelope.signature!=='string'||envelope.signature.length>8192)throw Error('bad envelope');
  const bytes=payloadBytes(envelope.payload);
  if(sha(bytes)!==envelope.payloadSha||
    !verify('RSA-SHA256',bytes,c.witnessPublicKey,Buffer.from(envelope.signature,'base64')))throw Error('bad signature');
  return envelope.payload;
}
function validatePayload(p,c,decisionAt){
  const source=SOURCES[c.sourceKey];
  if(p.version!==VERSION||p.sourceKey!==c.sourceKey||p.seriesId!==source.seriesId||p.unit!==source.unit||
    p.boardDataUrl!==source.dataUrl||p.boardDisclaimerUrl!==DISCLAIMER||p.packageSha!==c.expectedPackageSha||
    p.boardDisclaimerSha!==c.boardDisclaimerSha||p.calendarSha!==c.calendarSha||
    p.rightsReviewSha!==c.rightsReviewSha||p.syntheticFixture!==c.syntheticFixture||
    !Array.isArray(p.rows)||p.rows.length<1||p.rows.length>100_000||!Number.isSafeInteger(decisionAt))
    throw Error('source binding mismatch');
  const cutoff=parseDay(c.holdoutCutoffDate),development=[],seen=new Set();let sealedHoldoutRows=0,lastKey='';
  for(const row of p.rows){
    if(!exactKeys(row,ROW_KEYS))throw Error('unexpected row field');
    const observationMs=parseDay(row.observationDate),releaseMs=parseDay(row.releaseLocalDate);
    const key=row.releaseLocalDate+'|'+row.observationDate;
    if(key<=lastKey||seen.has(key))throw Error('unordered or duplicate row');lastKey=key;seen.add(key);
    if(row.releaseUtcOffsetMinutes!==-300&&row.releaseUtcOffsetMinutes!==-240)throw Error('invalid eastern offset');
    const scheduledAt=releaseMs+(16*60+15-row.releaseUtcOffsetMinutes)*60_000;
    if(row.scheduledAt!==scheduledAt||!Number.isSafeInteger(row.observedAt)||row.observedAt<scheduledAt||
      row.observedAt>scheduledAt+7*DAY||row.observedAt>decisionAt)throw Error('unaccepted observed release time');
    const weekday=new Date(releaseMs).getUTCDay();
    if(source.releaseWeekday===null?(weekday<1||weekday>5):weekday!==source.releaseWeekday)throw Error('wrong release weekday');
    const lag=(releaseMs-observationMs)/DAY;
    if(!Number.isInteger(lag)||lag<0||lag>source.maxLagDays)throw Error('implausible release lag');
    if(!SHA.test(row.snapshotSha||'')||!SHA.test(row.releaseReceiptSha||''))throw Error('bad release evidence');
    if(observationMs>=cutoff){
      if(row.valueNano!==null||!SHA.test(row.sealedValueSha||'')||row.sealedValueSha===ZERO_SHA)throw Error('holdout value exposed');
      sealedHoldoutRows++;continue;
    }
    if(!Number.isSafeInteger(row.valueNano)||row.valueNano<source.minNano||row.valueNano>source.maxNano||
      row.sealedValueSha!==ZERO_SHA)throw Error('invalid development value');
    development.push({observationDate:row.observationDate,valueNano:row.valueNano,availableAt:row.observedAt,
      snapshotSha:row.snapshotSha,releaseReceiptSha:row.releaseReceiptSha});
  }
  if(!development.length)throw Error('no accepted development rows');
  return {development,sealedHoldoutRows};
}
function buildBoardMacroContext(envelope,config,decisionAt){
  try{
    validateConfig(config);
    const p=validateEnvelope(envelope,config);
    const out=validatePayload(p,config,decisionAt);
    return {version:VERSION,status:config.syntheticFixture?'SYNTHETIC_TEST_ONLY':'ACCEPTED_DATED_MACRO_CONTEXT',
      action:'WAIT',tradeAction:null,productionEligible:false,timingClass:'DATED_MACRO_RELEASE_ONLY',
      holdoutOpened:false,sourceKey:config.sourceKey,seriesId:SOURCES[config.sourceKey].seriesId,
      development:out.development,sealedHoldoutRows:out.sealedHoldoutRows,
      warning:'Not an intraday receipt minute or executable market signal.'};
  }catch(e){return wait();}
}

export {VERSION,ZERO_SHA,SOURCES,DISCLAIMER,canonical,payloadBytes,buildBoardMacroContext};
