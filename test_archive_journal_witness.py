"""No external connections. Exercise the bounded restore witness."""
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock
import evidence_archive as archive


class JournalWitnessTest(unittest.TestCase):
    def test_limits_across_segments_and_uses_full_record(self):
        now = datetime.now(timezone.utc)
        conn = Mock()
        previous = [(now, '%064x' % i) for i in range(500)]
        oldest = (now - timedelta(days=8), 'd' * 64)
        conn.execute.return_value.fetchall.return_value = [oldest]
        result = archive._journal_witness(conn, 'bob_archive_restore_4', previous)
        self.assertEqual(len(result), 500)
        self.assertEqual(result[0], oldest)
        query = conn.execute.call_args.args[0].as_string()
        self.assertIn('sha256(record_send(r))', query)
        self.assertIn('pg_temp."bob_archive_restore_4"', query)
        self.assertIn('ORDER BY recorded_at, id LIMIT 500', query)
        self.assertNotIn('DELETE', query)

    def test_empty_segment_does_not_invent_proof(self):
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        self.assertEqual(archive._journal_witness(conn, 'bob_archive_restore_0', []), [])

    def test_status_excludes_hashes_without_mutating_private_receipt(self):
        import archive_worker
        from unittest.mock import patch
        raw = dict(restoreVerified=True, restoredJournalRowSha256=['a' * 64])
        with patch.object(archive_worker, '_THREAD', True), patch.object(
                archive_worker, '_STATE', {'receipt': raw}):
            self.assertEqual(archive_worker.status()['receipt'], {'restoreVerified': True})
        self.assertIn('restoredJournalRowSha256', raw)

    def test_remote_only_and_no_drive_sidecar_disclosure(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import drive_evidence_archive as runner
        from test_drive_evidence_archive import FakeDrive, AIVEN_TEST_URI
        def export(dsn, path, **kwargs):
            Path(path).write_bytes(b'example')
            return dict(sha256=archive.digest(path), databaseBytes=42)
        def verify(*args, **kwargs):
            result = dict(restoreVerified=True, deletionPermitted=False)
            if kwargs.get('journal_witness'):
                result['restoredJournalRowSha256'] = ['f' * 64]
            return result
        for enabled in ('0', '1'):
            drive = FakeDrive()
            with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', {
                    'BOB_ARCHIVE_ENCRYPT_BEFORE_UPLOAD': '1',
                    'BOB_RESTORED_JOURNAL_WITNESS': enabled,
                    'PUSH_SERVICE_TOKEN': 'sample-only-' + 't'*48,
                    'BOB_ARCHIVE_RECOVERY_ROOT_TOKEN': 'sample-only-' + 't'*48,
                    'BOB_ARCHIVE_RECOVERY_PROOF_ONCE': '1'
                }), patch.object(runner, 'verify_restore_isolation', return_value='separate-database-instance'), \
                    patch.object(archive, 'export', side_effect=export), \
                    patch.object(archive, 'restore_check', side_effect=verify) as check:
                receipt = runner.run('source', AIVEN_TEST_URI, folder, drive)
            self.assertEqual(check.call_count, 2)
            self.assertFalse(check.call_args_list[0].kwargs.get('journal_witness'))
            self.assertEqual('restoredJournalRowSha256' in receipt, enabled == '1')
            self.assertNotIn(b'restoredJournalRowSha256', drive.files['1'])
