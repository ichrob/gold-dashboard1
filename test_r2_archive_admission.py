import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from r2_archive_admission import (
    R2Budget, r2_admission, archive_route, STORAGE_CAP, CLASS_A_CAP, CLASS_B_CAP,
    MAX_PILOT_BYTES,
)


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
        self.budget = R2Budget(self.now, self.now - timedelta(days=5),
                               self.now + timedelta(days=25), 0, 0, 0, True, True)

    def check(self, snapshot=None, **kwargs):
        return r2_admission(self.budget if snapshot is None else snapshot,
                            self.now, **kwargs)

    def test_missing(self):
        self.assertEqual(r2_admission(None, self.now), "usage-unavailable")

    def test_coverage(self):
        for name in ("coverage_verified", "standard_only_verified"):
            self.assertEqual(self.check(replace(self.budget, **{name: False})),
                             "account-coverage-unverified")

    def test_freshness(self):
        for stamp in (self.now - timedelta(minutes=6), self.now + timedelta(seconds=1)):
            self.assertEqual(self.check(replace(self.budget, observed_at=stamp)),
                             "usage-stale-or-period-unknown")
        self.assertEqual(self.check(replace(self.budget, period_end=self.now)),
                         "usage-stale-or-period-unknown")

    def test_invalid(self):
        for n in (-1, True, 1.5):
            self.assertEqual(self.check(class_a=n), "invalid-budget")
        self.assertEqual(self.check(replace(self.budget, observed_at=self.now.replace(tzinfo=None))),
                         "invalid-clock")

    def test_storage(self):
        self.assertEqual(self.check(added_bytes=STORAGE_CAP, class_a=1), "allowed")
        self.assertEqual(self.check(added_bytes=STORAGE_CAP + 1, class_a=1), "storage-cap")
        self.assertEqual(self.check(added_bytes=1), "write-operations-unreserved")
        self.assertEqual(self.check(replace(self.budget, peak_bytes_upper=STORAGE_CAP),
                                    added_bytes=1, class_a=1), "storage-cap")

    def test_operation_caps(self):
        self.assertEqual(self.check(class_a=CLASS_A_CAP, class_b=CLASS_B_CAP), "allowed")
        self.assertEqual(self.check(class_a=CLASS_A_CAP + 1), "class-a-cap")
        self.assertEqual(self.check(class_b=CLASS_B_CAP + 1), "class-b-cap")


class RouteTests(unittest.TestCase):
    def test_no_implicit_migration(self):
        for kind in ("current-market", "unknown", "closed-study-evidence"):
            self.assertEqual(archive_route(kind), "render")
        self.assertEqual(archive_route("reviewed-image", finalized=True,
                                        evaluation_verified=True), "render")

    def test_r2_candidate(self):
        self.assertEqual(archive_route("closed-simulation-evidence", finalized=True,
                                        evaluation_verified=True, r2_reserved=True),
                         "r2-candidate")
        self.assertEqual(archive_route("current-market", finalized=True,
                                        evaluation_verified=True, r2_reserved=True), "render")

    def test_research_pilot(self):
        args = dict(finalized=True, evaluation_verified=True, aiven_ready=True)
        self.assertEqual(archive_route("research-aggregate", payload_bytes=MAX_PILOT_BYTES,
                                        **args), "aiven-pilot-candidate")
        self.assertEqual(archive_route("research-aggregate", payload_bytes=MAX_PILOT_BYTES+1,
                                        **args), "render")

    def test_independent_backup(self):
        self.assertEqual(archive_route("independent-backup", drive_ready=True), "google-drive")
        self.assertEqual(archive_route("independent-backup", r2_reserved=True), "defer-backup")


if __name__ == "__main__":
    unittest.main()
