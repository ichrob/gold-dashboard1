from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import gzip
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

EXTERNAL = str(Path(__file__).resolve().parent / "ops/source-state/external")
sys.path.insert(0, EXTERNAL)
try:
    import b2_archive_admission as b2
    import verify_archive
    from verify_archive import verify_download
finally:
    sys.path.remove(EXTERNAL)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.scope = "fixture"
        self.now = datetime.now(timezone.utc)
        self.usage = b2.B2Usage(
            self.scope, self.now, 500_000, 1000, 1000, 50, 50,
            True, True, True, True, True)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "isolated.sqlite"
        with sqlite3.connect(self.database) as db:
            for ddl in b2.DDL:
                db.execute(ddl)
            db.execute("INSERT INTO bob_b2_budget_scope_v1 VALUES (1,?)", (self.scope,))

    def execute(self, sql, params, *, want_rows):
        assert want_rows
        with sqlite3.connect(self.database, isolation_level=None, timeout=10) as db:
            rows = db.execute(sql, params).fetchall()
        return [[{"type": "text", "value": row[0]}] for row in rows]

    def claim(self, name, digest="a"*64, *, upload=100, download=100, usage=None):
        return b2.reserve(self.execute, self.usage if usage is None else usage,
                          self.scope, name, digest, upload_bytes=upload,
                          download_bytes=download)

    def test_deny_without_fresh_full_receipt(self):
        for usage in (None, replace(self.usage, account_wide_verified=False),
                      replace(self.usage, zero_cost_caps_verified=False),
                      replace(self.usage, all_writers_covered=False),
                      replace(self.usage, class_d_disabled_verified=False),
                      replace(self.usage, external_free_execution_verified=False),
                      replace(self.usage, observed_at=self.now - timedelta(minutes=6)),
                      replace(self.usage, observed_at=self.now + timedelta(hours=1)),
                      replace(self.usage, account_scope="other")):
            executor = Mock(side_effect=AssertionError("must not reserve"))
            self.assertNotEqual(b2.reserve(executor, usage, self.scope, "claim",
                                          "a"*64, upload_bytes=100, download_bytes=100,
                                          now=self.now), "reserved")
            executor.assert_not_called()

    def test_reject_invalid_numbers_and_bounds(self):
        for upload, download in ((-1, 1), (True, 1), (1, 2), (0, 0),
                                 (0, b2.MAX_ARCHIVE_BYTES + 1)):
            self.assertNotEqual(b2.admission(self.usage, self.scope, self.now,
                                             upload_bytes=upload, download_bytes=download), "allowed")
        for usage in (replace(self.usage, storage_bytes_upper=b2.STORAGE_LIMIT-99),
                      replace(self.usage, daily_download_bytes_remaining=99),
                      replace(self.usage, monthly_free_download_bytes_remaining=99),
                      replace(self.usage, storage_bytes_upper=True)):
            self.assertNotEqual(b2.admission(usage, self.scope, self.now,
                                             upload_bytes=100, download_bytes=100), "allowed")

    def test_receipt_exact_fields(self):
        data = {**self.usage.__dict__, "observed_at": self.usage.observed_at.isoformat()}
        self.assertEqual(b2.B2Usage.from_json(json.dumps(data).encode()), self.usage)
        for field in ("all_writers_covered", "daily_class_b_requests_remaining",
                      "daily_class_c_requests_remaining"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                b2.B2Usage.from_json(json.dumps({k: v for k, v in data.items() if k != field}).encode())
        with self.assertRaises(ValueError):
            b2.B2Usage.from_json(b'{"account_scope":"a","account_scope":"b"}')

    def test_duplicate_attempt_and_content_never_reused(self):
        self.assertEqual(self.claim("first"), "reserved")
        self.assertEqual(self.claim("first", "b"*64), "reservation-denied")
        self.assertEqual(self.claim("second"), "reservation-denied")
        self.assertEqual(self.claim("restore", upload=0), "reserved")
        self.assertEqual(self.claim("restore", upload=0), "reservation-denied")

    def test_two_concurrent_claims_cannot_oversubscribe(self):
        quota = replace(self.usage, storage_bytes_upper=b2.STORAGE_LIMIT-100,
                        daily_download_bytes_remaining=100,
                        monthly_free_download_bytes_remaining=100)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.claim, "one", "a"*64, usage=quota)
            second = pool.submit(self.claim, "two", "b"*64, usage=quota)
        self.assertEqual(sorted([first.result(), second.result()]),
                         ["reservation-denied", "reserved"])

    def test_read_only_claims_share_egress_budget(self):
        quota = replace(self.usage, daily_download_bytes_remaining=100)
        self.assertEqual(self.claim("read1", upload=0, download=60, usage=quota),
                         "reserved")
        self.assertEqual(self.claim("read2", upload=0, download=60, usage=quota),
                         "reservation-denied")

    def test_request_reserve_is_required_before_touching_ledger(self):
        for b, c, upload, expected in ((0, 2, 100, "request-cap"),
                                       (1, 1, 100, "request-cap"),
                                       (1, 0, 0, "request-cap"),
                                       (True, 2, 0, "invalid-usage"),
                                       (1, -1, 0, "invalid-usage")):
            with self.subTest(b=b, c=c, upload=upload):
                usage = replace(self.usage, daily_class_b_requests_remaining=b,
                                daily_class_c_requests_remaining=c)
                executor = Mock()
                self.assertEqual(b2.reserve(executor, usage, self.scope, "attempt", "a"*64,
                                            upload_bytes=upload, download_bytes=100), expected)
                executor.assert_not_called()

    def test_class_b_contention_stops_at_provider_reserve(self):
        quota = replace(self.usage, daily_class_b_requests_remaining=1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = [pool.submit(self.claim, name, upload=0, usage=quota)
                      for name in ("first", "second")]
        self.assertEqual(sorted(claim.result() for claim in claims),
                         ["reservation-denied", "reserved"])

    def test_class_c_budget_is_shared_by_publish_and_restore(self):
        quota = replace(self.usage, daily_class_c_requests_remaining=3)
        self.assertEqual(self.claim("publish", usage=quota), "reserved")
        self.assertEqual(self.claim("read", upload=0, usage=quota), "reserved")
        self.assertEqual(self.claim("next", upload=0, usage=quota), "reservation-denied")

    def test_missing_ledger_scope_does_not_self_provision(self):
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM bob_b2_budget_scope_v1")
        self.assertEqual(self.claim("claim"), "reservation-denied")

    def test_lost_commit_response_never_retries(self):
        def lost(sql, params, *, want_rows):
            self.execute(sql, params, want_rows=want_rows)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            b2.reserve(lost, self.usage, self.scope, "same", "a"*64,
                       upload_bytes=100, download_bytes=100)
        self.assertEqual(self.claim("same"), "reservation-denied")
        self.assertEqual(self.claim("new"), "reservation-denied")

    def test_route_keeps_current_authorities_and_reuses_references(self):
        inputs = dict(finalized=True, original_verified=True, archive_rights_verified=True,
                      inventory_verified=True, existing_reference_verified=True, owner_authorized=True)
        self.assertEqual(b2.archive_route(**inputs), "reuse-existing-reference")
        self.assertEqual(b2.archive_route(**{**inputs, "finalized": False}),
                         "keep-existing-authority")
        self.assertEqual(b2.archive_route(**{**inputs, "archive_rights_verified": False}),
                         "keep-existing-authority")
        self.assertEqual(b2.archive_route(**{**inputs, "inventory_verified": False}),
                         "keep-existing-authority")
        self.assertEqual(b2.archive_route(**{**inputs, "existing_reference_verified": None}),
                         "keep-existing-authority")
        self.assertEqual(b2.archive_route(**inputs, independent_backup=True),
                         "b2-guarded-candidate")

    def test_source_proof_bound_to_digest_and_cross_provider_inventory(self):
        data = dict(source_sha256="a"*64, source_bytes=10, finalized=True,
                    observed_at=self.now.isoformat(),
                    original_verified=True, archive_rights_verified=True,
                    inventory_verified=True, existing_reference_verified=False,
                    owner_authorized=True, independent_backup=False)
        decide = lambda value, digest="a"*64: b2.source_admission(
            json.dumps(value).encode(), digest, 10)
        self.assertEqual(decide(data), "b2-guarded-candidate")
        self.assertEqual(decide(data, "b"*64), "source-identity-mismatch")
        self.assertEqual(decide({**data, "existing_reference_verified": True}),
                         "reuse-existing-reference")
        self.assertEqual(decide({**data, "inventory_verified": False}),
                         "keep-existing-authority")
        self.assertEqual(decide({**data, "observed_at": (self.now-timedelta(minutes=6)).isoformat()}),
                         "source-inventory-stale")

    def test_legacy_snapshot_cannot_contact_provider(self):
        snapshot = Path(self.directory.name) / "snapshot.sql"
        snapshot.write_text("unused snapshot")
        argv = ["verify_archive.py", str(snapshot), "--bucket", "fixture"]
        provider = Mock()
        with patch.dict(sys.modules, {"boto3": provider, "botocore.config": Mock()}), \
                patch.object(sys, "argv", argv), patch("sys.stderr", new_callable=io.StringIO) as error:
            with self.assertRaises(SystemExit) as stopped:
                verify_archive.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("Snapshot publication requires a guarded quota receipt", error.getvalue())
        provider.client.assert_not_called()

    def test_unpinned_or_invalid_version_restore_cannot_contact_provider(self):
        common = ["verify_archive.py", "--bucket", "fixture",
                  "--restore-sha256", "a" * 64, "--source-bytes", "64"]
        for version in (None, "", "null", " fixture-version"):
            with self.subTest(version=version):
                argv = common if version is None else common + ["--version-id", version]
                provider = Mock()
                with patch.dict(sys.modules, {"boto3": provider, "botocore.config": Mock()}), \
                        patch.object(sys, "argv", argv), patch("sys.stderr", new_callable=io.StringIO) as error:
                    with self.assertRaises(SystemExit) as stopped:
                        verify_archive.main()
                self.assertEqual(stopped.exception.code, 2)
                self.assertIn("--version-id", error.getvalue())
                provider.client.assert_not_called()

    def test_existing_cli_guarded_publication_and_independent_restore(self):
        folder = Path(self.directory.name)
        root = Path(EXTERNAL).parent
        source = ("\n".join((root / name).read_text() for name in
                            ("operations-schema.sql", "ledger-schema.sql", "status-schema.sql"))
                  + "\nINSERT INTO bob_repairs_v1 VALUES('fixture','detected','job',1,1);").encode()
        digest = hashlib.sha256(source).hexdigest()
        payload = gzip.compress(source, mtime=0)
        quota = replace(self.usage, daily_download_bytes_remaining=100000,
                        monthly_free_download_bytes_remaining=100000)
        (folder / "snapshot.sql").write_bytes(source)
        (folder / "quota.json").write_text(json.dumps({**quota.__dict__,
                                                     "observed_at": self.now.isoformat()}))
        (folder / "source.json").write_text(json.dumps(dict(
            source_sha256=digest, source_bytes=len(source), observed_at=self.now.isoformat(),
            finalized=True, original_verified=True, archive_rights_verified=True,
            inventory_verified=True, existing_reference_verified=False,
            owner_authorized=True, independent_backup=False)))
        client = Mock()
        client.get_bucket_acl.return_value = {"Owner": {"ID": self.scope},
            "Grants": [{"Grantee": {"ID": self.scope, "Type": "CanonicalUser"}}]}
        client.list_object_versions.return_value = {"IsTruncated": False}
        client.put_object.return_value = {"VersionId": "fixture-version"}
        client.get_object.side_effect = lambda **kw: {
            "Body": io.BytesIO(payload), "ContentLength": len(payload),
            "VersionId": "fixture-version", "ServerSideEncryption": "AES256"}
        fake_boto = Mock()
        fake_boto.client.return_value = client
        modules = {"boto3": fake_boto, "botocore.config": Mock(), "botocore.exceptions": Mock(),
                   "history_turso_index": Mock(execute=self.execute)}
        env = dict(B2_GUARDED_SCOPE=self.scope, B2_GUARDED_BUCKET="fixture",
                   B2_ENDPOINT="https://s3.eu-central-003.backblazeb2.com",
                   B2_REGION="eu-central-003", B2_KEY_ID="fixture", B2_APPLICATION_KEY="fixture")
        common = ["verify_archive.py", "--bucket", "fixture",
                  "--guarded-proof-file", str(folder / "quota.json")]
        upload = common + [str(folder / "snapshot.sql"),
                 "--guarded-source-proof-file", str(folder / "source.json"),
                 "--reservation-id", "publish", "--guarded-result-file", str(folder / "receipt.json")]
        pinned = common + ["--restore-sha256", digest, "--source-bytes", str(len(source)),
                 "--version-id", "fixture-version", "--gzip-sha256", hashlib.sha256(payload).hexdigest(),
                 "--gzip-bytes", str(len(payload)), "--reservation-id", "restore",
                 "--guarded-result-file", str(folder / "restore.json")]
        with patch.dict(sys.modules, modules), patch.dict(os.environ, env), patch.object(sys, "path", sys.path.copy()):
            legacy_source = source + (
                b"\nDROP TABLE bob_health_samples_v2; DROP TABLE bob_health_flags_v2;")
            with tempfile.TemporaryDirectory() as scratch:
                self.assertEqual(len(verify_archive.restore(legacy_source, scratch)), 4)
            (folder / "snapshot.sql").write_bytes(legacy_source)
            with patch.object(sys, "argv", upload):
                with self.assertRaisesRegex(ValueError, "Missing operational tables"):
                    verify_archive.main()
            fake_boto.client.assert_not_called()
            self.assertFalse((folder / "receipt.json").exists())
            (folder / "snapshot.sql").write_bytes(source)
            with patch.object(sys, "argv", upload):
                verify_archive.main()
            with patch.object(sys, "argv", pinned):
                verify_archive.main()
            existing = ["verify_archive.py", "--bucket", "fixture",
                        "--restore-sha256", digest, "--source-bytes", str(len(source)),
                        "--version-id", "fixture-version",
                        "--gzip-sha256", hashlib.sha256(payload).hexdigest(),
                        "--gzip-bytes", str(len(payload))]
            with patch.object(sys, "argv", existing), patch.dict(os.environ, {
                    "JOURNAL_FREE_RESERVE": f"{self.now.isoformat()},100000,100000"}):
                verify_archive.main()
        self.assertEqual((folder / "receipt.json").stat().st_mode & 0o777, 0o600)
        receipt = json.loads((folder / "receipt.json").read_text())
        restored = json.loads((folder / "restore.json").read_text())
        self.assertEqual(receipt["counts"], restored["counts"])
        self.assertEqual(receipt["sourceSha256"], digest)
        self.assertEqual(receipt["objectVersionId"], "fixture-version")
        self.assertTrue(receipt["created"])
        self.assertFalse(restored["created"])
        client.put_object.assert_called_once()
        self.assertEqual(client.get_object.call_count, 3)
        self.assertTrue(all(call.kwargs["VersionId"] == "fixture-version"
                            for call in client.get_object.call_args_list))


class ReceiptTests(unittest.TestCase):
    def test_save_failure_does_not_publish_partially_written_receipt(self):
        def interrupted(_receipt, out, **_kwargs):
            out.write('{"incomplete":')
            raise OSError("interrupted")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            with patch.object(verify_archive.json, "dump", side_effect=interrupted):
                with self.assertRaises(OSError):
                    verify_archive.publish_receipt(path, {"complete": True})
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_publish_cannot_replace_a_competing_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            path.write_text('{"owner":"first"}')
            with self.assertRaises(FileExistsError):
                verify_archive.publish_receipt(path, {"owner": "second"})
            self.assertEqual(json.loads(path.read_text()), {"owner": "first"})
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_failed_directory_sync_keeps_complete_receipt_for_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            with patch.object(verify_archive.os, "fsync", side_effect=[None, OSError("interrupted")]):
                with self.assertRaises(OSError):
                    verify_archive.publish_receipt(path, {"complete": True})
            self.assertEqual(json.loads(path.read_text()), {"complete": True})
            self.assertEqual(list(Path(directory).iterdir()), [path])


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.payload = b"compressed fixture"
        self.digest = "a"*64
        self.location = {"Bucket": "fixture", "Key": "test/" + self.digest + ".sql.gz"}
        self.client = Mock()
        self.client.get_bucket_acl.return_value = {
            "Owner": {"ID": "fixture"},
            "Grants": [{"Grantee": {"ID": "fixture", "Type": "CanonicalUser"}}]}
        self.client.list_object_versions.return_value = {"IsTruncated": False}
        self.client.put_object.return_value = {"VersionId": "revision"}
        self.client.get_object.return_value = self.download()
        self.claim = Mock(return_value="reserved")
        self.fresh = Mock(return_value="allowed")
        self.verify = Mock(return_value={"rows": 1})

    def download(self, **kw):
        return {"Body": io.BytesIO(self.payload), "VersionId": "revision",
                "ContentLength": len(self.payload), "ServerSideEncryption": "AES256", **kw}

    def run_publish(self):
        return b2.guarded_publish(self.client, self.location, self.payload, self.digest,
                                  expected_owner="fixture", claim=self.claim,
                                  check_fresh=self.fresh, verify=self.verify)

    def test_one_version_bound_upload(self):
        result = self.run_publish()
        self.assertEqual(result["gzipSha256"], hashlib.sha256(self.payload).hexdigest())
        self.assertEqual(result["objectVersionId"], "revision")
        self.assertTrue(result["created"])
        self.assertEqual(result["counts"], {"rows": 1})
        self.claim.assert_called_once_with(self.digest, len(self.payload))
        self.client.put_object.assert_called_once()
        self.client.get_object.assert_called_once_with(**self.location, VersionId="revision")

    def test_existing_version_is_read_not_written(self):
        self.client.list_object_versions.return_value["Versions"] = [
            {"Key": self.location["Key"], "IsLatest": True,
             "Size": len(self.payload), "VersionId": "revision"}]
        self.assertFalse(self.run_publish()["created"])
        self.client.put_object.assert_not_called()

    def test_denied_claim_prevents_all_provider_io(self):
        self.claim.return_value = "reservation-denied"
        with self.assertRaises(RuntimeError):
            self.run_publish()
        self.assertEqual(self.client.mock_calls, [])

    def test_wrong_bucket_owner_blocks_before_upload(self):
        self.client.get_bucket_acl.return_value["Owner"]["ID"] = "different"
        with self.assertRaises(ValueError):
            self.run_publish()
        self.client.put_object.assert_not_called()
        self.client.get_object.assert_not_called()

    def test_versions_or_hidden_marker_block_upload(self):
        ambiguous = [{"IsTruncated": True},
                     {"IsTruncated": False, "DeleteMarkers": [{"VersionId": "hidden"}]},
                     {"IsTruncated": False, "Versions": [{"Key": "unrelated"}]},
                     {"IsTruncated": False, "Versions": [{}, {}]},
                     {"IsTruncated": False, "NextKeyMarker": "next"},
                     {"IsTruncated": False, "NextVersionIdMarker": "next"},
                     {"IsTruncated": False, "Name": "other"},
                     {"IsTruncated": False, "Prefix": "other"},
                     {"IsTruncated": False, "DeleteMarkers": None},
                     {"IsTruncated": False, "Versions": {}},
                     {"IsTruncated": False, "Versions": [False]}]
        for response in ambiguous:
            self.client.list_object_versions.return_value = response
            with self.assertRaises(ValueError):
                self.run_publish()
            self.client.put_object.assert_not_called()
            self.client.get_object.assert_not_called()

    def test_listing_must_match_first_ungrouped_page(self):
        for fields in (
                {"KeyMarker": self.location["Key"]},
                {"VersionIdMarker": "previous-version"},
                {"Delimiter": "/", "CommonPrefixes": [{"Prefix": "test/"}]},
                {"CommonPrefixes": [{"Prefix": "test/"}]},
                {"MaxKeys": 0}):
            with self.subTest(fields=fields):
                self.client.reset_mock()
                self.client.get_object.return_value = self.download()
                self.client.list_object_versions.return_value = {
                    "Name": self.location["Bucket"], "Prefix": self.location["Key"],
                    "IsTruncated": False, **fields,
                }
                with self.assertRaisesRegex(ValueError, "Ambiguous archive versions"):
                    self.run_publish()
                self.client.put_object.assert_not_called()
                self.client.get_object.assert_not_called()

    def test_first_page_accepts_empty_optional_echo_fields(self):
        self.client.list_object_versions.return_value = {
            "Name": self.location["Bucket"], "Prefix": self.location["Key"],
            "IsTruncated": False, "KeyMarker": "", "VersionIdMarker": "",
            "Delimiter": "", "CommonPrefixes": [], "MaxKeys": 2,
        }
        self.assertTrue(self.run_publish()["created"])
        self.client.list_object_versions.assert_called_once_with(
            Bucket=self.location["Bucket"], Prefix=self.location["Key"], MaxKeys=2)
        self.client.put_object.assert_called_once()

    def test_expired_before_transfer_blocks_upload(self):
        self.fresh.return_value = "quota-evidence-stale"
        with self.assertRaises(RuntimeError):
            self.run_publish()
        self.client.put_object.assert_not_called()
        self.client.get_object.assert_not_called()

    def test_receipt_expiry_prevents_the_next_provider_request(self):
        for allowed, expected in (
                (0, []), (1, ["get_bucket_acl"]),
                (2, ["get_bucket_acl", "list_object_versions"])):
            self.client.reset_mock()
            self.fresh.side_effect = ["allowed"] * allowed + ["quota-evidence-stale"]
            with self.assertRaises(RuntimeError):
                self.run_publish()
            self.assertEqual([call[0] for call in self.client.mock_calls], expected)

    def test_expired_pinned_restore_prevents_bucket_read(self):
        self.fresh.return_value = "quota-evidence-stale"
        with self.assertRaises(RuntimeError):
            b2.guarded_restore(
                self.client, self.location, "revision", self.digest,
                hashlib.sha256(self.payload).hexdigest(), len(self.payload),
                expected_owner="fixture", claim=self.claim, check_fresh=self.fresh,
                verify=self.verify)
        self.assertEqual(self.client.mock_calls, [])

    def test_expired_after_upload_does_not_acknowledge_or_retry(self):
        self.fresh.side_effect = ["allowed"] * 3 + ["quota-evidence-stale"]
        with self.assertRaises(RuntimeError):
            self.run_publish()
        self.client.put_object.assert_called_once()
        self.client.get_object.assert_not_called()
        self.verify.assert_not_called()

    def test_faulty_download_never_verified(self):
        for bad in ({"VersionId": "other"}, {"ContentLength": 999},
                    {"ServerSideEncryption": None}, {"Body": io.BytesIO(b"x"*len(self.payload))}):
            self.client.get_object.return_value = self.download(**bad)
            with self.assertRaises(ValueError):
                self.run_publish()
            self.verify.assert_not_called()

    def test_lost_upload_response_does_not_retry(self):
        self.client.put_object.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_publish()
        self.client.put_object.assert_called_once()
        self.client.get_object.assert_not_called()
        self.verify.assert_not_called()

    def test_guarded_restore_only_reads_pinned_version(self):
        result = b2.guarded_restore(
            self.client, self.location, "revision", self.digest, hashlib.sha256(self.payload).hexdigest(),
            len(self.payload), expected_owner="fixture", claim=self.claim, check_fresh=self.fresh,
            verify=self.verify)
        self.assertFalse(result["created"])
        self.client.put_object.assert_not_called()
        self.client.list_object_versions.assert_not_called()
        self.client.get_object.assert_called_once_with(**self.location, VersionId="revision")

    def test_real_sqlite_restore_through_guarded_path(self):
        root = Path(EXTERNAL).parent
        source = ("\n".join((root / name).read_text() for name in
                            ("operations-schema.sql", "ledger-schema.sql", "status-schema.sql"))
                  + "\nINSERT INTO bob_repairs_v1 VALUES('fixture','detected','job',1,1);").encode()
        self.payload = gzip.compress(source, mtime=0)
        self.digest = hashlib.sha256(source).hexdigest()
        self.location["Key"] = "test/" + self.digest + ".sql.gz"
        self.client.get_object.return_value = self.download()
        self.verify = lambda response: verify_download(response, self.digest, len(source), require_compact=True)
        receipt = self.run_publish()
        self.assertEqual(receipt["counts"]["bob_repairs_v1"], 1)
        self.assertEqual(len(receipt["counts"]), 6)


if __name__ == "__main__":
    unittest.main()
