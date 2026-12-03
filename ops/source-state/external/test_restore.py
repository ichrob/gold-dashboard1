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
            INSERT INTO bob_operations_v1 VALUES('evt','health',1,1,'{"payload":{"evidenceVersion":2,"goodCodes":["job"]}}');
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

    def test_original_health_semantics_match_both_storage_forms(self):
        payload = '{"payload":{"evidenceVersion":2,"goodCodes":["job","job",7],"badCodes":["job"]}}'
        original = f"INSERT INTO bob_operations_v1 VALUES('evt','health',1,2,'{payload}');"
        legacy = "INSERT INTO bob_operation_codes_v1 VALUES('job',1,'evt',1,1);"
        compact = """
            INSERT INTO bob_health_flags_v2 VALUES('job','[["job",1,1]]',1,1);
            INSERT INTO bob_health_samples_v2 VALUES('[["job",1,1]]',1,'evt');
        """
        for rows in (legacy, compact):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                restore((self.schema + original + rows).encode(), directory, require_compact=True)
        for rows in ("", legacy.replace("1,1);","0,1);"),
                     legacy.replace("'job'","'wrong'"),
                     legacy.replace("'job',1,","'job',2,"),
                     compact.replace('["job",1,1]','["job",0,1]').replace(',1,1);',',0,1);'),
                     compact.replace("job","wrong")):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "health evidence differs"):
                    restore((self.schema + original + rows).encode(), directory, require_compact=True)

    def test_legacy_good_bit_and_non_health_evidence(self):
        old = """INSERT INTO bob_operations_v1 VALUES
            ('old','health',3,4,'{"payload":{"goodCodes":["job"]}}');
            INSERT INTO bob_operation_codes_v1 VALUES('job',3,'old',0,0);
        """
        with tempfile.TemporaryDirectory() as directory:
            restore((self.schema + old).encode(), directory)
        for bad in (old.replace("'health'","'transport'"),
                    old.replace("'old',0,0","'old',1,0")):
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "health evidence differs"):
                    restore((self.schema + bad).encode(), directory)

    def test_semantic_check_preserves_evidence_multiplicity(self):
        import sqlite3
        from verify_archive import verify_health_evidence
        with sqlite3.connect(":memory:") as db:
            db.executescript(self.schema)
            db.executescript(self.rows)
            db.executescript("""
                INSERT INTO bob_health_flags_v2 VALUES('job','[["job",1,0]]',1,0);
                INSERT INTO bob_health_samples_v2 VALUES('[["job",1,0]]',1,'evt');
            """)
            with self.assertRaisesRegex(ValueError, "health evidence differs"):
                verify_health_evidence(db, True)

    def test_independent_version_restore_never_falls_back_or_uploads(self):
        import hashlib
        import io
        from unittest.mock import Mock
        from verify_archive import restore_version
        source = (self.schema + self.rows).encode()
        digest = hashlib.sha256(source).hexdigest()
        client = Mock()
        location = {"Bucket":"archive", "Key":"checkpoint"}
        client.get_object.return_value = {"VersionId":"v1",
            "Body":io.BytesIO(gzip.compress(source)), "ServerSideEncryption":"AES256"}
        counts = restore_version(client, location, "v1", digest, len(source))
        self.assertEqual(counts["bob_operations_v1"], 1)
        client.get_object.assert_called_once_with(**location, VersionId="v1")
        client.reset_mock()
        body = io.BytesIO(b"wrong")
        client.get_object.return_value = {"VersionId":"v2", "Body":body}
        with self.assertRaisesRegex(ValueError, "version differs"):
            restore_version(client, location, "v1", digest, len(source))
        self.assertTrue(body.closed)
        client.get_object.assert_called_once_with(**location, VersionId="v1")
        client.put_object.assert_not_called()
        client.reset_mock()
        with self.assertRaisesRegex(ValueError, "immutable"):
            restore_version(client, location, "null", digest, len(source))
        client.get_object.assert_not_called()
