/* Manifest-bound projection of dated Federal Reserve Board H.10 archive values.
 * Research-only and fail-closed. No network, database, order, or holdout access.
 */
import {createHash, createPublicKey, verify} from 'node:crypto';
import {canonical, verifyBoardArchiveManifest} from './aurum_board_archive_manifest.mjs';

const VERSION = 'aurum-board-archive-projection-v1';
const SOURCE_KEY = 'BROAD_DOLLAR';
const SERIES_ID = 'H10/H10/JRXWTFB_N.B';
const UNIT = 'JAN06=100';
const DAY = 86_400_000;
const SHA = /^[0-9a-f]{64}$/;
const PAYLOAD_KEYS = ['version','sourceKey','seriesId','unit','releaseDate','archiveUrl','contentSha',
  'collectedAt','syntheticFixture','values'];
const VALUE_KEYS = ['day','valueMicros'];
const CONFIG_KEYS = ['projectionPublicKey','projectionKeySha','manifestWitnessKeySha','syntheticFixture'];

function exact(value, keys) {
  if (!value || Object.getPrototypeOf(value) !== Object.prototype) return false;
  const actual = Object.keys(value).sort(), expected = [...keys].sort();
  return actual.length === expected.length && actual.every((key, i) => key === expected[i]);
}
const hash = value => createHash('sha256').update(value).digest('hex');
function parseDay(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw Error('invalid date');
  const ms = Date.parse(value + 'T00:00:00Z');
  if (!Number.isSafeInteger(ms) || new Date(ms).toISOString().slice(0, 10) !== value) throw Error('invalid date');
  return ms;
}
function projectionBytes(payload) {
  if (!exact(payload, PAYLOAD_KEYS)) throw Error('unexpected projection field');
  return Buffer.from(canonical(payload), 'utf8');
}
function receiptSha(receipt) {
  if (!receipt || !exact(receipt, ['payload','payloadSha','signature'])) throw Error('bad projection envelope');
  return hash(Buffer.from(canonical({payloadSha: receipt.payloadSha, signature: receipt.signature}), 'utf8'));
}
function blocked(reason = 'archive_projection_not_accepted') {
  return {version: VERSION, status: 'WAIT', action: 'WAIT', tradeAction: null, productionEligible: false,
    holdoutOpened: false, intradayFactor: false, reason};
}
function validateConfig(config, manifestConfig) {
  if (!exact(config, CONFIG_KEYS) || typeof config.syntheticFixture !== 'boolean' ||
    !SHA.test(config.projectionKeySha || '') || !SHA.test(config.manifestWitnessKeySha || '') ||
    config.manifestWitnessKeySha !== manifestConfig?.witnessKeySha ||
    config.projectionKeySha === config.manifestWitnessKeySha ||
    typeof config.projectionPublicKey !== 'string' || config.projectionPublicKey.length > 8192 ||
    hash(Buffer.from(config.projectionPublicKey, 'utf8')) !== config.projectionKeySha)
    throw Error('invalid independent projection config');
}
function authenticate(receipt, config) {
  if (!receipt || !exact(receipt, ['payload','payloadSha','signature']) || !SHA.test(receipt.payloadSha || '') ||
    typeof receipt.signature !== 'string' || receipt.signature.length > 8192) throw Error('bad projection envelope');
  const bytes = projectionBytes(receipt.payload);
  if (hash(bytes) !== receipt.payloadSha) throw Error('projection digest mismatch');
  const key = createPublicKey(config.projectionPublicKey);
  if (key.asymmetricKeyType !== 'rsa' || (key.asymmetricKeyDetails?.modulusLength || 0) < 2048 ||
    !verify('RSA-SHA256', bytes, key, Buffer.from(receipt.signature, 'base64')))
    throw Error('projection witness mismatch');
  return receipt.payload;
}
function validateProjection(payload, entry, config) {
  if (payload.version !== VERSION || payload.sourceKey !== SOURCE_KEY || payload.seriesId !== SERIES_ID ||
    payload.unit !== UNIT || payload.releaseDate !== entry.releaseDate || payload.archiveUrl !== entry.archiveUrl ||
    payload.contentSha !== entry.contentSha || payload.collectedAt !== entry.fetchedAt ||
    payload.syntheticFixture !== config.syntheticFixture || !Array.isArray(payload.values) || payload.values.length !== 5)
    throw Error('projection binding mismatch');
  const releaseMs = parseDay(payload.releaseDate), first = parseDay(payload.values[0]?.day);
  if (new Date(first).getUTCDay() !== 1 || releaseMs < first + 7 * DAY || releaseMs > first + 9 * DAY)
    throw Error('invalid release week');
  let observed = 0;
  for (let i = 0; i < payload.values.length; i++) {
    const row = payload.values[i];
    if (!exact(row, VALUE_KEYS) || parseDay(row.day) !== first + i * DAY || row.day >= payload.releaseDate ||
      !(row.valueMicros === null || Number.isSafeInteger(row.valueMicros) && row.valueMicros > 0 && row.valueMicros < 1_000_000_000))
      throw Error('invalid projected archive value');
    if (row.valueMicros !== null) observed++;
  }
  if (observed < 2) throw Error('insufficient projected archive values');
  return {releaseMs, first, values: payload.values.filter(row => row.valueMicros !== null)};
}
function deriveManifestBoundContext(manifestEnvelope, manifestConfig, projectionReceipts, config, decisionAt, now) {
  try {
    validateConfig(config, manifestConfig);
    if (!Number.isSafeInteger(decisionAt) || !Number.isSafeInteger(now) || decisionAt > now ||
      !Array.isArray(projectionReceipts)) throw Error('invalid bounded request');
    const manifest = verifyBoardArchiveManifest(manifestEnvelope, manifestConfig, now);
    const expectedStatus = config.syntheticFixture ? 'SYNTHETIC_TEST_ONLY' : 'ACCEPTED_DATED_ARCHIVE_MANIFEST_ONLY';
    if (manifest.status !== expectedStatus || manifest.holdoutOpened !== false || manifest.productionEligible !== false ||
      projectionReceipts.length !== manifest.entries?.length || projectionReceipts.length < 2 || projectionReceipts.length > 200)
      throw Error('manifest not accepted for projection');
    const releases = [];
    for (let i = 0; i < manifest.entries.length; i++) {
      const entry = manifest.entries[i], receipt = projectionReceipts[i];
      if (receiptSha(receipt) !== entry.receiptSha) throw Error('projection receipt not in manifest');
      const payload = authenticate(receipt, config);
      releases.push({...validateProjection(payload, entry, config), entry, payload});
    }
    const due = releases.filter(x => x.entry.usableAt <= decisionAt);
    if (due.length < 2) throw Error('insufficient prior dated releases');
    const current = due.at(-1), prior = due.at(-2);
    if (current.first - prior.first !== 7 * DAY || decisionAt - current.entry.usableAt > 10 * DAY)
      throw Error('stale or nonadjacent release context');
    const latest = current.values.at(-1), previous = prior.values.at(-1), weekStart = current.values[0];
    const status = config.syntheticFixture ? 'SYNTHETIC_TEST_ONLY' : 'DATED_ARCHIVE_CONTEXT_ONLY';
    return {...blocked('dated_archive_macro_context_only'), status, manifestSha: manifest.manifestSha,
      sourceKey: SOURCE_KEY, seriesId: SERIES_ID, unit: UNIT, decisionAt,
      releaseDate: current.payload.releaseDate, modeledEligibleFrom: current.entry.usableAt,
      availability: 'conservative_next_utc_day_after_dated_release', observedAvailabilityVerified: false,
      archiveRevisionVerified: true, latestIndexMicros: latest.valueMicros, latestObservationDate: latest.day,
      priorReleaseIndexMicros: previous.valueMicros,
      weeklyChangeBps: (latest.valueMicros / previous.valueMicros - 1) * 10_000,
      withinPublishedWeekChangeBps: (latest.valueMicros / weekStart.valueMicros - 1) * 10_000,
      missingDailyValues: 5 - current.values.length, calibrated: false};
  } catch {
    return blocked();
  }
}

export {VERSION, SOURCE_KEY, SERIES_ID, UNIT, projectionBytes, receiptSha, deriveManifestBoundContext};
