"""Synthetic delayed-usage tests; no Cloudflare calls or real reservations."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from r2_delayed_usage_reconciliation import CertifiedBaseline, AccountGap, reconcile
from r2_archive_admission import r2_admission, CLASS_A_CAP, STORAGE_CAP


class DelayedUsageTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 15, 19, tzinfo=timezone.utc)
        self.cutoff = self.now - timedelta(minutes=39)
        self.base = CertifiedBaseline(
            self.now.replace(day=1, hour=0, minute=0),
            datetime(2026, 12, 1, tzinfo=timezone.utc), self.cutoff,
            1297, 55, 55, True)
        self.gap = AccountGap(self.cutoff, self.now, 100, 20, 20, True, True)

    def test_contiguous_certified_gap(self):
        reason, snap = reconcile(self.base, self.gap, self.now)
        self.assertEqual(reason, "allowed")
        self.assertEqual(snap.peak_bytes_upper, 1397)
        self.assertEqual(snap.class_a_upper, 75)
        self.assertEqual(snap.class_b_upper, 75)
        self.assertEqual(snap.observed_at, self.now)
        self.assertEqual(r2_admission(snap, self.now, added_bytes=9660285,
                                     class_a=295, class_b=295), "allowed")

    def test_analytics_alone_is_not_certified(self):
        self.assertEqual(reconcile(replace(self.base, independently_certified=False),
                                   self.gap, self.now),
                         ("account-coverage-unverified", None))

    def test_missing_client_coverage(self):
        self.assertEqual(reconcile(self.base, replace(self.gap, all_clients_covered=False),
                                   self.now), ("account-coverage-unverified", None))

    def test_gap_or_overlap_denied(self):
        for minutes in (-1, 1):
            with self.subTest(minutes=minutes):
                self.assertEqual(reconcile(self.base, replace(
                    self.gap, start=self.cutoff + timedelta(minutes=minutes)), self.now),
                    ("gap-or-clock-mismatch", None))

    def test_stale_gap_denied(self):
        self.assertEqual(reconcile(self.base, replace(
            self.gap, through=self.now-timedelta(minutes=6)), self.now),
            ("gap-evidence-stale", None))

    def test_recent_but_uncovered_tail_denied(self):
        self.assertEqual(reconcile(self.base, replace(
            self.gap, through=self.now-timedelta(seconds=1)), self.now),
            ("uncovered-admission-tail", None))

    def test_future_denied(self):
        self.assertEqual(reconcile(self.base, replace(
            self.gap, through=self.now+timedelta(seconds=1)), self.now),
            ("gap-or-clock-mismatch", None))

    def test_caps_preserved(self):
        self.assertEqual(reconcile(replace(self.base, class_a_upper=CLASS_A_CAP),
                                   self.gap, self.now), ("class-a-cap", None))
        self.assertEqual(reconcile(replace(self.base, peak_bytes_upper=STORAGE_CAP),
                                   self.gap, self.now), ("storage-cap", None))

    def test_bad_counts_denied(self):
        for count in (-1, True, 1.5):
            with self.subTest(count=count):
                self.assertEqual(reconcile(self.base, replace(
                    self.gap, class_b_upper=count), self.now), ("invalid-budget", None))

    def test_rollover_requires_reconciliation(self):
        self.assertEqual(reconcile(self.base, self.gap,
            datetime(2026, 12, 1, tzinfo=timezone.utc)), ("billing-period-unverified", None))


if __name__ == "__main__":
    unittest.main()
