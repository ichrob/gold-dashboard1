import assert from 'node:assert/strict';
import test from 'node:test';
import { summarizeClassicControls } from './classic-controls.mjs';

function control(profile, at) { return { key: 'classic-control/' + profile, at }; }

test('eight historical controls cannot count toward the current Zurich day', () => {
  const entries = Array.from({length: 8}, (_, id) => control(id, '2026-12-02T07:45:36.973Z'));
  const asOf = new Date('2026-12-08T21:12:28.107Z');
  assert.deepEqual(summarizeClassicControls(entries, asOf), {
    observed: 8, expected: 8, asOf: asOf.toISOString(),
    sameZurichDay: 0, older: 8, missing: 0, futureDated: 0,
    oldestSourceAt: entries[0].at, latestSourceAt: entries[0].at
  });
});

test('Swiss summer midnight, a future source, and the unrelated study remain distinct', () => {
  const asOf = new Date('2026-07-01T22:02:00Z');
  const entries = [
    control('a', '2026-07-01T21:59:59Z'), control('b', '2026-07-01T22:00:00Z'),
    control('c', '2026-07-01T22:02:01Z'), { key: 'independentIntradayPaper', at: asOf.toISOString() }
  ];
  const report = summarizeClassicControls(entries, asOf);
  assert.deepEqual([report.observed, report.sameZurichDay, report.older, report.missing, report.futureDated],
    [3, 1, 1, 5, 1]);
  assert.equal(summarizeClassicControls([], asOf).missing, 8);
});
