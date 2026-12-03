import gzip
import tempfile
import unittest
from pathlib import Path

from verify_archive import restore


class RestoreTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parent.parent
        self.schema = "\n".join((root / name).read_text() for name in (
            "operations-schema.sql", "ledger-schema.sql", "status-schema.sql"))
        self.rows = """
            INSERT INTO bob_operations_v1 VALUES('evt','health',1,1,'{}');
            INSERT INTO bob_operation_codes_v1 VALUES('job',1,'evt',1,0);
            INSERT INTO bob_repairs_v1 VALUES('repair','detected','job',1,1);
            INSERT INTO bob_status_views_v1 VALUES('diagnostics','test',1,'{}');
        """

    def test_compressed_snapshot_restores_all_four_tables(self):
        snapshot = gzip.compress((self.schema + self.rows).encode())
        with tempfile.TemporaryDirectory() as directory:
            counts = restore(gzip.decompress(snapshot), directory)
        self.assertEqual(sorted(counts.values()), [0, 0, 1, 1, 1, 1])

    def test_incomplete_export_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Missing operational tables"):
                restore(b"CREATE TABLE unrelated(id);", directory)

    def test_orphaned_repair_evidence_is_rejected(self):
        snapshot = self.schema + "INSERT INTO bob_operation_codes_v1 VALUES('job',1,'absent',1,0);"
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Foreign key check failed"):
                restore(snapshot.encode(), directory)

    def test_replacement_only_restore_uses_external_digest_and_encryption(self):
        import hashlib
        import io
        from verify_archive import verify_download
        source = (self.schema + self.rows).encode()
        digest = hashlib.sha256(source).hexdigest()
        def download(encryption):
            return {"Body": io.BytesIO(gzip.compress(source)), "ServerSideEncryption": encryption}
        self.assertEqual(len(verify_download(download("AES256"), digest, len(source), require_compact=True)), 6)
        with self.assertRaisesRegex(ValueError, "encryption"):
            verify_download(download(None), digest, len(source), require_compact=True)
        with self.assertRaisesRegex(ValueError, "manifest"):
            verify_download(download("AES256"), "0"*64, len(source), require_compact=True)

    def test_compact_sample_requires_its_exact_dictionary(self):
        source = self.schema + """
            INSERT INTO bob_operations_v1 VALUES ('event','health',1,2,'{}');
            INSERT INTO bob_health_samples_v2 VALUES ('[["job",1,0]]',1,'event');
        """
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "compact journal references"):
                restore(source.encode(), directory, require_compact=True)
