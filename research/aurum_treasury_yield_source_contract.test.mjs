import assert from 'node:assert/strict';
import {createHash, generateKeyPairSync, sign} from 'node:crypto';
import {VERSION, SOURCE_KEY, SERIES_ID, UNIT, ARCHIVE_URL, LANDING_URL, FEED_URL,
  LICENSE_METADATA_URL, LICENSE_ID, canonical, payloadBytes,
  verifyTreasuryYieldSourceReceipt} from './aurum_treasury_yield_source_contract.mjs';

let assertions = 0;
const ok = (actual, expected) => { assert.equal(actual, expected); assertions++; };
const sha = value => createHash('sha256').update(value).digest('hex');
const H = char => char.repeat(64);
const witness = generateKeyPairSync('rsa', {modulusLength: 2048});
const other = generateKeyPairSync('rsa', {modulusLength: 2048});
const publicKey = witness.publicKey.export({type: 'spki', format: 'pem'});
const config = {rightsMetadataSha: H('1'), holdoutPlanSha: H('2'), witnessPublicKey: publicKey,
  witnessKeySha: sha(Buffer.from(publicKey, 'utf8')), rightsAccepted: true,
  oneTimeCollectionAccepted: true, syntheticFixture: true};
const rows = [
  {day: '2024-12-02', tenYearBasisPoints: 419},
  {day: '2024-12-03', tenYearBasisPoints: 423},
  {day: '2024-12-04', tenYearBasisPoints: 418}
];
const fetchedAt = Date.parse('2026-12-08T12:30:00Z');
function payload(overrides = {}) {
  const value = {version: VERSION, sourceKey: SOURCE_KEY, seriesId: SERIES_ID, unit: UNIT,
    archiveUrl: ARCHIVE_URL, landingUrl: LANDING_URL, feedUrl: FEED_URL,
    licenseMetadataUrl: LICENSE_METADATA_URL, licenseId: LICENSE_ID,
    rightsMetadataSha: config.rightsMetadataSha, holdoutPlanSha: config.holdoutPlanSha,
    fetchedAt, contentSha: H('3'), contentBytes: 1_000_000,
    rowProjectionSha: sha(Buffer.from(canonical(rows), 'utf8')), syntheticFixture: true, rows,
    ...overrides};
  if (Object.hasOwn(overrides, 'rows') && !Object.hasOwn(overrides, 'rowProjectionSha'))
    value.rowProjectionSha = sha(Buffer.from(canonical(value.rows), 'utf8'));
  return value;
}
function envelope(p = payload(), key = witness.privateKey) {
  const bytes = payloadBytes(p), payloadSha = sha(bytes);
  return {payload: p, payloadSha, signature: sign('RSA-SHA256', bytes, key).toString('base64')};
}
const now = Date.parse('2026-12-08T13:00:00Z');
const run = (e = envelope(), c = config, n = now) => verifyTreasuryYieldSourceReceipt(e, c, n);

const accepted = run();
ok(accepted.status, 'SYNTHETIC_TEST_ONLY');
ok(accepted.action, 'WAIT');
ok(accepted.productionEligible, false);
ok(accepted.holdoutOpened, false);
ok(accepted.intradayFactor, false);
ok(accepted.historicalVintageVerified, false);
ok(accepted.calibrationEligible, false);
ok(accepted.rowsAccepted, 3);
ok(accepted.firstDay, '2024-12-02');
ok(accepted.lastDay, '2024-12-04');
ok(accepted.availability, 'receipt_time_only_no_retroactive_as_of_claim');
ok(run(envelope(payload({seriesId: 'DGS10'}))).status, 'WAIT');
ok(run(envelope(payload({licenseId: 'UNKNOWN'}))).status, 'WAIT');
ok(run(envelope(payload({archiveUrl: 'https://example.invalid/archive.csv'}))).status, 'WAIT');
ok(run(envelope(payload({fetchedAt: now + 1}))).status, 'WAIT');
ok(run(envelope(payload({contentBytes: 20_000_001}))).status, 'WAIT');
ok(run(envelope(payload({rowProjectionSha: H('4')}))).status, 'WAIT');
ok(run(envelope(payload({rows: [...rows, {day: '2025-01-02', tenYearBasisPoints: 430}]}))).status, 'WAIT');
ok(run(envelope(payload({rows: [rows[1], rows[0]]}))).status, 'WAIT');
ok(run(envelope(payload({rows: [rows[0], {...rows[1], tenYearBasisPoints: 0}, rows[2]]}))).status, 'WAIT');
ok(run(envelope(), {...config, rightsAccepted: false}).status, 'WAIT');
ok(run(envelope(), {...config, oneTimeCollectionAccepted: false}).status, 'WAIT');
ok(run(envelope(), {...config, rightsMetadataSha: H('5')}).status, 'WAIT');
ok(run(envelope(payload()), config, fetchedAt - 1).status, 'WAIT');
ok(run(envelope(payload(), other.privateKey)).status, 'WAIT');
const extra = {...payload(), extra: true}; assert.throws(() => envelope(extra)); assertions++;

console.log(`${assertions} Treasury source-contract assertions passed`);
