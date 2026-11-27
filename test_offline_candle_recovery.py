import copy
import unittest
from offline_candle_recovery import HOUR, hourly_from_ticks, original_hourly_archive
from offline_dmi_checkpoint import seed_dmi, resume_dmi, research_result

START = 500000 * HOUR
NOW = START + 64 * HOUR


def evidence(start, count):
    return dict(startMs=start, endMs=start + count * HOUR, instrument="XAU/USD",
                quoteSide="bid", source="synthetic-test-source", archiveRef="fixture",
                coverageRef="synthetic complete event sequence", rightsRef="synthetic fixture",
                coverageVerified=True, rightsVerified=True)


def tick(at, seq, price):
    return dict(atMs=at, sequence=seq, price=price, instrument="XAU/USD",
                quoteSide="bid", source="synthetic-test-source", estimated=False)


def bars(start, n):
    result = []
    for i in range(n):
        p = 2000 + (i % 7) - (i % 3)
        result.append(dict(openTime=start+i*HOUR, open=p, high=p+2, low=p-2,
                           close=p+0.5, instrument="XAU/USD", quoteSide="bid",
                           source="synthetic-test-source", estimated=False,
                           isOpen=False, providerNative=True))
    return result


class OfflineRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.e = dict(evidence(START, 2), firstSequence=10, lastSequence=14)
        self.t = [tick(START+1, 10, 2000), tick(START+1, 11, 2010),
                  tick(START+99, 12, 1990), tick(START+HOUR+5, 13, 2020),
                  tick(START+HOUR+9, 14, 2030)]

    def test_tick_ohlc_and_no_mutation(self):
        old = copy.deepcopy(self.t)
        r = hourly_from_ticks(self.t, self.e, now_ms=NOW)
        self.assertEqual(self.t, old)
        self.assertEqual([r["bars"][0][k] for k in ("open","high","low","close")],
                         [2000,2010,1990,1990])
        self.assertEqual(r["bars"][1]["close"],2030)
        self.assertEqual(r["bars"][0]["firstTickAt"],START+1)
        self.assertFalse(r["providerNative"])
        self.assertFalse(r["tradeApproved"])

    def test_missing_tick_duplicate_order_and_empty_hour(self):
        for ts in (self.t[:2]+self.t[3:], self.t+[self.t[-1]],
                   list(reversed(self.t)), self.t[:3]):
            with self.subTest(ts=ts), self.assertRaises(ValueError):
                hourly_from_ticks(ts,self.e,now_ms=NOW)

    def test_no_unverified_rights_or_coverage(self):
        for key in ("rightsVerified","coverageVerified","coverageRef","rightsRef"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                hourly_from_ticks(self.t,dict(self.e,**{key:False}),now_ms=NOW)

    def test_mixed_or_invalid_ticks(self):
        for patch in ({"source":"other"},{"instrument":"GC"},
                      {"quoteSide":"ask"},{"estimated":True},
                      {"price":float("nan")},{"atMs":self.e["endMs"]}):
            ts=copy.deepcopy(self.t)
            ts[0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                hourly_from_ticks(ts,self.e,now_ms=NOW)

    def test_unclosed_and_sequence_bound(self):
        with self.assertRaises(ValueError):
            hourly_from_ticks(self.t,self.e,now_ms=START+HOUR)
        with self.assertRaises(ValueError):
            hourly_from_ticks(self.t,dict(self.e,firstSequence=9),now_ms=NOW)

    def test_archive_exact_preservation(self):
        rows=bars(START,2)
        r=original_hourly_archive(rows,self.e,now_ms=NOW)
        self.assertEqual(rows,r["bars"])
        self.assertIsNot(rows[0],r["bars"][0])
        self.assertFalse(r["tradeApproved"])

    def test_archive_rejects_invalid(self):
        for patch in ({"isOpen":True},{"providerIsOpen":True},{"providerNative":False},
                      {"openTime":START+HOUR},{"low":9000},
                      {"high":float("inf")},{"estimated":True}):
            rows=bars(START,2)
            rows[0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                original_hourly_archive(rows,self.e,now_ms=NOW)

    def test_checkpoint_matches_fixed_anchor_full_replay(self):
        rows=bars(START,40)
        a=seed_dmi(rows[:30],evidence(START,30),now_ms=NOW)
        b=resume_dmi(a,rows[30:],evidence(START+30*HOUR,10),now_ms=NOW)
        full=seed_dmi(rows,evidence(START,40),now_ms=NOW)
        for key in ("tr","plus","minus","adx"):
            self.assertAlmostEqual(getattr(b,key),getattr(full,key),places=12)
        self.assertFalse(research_result(b,calculated_at=NOW)["tradeApproved"])

    def test_checkpoint_rejects_gap(self):
        rows=bars(START,40)
        a=seed_dmi(rows[:30],evidence(START,30),now_ms=NOW)
        with self.assertRaises(ValueError):
            resume_dmi(a,rows[31:],evidence(START+31*HOUR,9),now_ms=NOW)

    def test_checkpoint_rejects_corrupt_state(self):
        from dataclasses import replace
        rows=bars(START,40)
        a=seed_dmi(rows[:30],evidence(START,30),now_ms=NOW)
        for patch in ({"previous_low":0},{"previous_high":float("inf")},
                      {"previous_close":float("nan")},{"anchor_ms":START+HOUR*29},
                      {"anchor_ms":START+1},{"original_archive_refs":()},
                      {"plus":a.tr+1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                resume_dmi(replace(a,**patch),rows[30:],
                           evidence(START+30*HOUR,10),now_ms=NOW)

    def test_insufficient_warmup(self):
        with self.assertRaises(ValueError):
            seed_dmi(bars(START,12),evidence(START,12),now_ms=NOW)


if __name__ == "__main__":
    unittest.main()
