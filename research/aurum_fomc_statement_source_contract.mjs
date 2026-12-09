/* One-time manifest verifier for official 2024 FOMC statement pages.
 * Research-only and fail-closed. It never downloads pages, interprets policy,
 * opens the holdout, or emits a signal/order.
 */
import {createHash, createPublicKey, verify} from 'node:crypto';

const VERSION = 'aurum-fomc-statement-source-contract-v1';
const SOURCE_KEY = 'FOMC_STATEMENTS';
const RIGHTS_URL = 'https://www.federalreserve.gov/disclaimer.htm';
const ARCHIVE_URL = 'https://www.federalreserve.gov/newsevents/pressreleases/2024-press-fomc.htm';
const CALENDAR_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm';
const STATEMENT_BASE = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary';
const HOLDOUT_CUTOFF = '2025-01-01T00:00:00Z';
const OFFICIAL_2024_CALENDAR = Object.freeze([
  ['2024-01-31','2024-01-31T19:00:00.000Z'],['2024-03-20','2024-03-20T18:00:00.000Z'],
  ['2024-05-01','2024-05-01T18:00:00.000Z'],['2024-06-12','2024-06-12T18:00:00.000Z'],
  ['2024-07-31','2024-07-31T18:00:00.000Z'],['2024-09-18','2024-09-18T18:00:00.000Z'],
  ['2024-11-07','2024-11-07T19:00:00.000Z'],['2024-12-18','2024-12-18T19:00:00.000Z']
].map(([releaseDay,releaseAt])=>Object.freeze({releaseDay,releaseAt})));
const SHA = /^[0-9a-f]{64}$/;
const PAYLOAD_KEYS = ['version','sourceKey','rightsUrl','archiveUrl','calendarUrl','sourceRightsSha',
  'calendarSha','holdoutPlanSha','collectedAt','syntheticFixture','entries'];
const ENTRY_KEYS = ['releaseDay','releaseAt','statementUrl','fetchedAt','contentSha','contentBytes','receiptSha'];
const CALENDAR_KEYS = ['releaseDay','releaseAt'];
const CONFIG_KEYS = ['sourceRightsSha','calendarSha','calendar','holdoutPlanSha','witnessPublicKey',
  'witnessKeySha','rightsAccepted','independentCalendarAccepted','oneTimeCollectionAccepted','syntheticFixture'];

function exact(value, keys) {
  if (!value || Object.getPrototypeOf(value) !== Object.prototype) return false;
  const actual = Object.keys(value).sort(), expected = [...keys].sort();
  return actual.length === expected.length && actual.every((key, i) => key === expected[i]);
}
function canonical(value) {
  if (value === null) return 'null';
  if (typeof value === 'string' || typeof value === 'boolean') return JSON.stringify(value);
  if (typeof value === 'number') {
    if (!Number.isSafeInteger(value)) throw Error('non-integer canonical value');
    return String(value);
  }
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']';
  if (!value || Object.getPrototypeOf(value) !== Object.prototype) throw Error('non-plain value');
  return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + canonical(value[key])).join(',') + '}';
}
const hash = value => createHash('sha256').update(value).digest('hex');
function parseDay(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error('invalid release day');
  const ms = Date.parse(value + 'T00:00:00Z');
  if (!Number.isSafeInteger(ms) || new Date(ms).toISOString().slice(0, 10) !== value) throw Error('invalid release day');
  return ms;
}
function payloadBytes(payload) {
  if (!exact(payload, PAYLOAD_KEYS)) throw Error('unexpected source receipt field');
  return Buffer.from(canonical(payload), 'utf8');
}
function wait(reason = 'fomc_statement_manifest_not_accepted') {
  return {version: VERSION, status: 'WAIT', action: 'WAIT', tradeAction: null,
    productionEligible: false, holdoutOpened: false, intradayFactor: false,
    calibrationEligible: false, timingClass: 'OFFICIAL_DATED_RELEASE_CONTEXT_ONLY', reason};
}
function validateCalendar(calendar) {
  if (!Array.isArray(calendar) || canonical(calendar) !== canonical(OFFICIAL_2024_CALENDAR))
    throw Error('wrong 2024 FOMC calendar');
  let prior = 0;
  for (const item of calendar) {
    if (!exact(item, CALENDAR_KEYS)) throw Error('unexpected calendar field');
    const day = parseDay(item.releaseDay), at = Date.parse(item.releaseAt);
    if (!Number.isSafeInteger(at) || !item.releaseAt.endsWith('Z') ||
      new Date(at).toISOString() !== item.releaseAt || at <= day || at >= day + 86_400_000 ||
      at <= prior || item.releaseDay < '2024-01-01' || item.releaseDay >= '2025-01-01')
      throw Error('invalid release calendar');
    // Official 2024 statement pages specify 2:00 p.m. ET: 18:00 UTC in EDT,
    // 19:00 UTC in EST. The independent calendar must bind one of those times.
    const hour = new Date(at).getUTCHours();
    if (hour !== 18 && hour !== 19) throw Error('unexpected FOMC release hour');
    prior = at;
  }
}
function validateConfig(config) {
  if (!exact(config, CONFIG_KEYS) || typeof config.syntheticFixture !== 'boolean' ||
    config.rightsAccepted !== true || config.independentCalendarAccepted !== true ||
    config.oneTimeCollectionAccepted !== true ||
    ![config.sourceRightsSha,config.calendarSha,config.holdoutPlanSha,config.witnessKeySha].every(x=>SHA.test(x||'')) ||
    typeof config.witnessPublicKey !== 'string' || config.witnessPublicKey.length > 8192 ||
    hash(Buffer.from(config.witnessPublicKey,'utf8')) !== config.witnessKeySha)
    throw Error('unaccepted source config');
  validateCalendar(config.calendar);
  if (hash(Buffer.from(canonical(config.calendar),'utf8')) !== config.calendarSha)
    throw Error('calendar digest mismatch');
}
function authenticate(envelope, config) {
  if (!envelope || !exact(envelope,['payload','payloadSha','signature']) || !SHA.test(envelope.payloadSha||'') ||
    typeof envelope.signature !== 'string' || envelope.signature.length > 8192) throw Error('bad source envelope');
  const bytes=payloadBytes(envelope.payload);
  if (hash(bytes)!==envelope.payloadSha) throw Error('source digest mismatch');
  const key=createPublicKey(config.witnessPublicKey);
  if (key.asymmetricKeyType!=='rsa' || (key.asymmetricKeyDetails?.modulusLength||0)<2048 ||
    !verify('RSA-SHA256',bytes,key,Buffer.from(envelope.signature,'base64'))) throw Error('source witness mismatch');
  return envelope.payload;
}
function validatePayload(payload,config,now) {
  if (payload.version!==VERSION || payload.sourceKey!==SOURCE_KEY || payload.rightsUrl!==RIGHTS_URL ||
    payload.archiveUrl!==ARCHIVE_URL || payload.calendarUrl!==CALENDAR_URL ||
    payload.sourceRightsSha!==config.sourceRightsSha || payload.calendarSha!==config.calendarSha ||
    payload.holdoutPlanSha!==config.holdoutPlanSha || payload.syntheticFixture!==config.syntheticFixture ||
    !Number.isSafeInteger(payload.collectedAt) || payload.collectedAt>now ||
    !Array.isArray(payload.entries) || payload.entries.length!==config.calendar.length)
    throw Error('source binding mismatch');
  let totalContentBytes=0;
  const accepted=[];
  for(let i=0;i<payload.entries.length;i++){
    const entry=payload.entries[i], scheduled=config.calendar[i];
    if(!exact(entry,ENTRY_KEYS) || entry.releaseDay!==scheduled.releaseDay || entry.releaseAt!==scheduled.releaseAt)
      throw Error('release identity mismatch');
    const at=Date.parse(entry.releaseAt), ymd=entry.releaseDay.replaceAll('-','');
    if(at>=Date.parse(HOLDOUT_CUTOFF) || entry.statementUrl!==STATEMENT_BASE+ymd+'a.htm' ||
      !Number.isSafeInteger(entry.fetchedAt) || entry.fetchedAt<at || entry.fetchedAt>payload.collectedAt ||
      !SHA.test(entry.contentSha||'') || !SHA.test(entry.receiptSha||'') ||
      !Number.isSafeInteger(entry.contentBytes) || entry.contentBytes<1 || entry.contentBytes>2_000_000)
      throw Error('statement evidence invalid');
    totalContentBytes+=entry.contentBytes;
    if(totalContentBytes>16_000_000) throw Error('manifest resource bound exceeded');
    accepted.push({...entry});
  }
  return {accepted,totalContentBytes};
}
function verifyFomcStatementSource(envelope,config,now){
  try{
    validateConfig(config);
    if(!Number.isSafeInteger(now)) throw Error('invalid verifier time');
    const payload=authenticate(envelope,config),result=validatePayload(payload,config,now);
    return {...wait('dated_release_source_only'),
      status:config.syntheticFixture?'SYNTHETIC_TEST_ONLY':'ACCEPTED_DATED_RELEASE_MANIFEST_ONLY',
      sourceKey:SOURCE_KEY,manifestSha:envelope.payloadSha,entries:result.accepted,
      totalContentBytes:result.totalContentBytes,
      warning:'Official release timestamps are not independent historical receipt times; no sentiment, price reaction or trade signal is inferred.'};
  }catch{return wait();}
}

export {VERSION,SOURCE_KEY,RIGHTS_URL,ARCHIVE_URL,CALENDAR_URL,STATEMENT_BASE,HOLDOUT_CUTOFF,
  OFFICIAL_2024_CALENDAR,canonical,payloadBytes,verifyFomcStatementSource};
