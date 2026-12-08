/* One-time manifest verifier for dated Federal Reserve Board H.10 release archives.
 * Research-only and fail-closed. It never downloads data, opens the holdout, or emits a signal.
 */
import {createHash, createPublicKey, verify} from 'node:crypto';

const VERSION = 'aurum-board-archive-manifest-v1';
const SOURCE_KEY = 'BROAD_DOLLAR';
const SERIES_ID = 'H10/H10/JRXWTFB_N.B';
const RIGHTS_URL = 'https://www.federalreserve.gov/disclaimer.htm';
const ARCHIVE_BASE = 'https://www.federalreserve.gov/releases/h10/';
const HOLDOUT_CUTOFF = '2025-01-01';
const DAY = 86_400_000;
const SHA = /^[0-9a-f]{64}$/;
const PAYLOAD_KEYS = ['version','sourceKey','seriesId','rightsUrl','archiveBase','sourceRightsSha',
  'calendarSha','holdoutPlanSha','collectedAt','syntheticFixture','entries'];
const ENTRY_KEYS = ['releaseDate','archiveUrl','fetchedAt','contentSha','contentBytes','receiptSha'];
const CONFIG_KEYS = ['sourceRightsSha','calendarSha','calendarDates','holdoutPlanSha','witnessPublicKey','witnessKeySha',
  'rightsAccepted','independentCalendarAccepted','oneTimeCollectionAccepted','syntheticFixture'];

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
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error('invalid date');
  const ms = Date.parse(value + 'T00:00:00Z');
  if (!Number.isSafeInteger(ms) || new Date(ms).toISOString().slice(0, 10) !== value) throw Error('invalid date');
  return ms;
}
function payloadBytes(payload) {
  if (!exact(payload, PAYLOAD_KEYS)) throw Error('unexpected manifest field');
  return Buffer.from(canonical(payload), 'utf8');
}
function wait(reason = 'archive_manifest_not_accepted') {
  return {version: VERSION, status: 'WAIT', action: 'WAIT', tradeAction: null, productionEligible: false,
    timingClass: 'DATED_MACRO_RELEASE_ONLY', holdoutOpened: false, reason};
}
function validateConfig(config) {
  if (!exact(config, CONFIG_KEYS) || typeof config.syntheticFixture !== 'boolean' ||
    config.rightsAccepted !== true || config.independentCalendarAccepted !== true ||
    config.oneTimeCollectionAccepted !== true ||
    ![config.sourceRightsSha, config.calendarSha, config.holdoutPlanSha, config.witnessKeySha].every(x => SHA.test(x || '')) ||
    !Array.isArray(config.calendarDates) || config.calendarDates.length < 1 || config.calendarDates.length > 200 ||
    typeof config.witnessPublicKey !== 'string' || config.witnessPublicKey.length > 8192 ||
    hash(Buffer.from(config.witnessPublicKey, 'utf8')) !== config.witnessKeySha) throw Error('unaccepted config');
  let prior = '';
  for (const date of config.calendarDates) {
    const ms = parseDay(date), weekday = new Date(ms).getUTCDay();
    if (date <= prior || ms >= parseDay(HOLDOUT_CUTOFF) || weekday < 1 || weekday > 5)
      throw Error('invalid accepted release calendar');
    prior = date;
  }
  if (hash(Buffer.from(canonical(config.calendarDates), 'utf8')) !== config.calendarSha)
    throw Error('calendar digest mismatch');
}
function validateEnvelope(envelope, config) {
  if (!envelope || !exact(envelope, ['payload','payloadSha','signature']) || !SHA.test(envelope.payloadSha || '') ||
    typeof envelope.signature !== 'string' || envelope.signature.length > 8192) throw Error('bad envelope');
  const bytes = payloadBytes(envelope.payload);
  if (hash(bytes) !== envelope.payloadSha) throw Error('payload digest mismatch');
  const key = createPublicKey(config.witnessPublicKey);
  if (key.asymmetricKeyType !== 'rsa' || (key.asymmetricKeyDetails?.modulusLength || 0) < 2048 ||
    !verify('RSA-SHA256', bytes, key, Buffer.from(envelope.signature, 'base64'))) throw Error('witness mismatch');
  return envelope.payload;
}
function validatePayload(payload, config, now) {
  if (payload.version !== VERSION || payload.sourceKey !== SOURCE_KEY || payload.seriesId !== SERIES_ID ||
    payload.rightsUrl !== RIGHTS_URL || payload.archiveBase !== ARCHIVE_BASE ||
    payload.sourceRightsSha !== config.sourceRightsSha || payload.calendarSha !== config.calendarSha ||
    payload.holdoutPlanSha !== config.holdoutPlanSha || payload.syntheticFixture !== config.syntheticFixture ||
    !Number.isSafeInteger(payload.collectedAt) || payload.collectedAt > now ||
    !Array.isArray(payload.entries) || payload.entries.length !== config.calendarDates.length) throw Error('manifest binding mismatch');
  const cutoff = parseDay(HOLDOUT_CUTOFF), urls = new Set(), dates = new Set();
  let priorDate = '', totalContentBytes = 0;
  const accepted = [];
  for (let index = 0; index < payload.entries.length; index++) {
    const entry = payload.entries[index];
    if (!exact(entry, ENTRY_KEYS)) throw Error('unexpected archive entry field');
    const releaseMs = parseDay(entry.releaseDate);
    if (releaseMs >= cutoff || entry.releaseDate !== config.calendarDates[index] || entry.releaseDate <= priorDate)
      throw Error('release outside accepted development chronology');
    priorDate = entry.releaseDate;
    const ymd = entry.releaseDate.replaceAll('-', '');
    if (entry.archiveUrl !== ARCHIVE_BASE + ymd + '/' || urls.has(entry.archiveUrl) || dates.has(entry.releaseDate))
      throw Error('archive identity repeated or mismatched');
    urls.add(entry.archiveUrl); dates.add(entry.releaseDate);
    const usableAt = releaseMs + DAY;
    if (!Number.isSafeInteger(entry.fetchedAt) || entry.fetchedAt < usableAt || entry.fetchedAt > payload.collectedAt ||
      !SHA.test(entry.contentSha || '') || !SHA.test(entry.receiptSha || '') ||
      !Number.isSafeInteger(entry.contentBytes) || entry.contentBytes < 1 || entry.contentBytes > 10_000_000)
      throw Error('archive evidence or conservative availability invalid');
    totalContentBytes += entry.contentBytes;
    if (!Number.isSafeInteger(totalContentBytes) || totalContentBytes > 500_000_000) throw Error('manifest resource bound exceeded');
    accepted.push({releaseDate: entry.releaseDate, archiveUrl: entry.archiveUrl, fetchedAt: entry.fetchedAt, usableAt,
      contentSha: entry.contentSha, contentBytes: entry.contentBytes, receiptSha: entry.receiptSha});
  }
  return {accepted, totalContentBytes};
}
function verifyBoardArchiveManifest(envelope, config, now) {
  try {
    validateConfig(config);
    if (!Number.isSafeInteger(now)) throw Error('invalid verifier time');
    const payload = validateEnvelope(envelope, config);
    const result = validatePayload(payload, config, now);
    return {version: VERSION, status: config.syntheticFixture ? 'SYNTHETIC_TEST_ONLY' : 'ACCEPTED_DATED_ARCHIVE_MANIFEST_ONLY',
      action: 'WAIT', tradeAction: null, productionEligible: false, timingClass: 'DATED_MACRO_RELEASE_ONLY',
      holdoutOpened: false, sourceKey: SOURCE_KEY, seriesId: SERIES_ID, manifestSha: envelope.payloadSha,
      entries: result.accepted, totalContentBytes: result.totalContentBytes,
      warning: 'Archive dates are conservative macro context, not historical receipt minutes or executable signals.'};
  } catch {
    return wait();
  }
}

export {VERSION, SOURCE_KEY, SERIES_ID, RIGHTS_URL, ARCHIVE_BASE, HOLDOUT_CUTOFF, canonical, payloadBytes,
  verifyBoardArchiveManifest};
