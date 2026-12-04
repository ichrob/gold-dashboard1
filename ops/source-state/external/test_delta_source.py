from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock

from journal_delta_source import fetch_source, download_inputs


class DeltaSourceTest(unittest.TestCase):
    def setUp(self):
        self.raw = b'[]'
        self.digest = sha256(self.raw).hexdigest()
        self.reserve = datetime.now(timezone.utc).isoformat() + ',0,2'
        self.client = Mock()
        self.client.get_object.return_value = {"Body": BytesIO(self.raw), "VersionId": "revision",
            "ContentLength": 2, "ServerSideEncryption": "AES256"}

    def read(self, version="revision", reserve=None):
        return fetch_source(self.client, self.digest, 2, version, self.reserve if reserve is None else reserve)

    def test_read_only_pinned_object(self):
        self.assertEqual(self.read(), self.raw)
        self.client.get_object.assert_called_once_with(Bucket="ichrob-bob-operations-archive",
            Key="bob/operations/source-" + self.digest + ".json", VersionId="revision")

    def test_reserve_and_version_checked_before_io(self):
        for v, reserve in (("null", self.reserve), ("revision", "not-a-proof")):
            with self.assertRaises(ValueError):
                self.read(v, reserve)
        self.client.get_object.assert_not_called()

    def test_changed_bytes_metadata_or_encryption_rejected(self):
        for changes in ({"Body":BytesIO(b'[!')}, {"ServerSideEncryption":"none"},
                        {"VersionId":"another"}, {"ContentLength":3}):
            self.client.get_object.return_value = dict(Body=BytesIO(self.raw), ContentLength=2,
                VersionId="revision", ServerSideEncryption="AES256") | changes
            with self.assertRaises(ValueError):
                self.read()

    def test_manifest_reads_each_pinned_version_once_and_refuses_insufficient_total(self):
        payload = b'[]'
        child_sha = sha256(payload).hexdigest()
        manifest = json.dumps({"format": "bob-journal-chain-v2", "slices": [{
            "sourceSha256": child_sha, "sourceBytes": 2, "sourceVersion":"child"
        }]}).encode()
        dig = sha256(manifest).hexdigest()
        def result(_, **kw):
            value = manifest if kw["VersionId"] == "bundle" else payload
            return {"Body": BytesIO(value), "VersionId":kw["VersionId"],
                    "ContentLength":len(value), "ServerSideEncryption":"AES256"}
        self.client.get_object.side_effect = lambda **kw: result(None, **kw)
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            stamp = datetime.now(timezone.utc).isoformat()
            with self.assertRaises(ValueError):
                download_inputs(self.client, dig, len(manifest), "bundle",
                                stamp+",0,"+str(len(manifest)), dest)
            self.assertEqual(self.client.get_object.call_count, 1)
            self.client.reset_mock()
            download_inputs(self.client, dig, len(manifest), "bundle",
                            stamp+",0,"+str(len(manifest)+2), dest)
            self.assertEqual(self.client.get_object.call_count, 2)
            self.assertEqual((dest/"journal-source.json.0").read_bytes(), payload)
            self.assertEqual((dest/"journal-source.json").read_bytes(), manifest)
