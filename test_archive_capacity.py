import os
import unittest
from datetime import datetime, timedelta, timezone

from archive_capacity import UPLOAD_HEADROOM, forecast, quota_history
from archive_connect_web import capacity_page


class CapacityTests(unittest.TestCase):
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)

    def readings(self, free, growth):
        return [(self.now-timedelta(days=day), free+day*growth) for day in range(4)]

    def test_measured_runway_to_full_upload_plus_reserve(self):
        rows = self.readings(UPLOAD_HEADROOM+650, 100)
        result = forecast(rows, self.now)
        self.assertEqual((result['state'], result['daysToGuard']), ('reserve-approaching', 6))
        self.assertEqual(result['netBytesPerDay'], 100)
        self.assertEqual(forecast(rows[:1], self.now)['state'], 'insufficient')

    def test_stale_future_malformed_and_reclaimed(self):
        rows = self.readings(UPLOAD_HEADROOM+10000, -100)
        self.assertEqual(forecast(rows, self.now)['state'], 'no-net-growth')
        self.assertEqual(forecast(rows[2:], self.now)['state'], 'stale')
        self.assertEqual(forecast([(self.now, False), (self.now+timedelta(days=1), 1)], self.now)['samples'], 0)
        self.assertEqual(forecast([(self.now, UPLOAD_HEADROOM-1)], self.now)['daysToGuard'], 0)

    def test_display_rejects_unknown_values_and_marks_cost_evidence(self):
        page = capacity_page(dict(attempt='<script>', forecast={'state':'private-id'}))
        self.assertNotIn('<script>', page)
        self.assertNotIn('private-id', page)
        self.assertIn('Rechnungsbetrag ungeprüft', page)
        self.assertIn('Messung fehlt', page)

    @unittest.skipUnless(os.getenv('BOB_TEST_DATABASE_URL'), 'requires isolated PostgreSQL')
    def test_sql_excludes_other_folders_and_failed_attempts(self):
        import psycopg
        from psycopg.types.json import Jsonb
        now = datetime.now(timezone.utc)
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE TEMP TABLE bob_archive_attempts(status text, updated_at timestamptz, receipt jsonb)')
            for day, folder, status in [(0,'a','verified'),(1,'a','verified'),(2,'a','verified'),
                                        (3,'b','verified'),(4,'a','failed')]:
                proof = {'driveFolderId':folder, 'driveQuotaBefore':{'availableBytes':UPLOAD_HEADROOM+500+100*day}}
                conn.execute('INSERT INTO bob_archive_attempts VALUES (%s,%s,%s)',
                             (status, now-timedelta(days=day), Jsonb({'receipt':proof})))
            result = quota_history(conn, now)
        self.assertEqual((result['samples'], result['daysToGuard']), (3,5))
