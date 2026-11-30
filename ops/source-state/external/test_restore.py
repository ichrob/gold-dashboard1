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
