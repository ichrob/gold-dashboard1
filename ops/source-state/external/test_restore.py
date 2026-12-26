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

    def test_compact_sample_requires_original_event_even_without_schema_foreign_key(self):
        schema = self.schema.replace(
            " REFERENCES bob_operations_v1(id) ON DELETE CASCADE", "")
        dictionary = """INSERT INTO bob_health_flags_v2 VALUES('job','[["job",1,0]]',1,0);"""
        sample = """INSERT INTO bob_health_samples_v2 VALUES('[["job",1,0]]',1,'evt');"""
        original = """INSERT INTO bob_operations_v1 VALUES(
            'evt','health',1,2,'{"payload":{"evidenceVersion":2,"goodCodes":["job"]}}');"""
        with tempfile.TemporaryDirectory() as directory:
            counts = restore((schema + dictionary + original + sample).encode(),
                             directory, require_compact=True)
            self.assertEqual(counts["bob_health_samples_v2"], 1)
        for has_dictionary in (False, True):
            rows = dictionary + sample if has_dictionary else sample
            with self.subTest(has_dictionary=has_dictionary), tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(ValueError, "compact journal references"):
                    restore((schema + rows).encode(), directory, require_compact=True)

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
        from datetime import datetime, timezone, timedelta
        from unittest.mock import Mock
        from verify_archive import restore_version
        source = (self.schema + self.rows).encode()
        digest = hashlib.sha256(source).hexdigest()
        packed = gzip.compress(source, mtime=0)
        gz_digest = hashlib.sha256(packed).hexdigest()
        now = datetime.now(timezone.utc)
        proof = f"{now.isoformat()},0,{len(packed)}"
        client = Mock()
        location = {"Bucket":"archive", "Key":"checkpoint"}

        def run(version="v1", reserve=proof):
            return restore_version(client, location, version, digest, len(source),
                                   gzip_digest=gz_digest, gzip_size=len(packed),
                                   reserve_proof=reserve)

        def response(data=packed, **overrides):
            return {"VersionId":"v1", "ContentLength":len(packed),
                    "Body":io.BytesIO(data), "ServerSideEncryption":"AES256", **overrides}

        client.get_object.return_value = response()
        self.assertEqual(run()["bob_operations_v1"], 1)
        client.get_object.assert_called_once_with(**location, VersionId="v1")
        changed_header = bytearray(packed)
        changed_header[4] ^= 1
        self.assertEqual(gzip.decompress(changed_header), source)
        cases = [(response(VersionId="v2"), "version differs"),
                 (response(ContentLength=len(packed)+1), "length differs"),
                 (response(ContentLength=None), "length differs"),
                 (response(bytes(changed_header)), "content differs"),
                 (response(packed+b"x"), "content differs"),
                 (response(packed[:-1]), "content differs"),
                 (response(ServerSideEncryption=None), "encryption")]
        for download, error in cases:
            with self.subTest(error=error):
                client.reset_mock()
                client.get_object.return_value = download
                with self.assertRaisesRegex(ValueError, error):
                    run()
                self.assertTrue(download["Body"].closed)
                client.get_object.assert_called_once_with(**location, VersionId="v1")
                client.put_object.assert_not_called()
        for reserve in (None, f"{(now-timedelta(seconds=601)).isoformat()},0,{len(packed)}",
                        f"{now.isoformat()},0,{len(packed)-1}"):
            client.reset_mock()
            with self.assertRaisesRegex(ValueError, "reserve"):
                run(reserve=reserve)
            client.get_object.assert_not_called()
        client.reset_mock()
        with self.assertRaisesRegex(ValueError, "immutable"):
            run(version="null")
        client.get_object.assert_not_called()
        client.put_object.assert_not_called()
