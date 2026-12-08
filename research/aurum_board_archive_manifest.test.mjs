import assert from 'node:assert/strict';
import {createHash, generateKeyPairSync, sign} from 'node:crypto';
import {VERSION, SOURCE_KEY, SERIES_ID, RIGHTS_URL, ARCHIVE_BASE, canonical, payloadBytes,
  verifyBoardArchiveManifest} from './aurum_board_archive_manifest.mjs';

let assertions = 0;
const ok = (value, expected) => { assert.equal(value, expected); assertions++; };
const sha = value => createHash('sha256').update(value).digest('hex');
const H = char => char.repeat(64);
const {publicKey, privateKey} = generateKeyPairSync('rsa', {modulusLength: 2048});
const pem = publicKey.export({type: 'spki', format: 'pem'});
const calendarDates = ['2024-12-02'];
const config = {
  sourceRightsSha: H('1'), calendarSha: sha(Buffer.from(canonical(calendarDates), 'utf8')), calendarDates,
  holdoutPlanSha: H('3'), witnessPublicKey: pem,
  witnessKeySha: sha(Buffer.from(pem, 'utf8')), rightsAccepted: true, independentCalendarAccepted: true,
  oneTimeCollectionAccepted: true, syntheticFixture: true
};
const collectedAt = Date.parse('2024-12-10T12:00:00Z');
const baseEntry = {
  releaseDate: '2024-12-02', archiveUrl: ARCHIVE_BASE + '20241202/',
  fetchedAt: Date.parse('2024-12-03T00:00:00Z'), contentSha: H('4'), contentBytes: 43210, receiptSha: H('5')
};
const basePayload = {
  version: VERSION, sourceKey: SOURCE_KEY, seriesId: SERIES_ID, rightsUrl: RIGHTS_URL, archiveBase: ARCHIVE_BASE,
  sourceRightsSha: config.sourceRightsSha, calendarSha: config.calendarSha, holdoutPlanSha: config.holdoutPlanSha,
  collectedAt, syntheticFixture: true, entries: [baseEntry]
};
function envelope(payload = basePayload, key = privateKey) {
  const bytes = payloadBytes(payload), payloadSha = sha(bytes);
  return {payload, payloadSha, signature: sign('RSA-SHA256', bytes, key).toString('base64')};
}
const run = (payload = basePayload, c = config, now = collectedAt) => verifyBoardArchiveManifest(envelope(payload), c, now);
const mutate = (key, value) => ({...basePayload, [key]: value});
const entry = values => ({...baseEntry, ...values});

const accepted = run();
ok(accepted.status, 'SYNTHETIC_TEST_ONLY');
ok(accepted.productionEligible, false);
ok(accepted.action, 'WAIT');
ok(accepted.holdoutOpened, false);
ok(accepted.entries.length, 1);
ok(accepted.entries[0].fetchedAt, baseEntry.fetchedAt);
ok(accepted.entries[0].usableAt, Date.parse('2024-12-03T00:00:00Z'));
ok(accepted.totalContentBytes, 43210);
ok(run(mutate('sourceKey', 'DGS10')).status, 'WAIT');
ok(run(mutate('seriesId', 'H15/H15/RIFLGFCY10_N.B')).status, 'WAIT');
ok(run(mutate('rightsUrl', 'https://example.invalid/')).status, 'WAIT');
ok(run(mutate('entries', [entry({archiveUrl: ARCHIVE_BASE + '20241209/'})])).status, 'WAIT');
ok(run(mutate('entries', [entry({releaseDate: '2024-12-03', archiveUrl: ARCHIVE_BASE + '20241203/'})])).status, 'WAIT');
ok(run(mutate('entries', [entry({fetchedAt: Date.parse('2024-12-02T23:59:59Z')})])).status, 'WAIT');
ok(run(mutate('entries', [entry({fetchedAt: collectedAt + 1})])).status, 'WAIT');
ok(run(mutate('entries', [entry({releaseDate: '2025-01-06', archiveUrl: ARCHIVE_BASE + '20250106/', fetchedAt: Date.parse('2025-01-07T00:00:00Z')})]), config, Date.parse('2025-01-08T00:00:00Z')).status, 'WAIT');
ok(run(mutate('entries', [entry({contentSha: 'bad'})])).status, 'WAIT');
ok(run(mutate('entries', [entry({contentBytes: 0})])).status, 'WAIT');
ok(run(mutate('entries', [])).status, 'WAIT');
ok(run(mutate('entries', [baseEntry, baseEntry])).status, 'WAIT');
assert.throws(() => envelope({...basePayload, extra: true})); assertions++;
ok(run(basePayload, {...config, rightsAccepted: false}).status, 'WAIT');
ok(run(basePayload, {...config, oneTimeCollectionAccepted: false}).status, 'WAIT');
ok(run(basePayload, {...config, calendarSha: H('2')}).status, 'WAIT');
ok(run(basePayload, {...config, calendarDates: ['2024-12-03']}).status, 'WAIT');
const tampered = envelope(); tampered.payload.entries[0].contentBytes++;
ok(verifyBoardArchiveManifest(tampered, config, collectedAt).status, 'WAIT');
ok(run(basePayload, config, collectedAt - 1).status, 'WAIT');

console.log(`${assertions} archive-manifest assertions passed`);
