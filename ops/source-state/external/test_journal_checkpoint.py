import hashlib
import io
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import journal_checkpoint as j


class ProviderError(Exception):
    def __init__(self, status, code):
        self.response = {"ResponseMetadata": {"HTTPStatusCode": status}, "Error": {"Code": code}}


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.exceptions = SimpleNamespace(ClientError=ProviderError)
        self.client.get_bucket_acl.return_value = {"Owner": {"ID": "owner"}, "Grants": [
            {"Grantee": {"Type": "CanonicalUser", "ID": "owner"}}]}
        self.client.head_object.side_effect = ProviderError(404, "404")
        self.client.list_object_versions.return_value = {"IsTruncated": False}
        self.client.put_object.return_value = {"VersionId": "v1"}
        self.reader = Mock()
        self.expected = {"bob_"+t: n for t, _, _, n in j.TABLES}

    def test_access_probe_is_bound_to_origin_bucket_and_key_prefix(self):
        allowed = {"buckets":[{"name":j.BUCKET}], "namePrefix":"bob/operations/",
                   "capabilities":["listFiles","readFiles","writeFiles"]}
        storage = {"allowed": allowed, "s3ApiUrl":"https://s3.eu-central-003.backblazeb2.com"}
        self.assertTrue(all(j.scope_status(storage).values()))
        allowed["namePrefix"] = "bob/history/"
        self.assertFalse(j.scope_status(storage)["prefixAllowed"])
        allowed["buckets"] = [{"name":"other"}]
        self.assertFalse(j.scope_status(storage)["bucketAllowed"])
        storage["s3ApiUrl"] = "https://example.invalid"
        self.assertFalse(j.scope_status(storage)["regionMatches"])

    def test_budget_is_current_day_fresh_and_download_bound(self):
        now = datetime(2026,12,3,17,tzinfo=timezone.utc)
        valid = "2026-12-03T16:50:00Z,0,699984"
        self.assertEqual(j.free_reserve(valid, now), 0)
        self.assertEqual(j.free_reserve("2026-12-03T17:00:00Z,0,699984", now), 0)
        for bad in ("2026-12-02T16:00:00Z,999999,999999",valid.replace("16:", "18:"),
                    "2026-12-03T16:49:59Z,999999,999999",
                    "2026-12-03T00:00:00Z,999999,999999",
                    valid.replace("699984", "699983"), valid.replace(",0,", ",-1,"),
                    valid.replace("Z", ""), None):
            with self.assertRaises(ValueError):
                j.free_reserve(bad, now)
        with self.assertRaises(ValueError):
            j.free_reserve("2026-12-02T23:59:00Z,999999,999999",
                           datetime(2026,12,3,0,1,tzinfo=timezone.utc))

    def test_expired_reserve_stops_before_acl_head_or_first_list(self):
        for checks, completed in ((0, []), (1, ["get_bucket_acl"]),
                                  (2, ["get_bucket_acl", "head_object"])):
            with self.subTest(checks=checks):
                self.client.reset_mock()
                recheck = Mock(side_effect=[j.GZIP_BYTES]*checks + [ValueError("expired")])
                with self.assertRaisesRegex(ValueError, "expired"):
                    j.archive(self.client, self.reader, j.GZIP_BYTES,
                              allow_new=True, recheck_reserve=recheck)
                self.assertEqual([call[0] for call in self.client.method_calls], completed)
                self.reader.assert_not_called()

    def test_expired_native_reserve_stops_before_bucket_list(self):
        auth = {"apiInfo": {"storageApi": {"apiUrl": "https://api003.backblazeb2.com"}},
                "accountId": "fixture", "authorizationToken": "fixture"}
        recheck = Mock(side_effect=[j.GZIP_BYTES, ValueError("expired")])
        with patch.object(j, "native_authorization", return_value=auth) as authorize, \
                patch.object(j, "scope_status", return_value={"regionMatches": True}), \
                patch.object(j, "build_opener") as opener:
            with self.assertRaisesRegex(ValueError, "expired"):
                j.verify_native_private_bucket(recheck)
        authorize.assert_called_once_with()
        opener.assert_not_called()

    def test_expired_reserve_after_source_read_stops_before_upload(self):
        with patch.object(j, "build", return_value=b"same"):
            recheck = Mock(side_effect=[j.GZIP_BYTES]*3 + [ValueError("expired")])
            with self.assertRaises(ValueError):
                j.archive(self.client, self.reader, j.GZIP_BYTES,
                          allow_new=True, recheck_reserve=recheck)
        self.reader.assert_called_once()
        self.assertEqual(recheck.call_count, 4)
        self.client.put_object.assert_not_called()
        self.client.get_object.assert_not_called()

    def test_expired_reserve_stops_before_existing_version_download(self):
        self.client.head_object.side_effect = None
        self.client.head_object.return_value = {
            "VersionId":"existing", "ContentLength":j.GZIP_BYTES,
            "ServerSideEncryption":"AES256"}
        recheck = Mock(side_effect=[0, 0, ValueError("expired")])
        with self.assertRaises(ValueError):
            j.archive(self.client, self.reader, 0, allow_new=False,
                      recheck_reserve=recheck)
        self.reader.assert_not_called()
        self.client.put_object.assert_not_called()
        self.client.get_object.assert_not_called()

    def test_expired_after_claim_stops_before_put(self):
        recheck = Mock(side_effect=[j.GZIP_BYTES]*5 + [ValueError("expired")])
        with patch.object(j, "build", return_value=b"same"), patch.object(j, "reserve_upload") as claim:
            with self.assertRaisesRegex(ValueError, "expired"):
                j.archive(self.client, self.reader, j.GZIP_BYTES,
                          allow_new=True, recheck_reserve=recheck)
        claim.assert_called_once()
        self.assertEqual(self.client.list_object_versions.call_count, 2)
        self.client.put_object.assert_not_called()
        self.client.get_object.assert_not_called()

    def test_expired_reserve_after_put_stops_download_without_retry(self):
        recheck = Mock(side_effect=[j.GZIP_BYTES]*6 + [ValueError("expired")])
        with patch.object(j, "build", return_value=b"same"), patch.object(j, "reserve_upload"):
            with self.assertRaises(ValueError):
                j.archive(self.client, self.reader, j.GZIP_BYTES,
                          allow_new=True, recheck_reserve=recheck)
        self.client.put_object.assert_called_once()
        self.client.get_object.assert_not_called()

    def test_denied_is_not_absent(self):
        for status, code in ((403,"AccessDenied"),(404,"NoSuchBucket")):
            self.client.head_object.side_effect = ProviderError(status, code)
            with self.assertRaises(ProviderError):
                j.archive(self.client, self.reader, 999999, allow_new=True)
            self.client.put_object.assert_not_called()
            self.reader.assert_not_called()

    def test_version_marker_and_storage_shortage_block_writes(self):
        for versions, storage in (({"DeleteMarkers":[{}]}, 999999), ({"IsTruncated": True},999999), ({},0)):
            self.client.list_object_versions.return_value = versions
            with self.assertRaises(ValueError):
                j.archive(self.client, self.reader, storage, allow_new=True)
            self.client.put_object.assert_not_called()
            self.reader.assert_not_called()

    def test_private_metadata_fallback_rejects_unverified_bucket(self):
        self.client.get_bucket_acl.side_effect = ProviderError(403, "AccessDenied")
        with patch.object(j, "verify_native_private_bucket", side_effect=ValueError) as check:
            with self.assertRaises(ValueError):
                j.archive(self.client, self.reader, 999999, allow_new=True)
        check.assert_called_once()
        self.assertTrue(callable(check.call_args.args[0]))
        self.client.head_object.assert_not_called()
        self.client.put_object.assert_not_called()

    def test_private_bucket_required(self):
        self.client.get_bucket_acl.return_value["Grants"].append(
            {"Grantee": {"Type": "Group", "URI": "AllUsers"}})
        with self.assertRaises(ValueError):
            j.archive(self.client, self.reader, 999999, allow_new=True)
        self.client.head_object.assert_not_called()

    def test_existing_object_is_restored_without_turso_or_write(self):
        self.client.head_object.side_effect = None
        self.client.head_object.return_value = {"VersionId":"existing", "ContentLength":4, "ServerSideEncryption":"AES256"}
        self.client.get_object.return_value = {"ContentLength": 4, "VersionId":"existing", "Body": io.BytesIO(b"same"),
                                               "ServerSideEncryption": "AES256"}
        with patch.object(j, "GZIP_BYTES", 4), patch.object(j, "GZIP_SHA", hashlib.sha256(b"same").hexdigest()), \
             patch.object(j, "verify_download", return_value=self.expected):
            result = j.archive(self.client, self.reader, 0, allow_new=False)
        self.assertFalse(result["created"])
        self.assertEqual(result["objectVersionId"], "existing")
        self.assertEqual(result["sourceBytes"], j.SQL_BYTES)
        self.assertEqual(result["gzipSha256"], hashlib.sha256(b"same").hexdigest())
        self.assertEqual(result["gzipBytes"], 4)
        self.client.get_object.assert_called_once_with(Bucket=j.BUCKET, Key=j.KEY, VersionId="existing")
        self.reader.assert_not_called()
        self.client.put_object.assert_not_called()

    def test_conflicting_remote_metadata_consumes_no_download(self):
        self.client.head_object.side_effect = None
        self.client.head_object.return_value = {"VersionId":"existing", "ContentLength":j.GZIP_BYTES}
        with self.assertRaises(ValueError):
            j.archive(self.client, self.reader, 9999999, allow_new=True)
        self.client.get_object.assert_not_called()
        self.client.put_object.assert_not_called()

    @patch.object(j, "reserve_upload")
    def test_checked_input_only_and_claimed_create(self, reserve):
        self.client.get_object.return_value = {"ContentLength": 4,"VersionId":"v1","Body":io.BytesIO(b"same")}
        with patch.object(j, "GZIP_BYTES", 4), patch.object(j, "GZIP_SHA", hashlib.sha256(b"same").hexdigest()), \
             patch.object(j, "build", return_value=b"same"), patch.object(j,"verify_download",return_value=self.expected):
            self.assertTrue(j.archive(self.client, self.reader, 4, allow_new=True)["created"])
        reserve.assert_called_once_with()
        self.assertEqual(self.client.list_object_versions.call_count, 2)
        self.client.put_object.assert_called_once_with(Bucket=j.BUCKET, Key=j.KEY, Body=b"same",
            ContentType="application/gzip", ServerSideEncryption="AES256",
            ContentLength=4, ContentMD5=j.base64.b64encode(hashlib.md5(b"same", usedforsecurity=False).digest()).decode("ascii"))
        self.client.get_object.assert_called_once_with(Bucket=j.BUCKET,Key=j.KEY,VersionId="v1")

    def test_one_durable_claim_even_if_writer_dies(self):
        import sqlite3
        with sqlite3.connect(":memory:") as ledger, patch.object(j, "execute", ledger.execute):
            j.reserve_upload()
            with self.assertRaises(sqlite3.IntegrityError):
                j.reserve_upload()
            with patch.object(j, "build", return_value=b"same"):
                with self.assertRaises(sqlite3.IntegrityError):
                    j.archive(self.client, self.reader, j.GZIP_BYTES, allow_new=True)
        self.client.put_object.assert_not_called()

    def test_version_appearing_after_claim_prevents_upload(self):
        self.client.list_object_versions.side_effect = [
            {"IsTruncated": False}, {"IsTruncated": False, "Versions": [{"VersionId": "other"}]},
        ]
        with patch.object(j, "build", return_value=b"same"), patch.object(j, "reserve_upload") as claim:
            with self.assertRaises(ValueError):
                j.archive(self.client, self.reader, j.GZIP_BYTES, allow_new=True)
        claim.assert_called_once_with()
        self.assertEqual(self.client.list_object_versions.call_count, 2)
        self.client.put_object.assert_not_called()

    def test_invalid_version_pages_block_before_source_and_after_claim(self):
        valid = {"IsTruncated": False, "KeyMarker": "", "VersionIdMarker": "", "MaxKeys": 2}
        for invalid in (
                {}, {**valid, "IsTruncated": None}, {**valid, "IsTruncated": 0},
                {**valid, "KeyMarker": j.KEY}, {**valid, "VersionIdMarker": "previous"},
                {**valid, "Delimiter": "/"}, {**valid, "NextKeyMarker": "more"},
                {**valid, "Name": "other"}, {**valid, "Prefix": "other/"},
                {**valid, "MaxKeys": 0}, {**valid, "Versions": {}}, {**valid, "DeleteMarkers": None}):
            for pages in ([invalid], [valid, invalid]):
                with self.subTest(pages=pages):
                    self.reader.reset_mock()
                    self.client.reset_mock()
                    self.client.list_object_versions.side_effect = pages
                    with patch.object(j, "build", return_value=b"same"), patch.object(j, "reserve_upload") as claim:
                        with self.assertRaisesRegex(ValueError, "Ambiguous archive versions"):
                            j.archive(self.client, self.reader, j.GZIP_BYTES, allow_new=True)
                    self.assertEqual(self.client.list_object_versions.call_count, len(pages))
                    self.assertEqual(self.reader.call_count, len(pages) - 1)
                    self.assertEqual(claim.call_count, len(pages) - 1)
                    self.client.put_object.assert_not_called()
                    self.client.get_object.assert_not_called()

    def test_missing_version_stops_retry_before_download(self):
        self.client.head_object.side_effect = None
        self.client.head_object.return_value = {"ContentLength":j.GZIP_BYTES,
                                               "ServerSideEncryption":"AES256","VersionId":"null"}
        with self.assertRaises(ValueError):
            j.archive(self.client, self.reader, j.GZIP_BYTES, allow_new=True)
        self.client.get_object.assert_not_called()
        self.reader.assert_not_called()

    def test_landing_conflict_or_missing_rows_never_yields_candidate(self):
        with self.assertRaises(ValueError):
            j.build([])
        with self.assertRaises(ValueError):
            j.build([("operations_v1",2,["x"])])

    def test_source_query_reads_only_six_staging_tables(self):
        sql = j.row_query()
        self.assertEqual(sql.count("FROM bob_next_"), 6)
        self.assertNotIn("bob_current_status_v2", sql)
        self.assertNotIn("INSERT", sql)
        self.assertIn("LIMIT 6638", sql)
