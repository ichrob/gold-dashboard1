import assert from 'node:assert/strict';
import {createHash, generateKeyPairSync, sign} from 'node:crypto';
import {canonical, payloadBytes as manifestBytes} from './aurum_board_archive_manifest.mjs';
import {VERSION, SOURCE_KEY, SERIES_ID, UNIT, projectionBytes, receiptSha,
  deriveManifestBoundContext} from './aurum_board_archive_projection.mjs';

let assertions = 0;
const ok = (actual, expected) => { assert.equal(actual, expected); assertions++; };
const sha = value => createHash('sha256').update(value).digest('hex');
const H = char => char.repeat(64);
const keys = () => generateKeyPairSync('rsa', {modulusLength: 2048});
const manifestKeys = keys(), projectionKeys = keys(), otherKeys = keys();
const manifestPem = manifestKeys.publicKey.export({type: 'spki', format: 'pem'});
const projectionPem = projectionKeys.publicKey.export({type: 'spki', format: 'pem'});
const dates = ['2024-11-25','2024-12-02'];
const collectedAt = Date.parse('2024-12-10T12:00:00Z');
const manifestConfig = {
  sourceRightsSha: H('1'), calendarSha: sha(Buffer.from(canonical(dates), 'utf8')), calendarDates: dates,
  holdoutPlanSha: H('3'), witnessPublicKey: manifestPem,
  witnessKeySha: sha(Buffer.from(manifestPem, 'utf8')), rightsAccepted: true,
  independentCalendarAccepted: true, oneTimeCollectionAccepted: true, syntheticFixture: true
};
const config = {
  projectionPublicKey: projectionPem, projectionKeySha: sha(Buffer.from(projectionPem, 'utf8')),
  manifestWitnessKeySha: manifestConfig.witnessKeySha, syntheticFixture: true
};
const micros = value => Math.round(value * 1_000_000);
const valueRows = (start, values) => values.map((value, i) => ({
  day: new Date(Date.parse(start + 'T00:00:00Z') + i * 86_400_000).toISOString().slice(0, 10),
  valueMicros: value === null ? null : micros(value)
}));
function projection(releaseDate, contentSha, values) {
  return {version: VERSION, sourceKey: SOURCE_KEY, seriesId: SERIES_ID, unit: UNIT, releaseDate,
    archiveUrl: `https://www.federalreserve.gov/releases/h10/${releaseDate.replaceAll('-', '')}/`,
    contentSha, collectedAt: Date.parse(releaseDate + 'T00:00:00Z') + 86_400_000,
    syntheticFixture: true, values};
}
function receipt(payload, key = projectionKeys.privateKey) {
  const bytes = projectionBytes(payload), payloadSha = sha(bytes);
  return {payload, payloadSha, signature: sign('RSA-SHA256', bytes, key).toString('base64')};
}
const p1 = projection(dates[0], H('4'), valueRows('2024-11-18', [126.2,126.4,126.1,126.3,126.5]));
const p2 = projection(dates[1], H('5'), valueRows('2024-11-25', [127.2110,127.6435,127.0601,null,126.8114]));
const receipts = [receipt(p1), receipt(p2)];
function manifest(entries = receipts.map((r, i) => ({releaseDate: dates[i], archiveUrl: r.payload.archiveUrl,
  fetchedAt: r.payload.collectedAt, contentSha: r.payload.contentSha, contentBytes: 50000 + i,
  receiptSha: receiptSha(r)})), key = manifestKeys.privateKey) {
  const payload = {version: 'aurum-board-archive-manifest-v1', sourceKey: SOURCE_KEY, seriesId: SERIES_ID,
    rightsUrl: 'https://www.federalreserve.gov/disclaimer.htm',
    archiveBase: 'https://www.federalreserve.gov/releases/h10/', sourceRightsSha: manifestConfig.sourceRightsSha,
    calendarSha: manifestConfig.calendarSha, holdoutPlanSha: manifestConfig.holdoutPlanSha, collectedAt,
    syntheticFixture: true, entries};
  const bytes = manifestBytes(payload), payloadSha = sha(bytes);
  return {payload, payloadSha, signature: sign('RSA-SHA256', bytes, key).toString('base64')};
}
const decisionAt = Date.parse('2024-12-04T12:00:00Z');
const run = (m = manifest(), rs = receipts, c = config, d = decisionAt, n = collectedAt) =>
  deriveManifestBoundContext(m, manifestConfig, rs, c, d, n);

const accepted = run();
ok(accepted.status, 'SYNTHETIC_TEST_ONLY');
ok(accepted.action, 'WAIT');
ok(accepted.productionEligible, false);
ok(accepted.holdoutOpened, false);
ok(accepted.intradayFactor, false);
ok(accepted.archiveRevisionVerified, true);
ok(accepted.observedAvailabilityVerified, false);
ok(accepted.releaseDate, '2024-12-02');
ok(accepted.latestIndexMicros, micros(126.8114));
ok(accepted.missingDailyValues, 1);
ok(Number.isFinite(accepted.weeklyChangeBps), true);
ok(run(manifest(), receipts.slice(0, 1)).status, 'WAIT');
const tamperedValue = structuredClone(receipts); tamperedValue[1].payload.values[0].valueMicros++;
ok(run(manifest(), tamperedValue).status, 'WAIT');
const wrongSignature = [receipts[0], receipt(p2, otherKeys.privateKey)];
ok(run(manifest(), wrongSignature).status, 'WAIT');
const wrongContent = structuredClone(p2); wrongContent.contentSha = H('6');
ok(run(manifest(), [receipts[0], receipt(wrongContent)]).status, 'WAIT');
const wrongSeries = structuredClone(p2); wrongSeries.seriesId = 'DGS10';
ok(run(manifest(), [receipts[0], receipt(wrongSeries)]).status, 'WAIT');
const shortWeek = structuredClone(p2); shortWeek.values = shortWeek.values.map((x, i) => ({...x, valueMicros: i ? null : x.valueMicros}));
ok(run(manifest(), [receipts[0], receipt(shortWeek)]).status, 'WAIT');
const extra = {...p2, extra: true}; assert.throws(() => receipt(extra)); assertions++;
ok(run(manifest(), receipts, {...config, manifestWitnessKeySha: H('7')}).status, 'WAIT');
ok(run(manifest(), receipts, {...config, projectionKeySha: manifestConfig.witnessKeySha}).status, 'WAIT');
ok(run(manifest(), receipts, config, Date.parse('2024-12-02T12:00:00Z')).status, 'WAIT');
ok(run(manifest(), receipts, config, Date.parse('2024-12-20T12:00:00Z'), Date.parse('2024-12-20T12:00:00Z')).status, 'WAIT');
const duplicateManifest = manifest([manifest().payload.entries[0], manifest().payload.entries[0]]);
ok(run(duplicateManifest).status, 'WAIT');
const alteredReceipt = structuredClone(receipts); alteredReceipt[1].signature = alteredReceipt[0].signature;
ok(run(manifest(), alteredReceipt).status, 'WAIT');

console.log(`${assertions} archive-projection assertions passed`);
