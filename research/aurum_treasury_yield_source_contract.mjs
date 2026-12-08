/* One-time contract for the official U.S. Treasury 10-year par-yield archive.
 * Research-only and fail-closed. It never downloads data, opens the holdout,
 * treats a current archive as a historical vintage, or emits a trade signal.
 */
import {createHash, createPublicKey, verify} from 'node:crypto';

const VERSION = 'aurum-treasury-yield-source-contract-v1';
const SOURCE_KEY = 'TREASURY_10Y';
const SERIES_ID = 'DAILY_TREASURY_PAR_YIELD_CURVE_10Y';
const UNIT = 'BASIS_POINTS';
const ARCHIVE_URL = 'https://home.treasury.gov/system/files/276/yield-curve-rates-1990-2024.csv';
const LANDING_URL = 'https://home.treasury.gov/interest-rates-data-csv-archive/';
const FEED_URL = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value=2024';
const LICENSE_METADATA_URL = 'https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates';
const LICENSE_ID = 'CC0-1.0';
const HOLDOUT_CUTOFF = '2025-01-01';
const SHA = /^[0-9a-f]{64}$/;
const PAYLOAD_KEYS = ['version','sourceKey','seriesId','unit','archiveUrl','landingUrl','feedUrl',
  'licenseMetadataUrl','licenseId','rightsMetadataSha','holdoutPlanSha','fetchedAt','contentSha',
  'contentBytes','rowProjectionSha','syntheticFixture','rows'];
const ROW_KEYS = ['day','tenYearBasisPoints'];
const CONFIG_KEYS = ['rightsMetadataSha','holdoutPlanSha','witnessPublicKey','witnessKeySha',
  'rightsAccepted','oneTimeCollectionAccepted','syntheticFixture'];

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
  if (!exact(payload, PAYLOAD_KEYS)) throw Error('unexpected source receipt field');
  return Buffer.from(canonical(payload), 'utf8');
}
function blocked(reason = 'treasury_source_receipt_not_accepted') {
  return {version: VERSION, status: 'WAIT', action: 'WAIT', tradeAction: null,
    productionEligible: false, holdoutOpened: false, intradayFactor: false,
    historicalVintageVerified: false, calibrationEligible: false, reason};
}
function validateConfig(config) {
  if (!exact(config, CONFIG_KEYS) || typeof config.syntheticFixture !== 'boolean' ||
    config.rightsAccepted !== true || config.oneTimeCollectionAccepted !== true ||
    !SHA.test(config.rightsMetadataSha || '') || !SHA.test(config.holdoutPlanSha || '') ||
    !SHA.test(config.witnessKeySha || '') || typeof config.witnessPublicKey !== 'string' ||
    config.witnessPublicKey.length > 8192 ||
    hash(Buffer.from(config.witnessPublicKey, 'utf8')) !== config.witnessKeySha)
    throw Error('unaccepted source config');
}
function authenticate(envelope, config) {
  if (!envelope || !exact(envelope, ['payload','payloadSha','signature']) ||
    !SHA.test(envelope.payloadSha || '') || typeof envelope.signature !== 'string' ||
    envelope.signature.length > 8192) throw Error('bad source envelope');
  const bytes = payloadBytes(envelope.payload);
  if (hash(bytes) !== envelope.payloadSha) throw Error('source digest mismatch');
  const key = createPublicKey(config.witnessPublicKey);
  if (key.asymmetricKeyType !== 'rsa' || (key.asymmetricKeyDetails?.modulusLength || 0) < 2048 ||
    !verify('RSA-SHA256', bytes, key, Buffer.from(envelope.signature, 'base64')))
    throw Error('source witness mismatch');
  return envelope.payload;
}
function validatePayload(payload, config, now) {
  if (payload.version !== VERSION || payload.sourceKey !== SOURCE_KEY || payload.seriesId !== SERIES_ID ||
    payload.unit !== UNIT || payload.archiveUrl !== ARCHIVE_URL || payload.landingUrl !== LANDING_URL ||
    payload.feedUrl !== FEED_URL || payload.licenseMetadataUrl !== LICENSE_METADATA_URL ||
    payload.licenseId !== LICENSE_ID || payload.rightsMetadataSha !== config.rightsMetadataSha ||
    payload.holdoutPlanSha !== config.holdoutPlanSha || payload.syntheticFixture !== config.syntheticFixture ||
    !Number.isSafeInteger(payload.fetchedAt) || payload.fetchedAt > now ||
    !SHA.test(payload.contentSha || '') || !SHA.test(payload.rowProjectionSha || '') ||
    !Number.isSafeInteger(payload.contentBytes) || payload.contentBytes < 1 || payload.contentBytes > 20_000_000 ||
    !Array.isArray(payload.rows) || payload.rows.length < 2 || payload.rows.length > 366)
    throw Error('source binding mismatch');
  if (hash(Buffer.from(canonical(payload.rows), 'utf8')) !== payload.rowProjectionSha)
    throw Error('row projection digest mismatch');
  let prior = '';
  for (const row of payload.rows) {
    if (!exact(row, ROW_KEYS) || row.day < '2024-01-01' || row.day >= HOLDOUT_CUTOFF ||
      row.day <= prior || !Number.isSafeInteger(row.tenYearBasisPoints) ||
      row.tenYearBasisPoints < 1 || row.tenYearBasisPoints > 2_000)
      throw Error('invalid development row');
    const weekday = new Date(parseDay(row.day)).getUTCDay();
    if (weekday < 1 || weekday > 5) throw Error('non-business development row');
    prior = row.day;
  }
  return {firstDay: payload.rows[0].day, lastDay: payload.rows.at(-1).day};
}
function verifyTreasuryYieldSourceReceipt(envelope, config, now) {
  try {
    validateConfig(config);
    if (!Number.isSafeInteger(now)) throw Error('invalid verifier time');
    const payload = authenticate(envelope, config);
    const range = validatePayload(payload, config, now);
    return {...blocked('current_archive_is_not_a_historical_vintage'),
      status: config.syntheticFixture ? 'SYNTHETIC_TEST_ONLY' : 'ACCEPTED_CURRENT_ARCHIVE_RECEIPT_ONLY',
      sourceKey: SOURCE_KEY, seriesId: SERIES_ID, unit: UNIT, licenseId: LICENSE_ID,
      receiptSha: envelope.payloadSha, contentSha: payload.contentSha, fetchedAt: payload.fetchedAt,
      contentBytes: payload.contentBytes, rowsAccepted: payload.rows.length,
      firstDay: range.firstDay, lastDay: range.lastDay,
      timingClass: 'CURRENTLY_PUBLISHED_HISTORICAL_DAILY_CONTEXT_ONLY',
      availability: 'receipt_time_only_no_retroactive_as_of_claim',
      warning: 'Official CC0 historical values are accepted only as a current snapshot; they are not a dated vintage or historical receipt minute.'};
  } catch {
    return blocked();
  }
}

export {VERSION, SOURCE_KEY, SERIES_ID, UNIT, ARCHIVE_URL, LANDING_URL, FEED_URL,
  LICENSE_METADATA_URL, LICENSE_ID, HOLDOUT_CUTOFF, canonical, payloadBytes,
  verifyTreasuryYieldSourceReceipt};
