import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from httplib2 import Response
from googleapiclient.errors import HttpError

import archive_legacy_rotation as legacy
import archive_rotation as rotation
import evidence_archive as archive


class LegacyRotationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        key = "test-only-legacy-pair-fixture-" * 2
        env = patch.dict(os.environ, {"PUSH_SERVICE_TOKEN": key,
                                     "BOB_ARCHIVE_RECOVERY_ROOT_TOKEN": key})
        env.start()
        self.addCleanup(env.stop)
        self.drive = MagicMock(folder_id="private-fixture-folder")
        self.objects = {}
        self.names = {}
        self.versions = {}
        self.old = self.snapshot(20, 1000)
        self.base = self.snapshot(21, 1002)
        self.api = self.drive.api.files.return_value
        self.api.get.side_effect = lambda fileId, fields: MagicMock(
            execute=lambda: self.metadata(fileId))
        self.drive.download.side_effect = self.download
        self.drive.upload.side_effect = self.upload
        self.drive.api.revisions.return_value.list.return_value.execute.return_value = {
            "revisions": [{"id": "1", "keepForever": False}]}
        self.reservation = MagicMock(return_value="reserved-legacy-recipe")

    def put(self, file_id, name, content):
        self.objects[file_id] = content
        self.names[file_id] = name
        self.versions[file_id] = "1"

    def metadata(self, file_id):
        if file_id not in self.objects:
            raise HttpError(Response({"status": 404}), b"{}")
        digest = hashlib.sha256(self.objects[file_id]).hexdigest()
        return dict(id=file_id, name=self.names[file_id], size=str(len(self.objects[file_id])),
                    parents=[self.drive.folder_id], shared=False, trashed=False,
                    version=self.versions[file_id], sha256Checksum=digest,
                    appProperties={"bobArchiveSha256": digest})

    def download(self, file_id, path, *, max_bytes):
        self.assertEqual(len(self.objects[file_id]), max_bytes)
        path.write_bytes(self.objects[file_id])

    def upload(self, path, digest, *, reserved_id):
        self.assertEqual(archive.digest(path), digest)
        self.put(reserved_id, path.name, path.read_bytes())

    def snapshot(self, day, count):
        stamp = f"202610{day}T190000Z"
        payload = b"".join(sorted(hashlib.sha256(str(i).encode()).hexdigest().encode()
                                  + b"\n" for i in range(count)))
        part = dict(file="0.copy", name="evidence", columns=[["data", "text"]],
                    segment=0, rows=count, bytes=len(payload),
                    sha256=hashlib.sha256(payload).hexdigest())
        manifest = dict(version=archive.VERSION, scope=rotation.SCOPE, tables=[part],
                        createdAt=f"2026-10-{day}T19:00:00+00:00",
                        sourceSchema="public", sourceDatabase="fixture", postgresVersion=160002)
        path = self.root / f"{day}.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            z.writestr("0.copy", payload)
            z.writestr("manifest.json", json.dumps(manifest))
        proof = dict(stamp=stamp, archiveId=f"legacy-archive-{day}",
                     receiptId=f"legacy-receipt-{day}", sha256=archive.digest(path))
        receipt = dict(archiveSha256=proof["sha256"], driveFileId=proof["archiveId"],
                       driveFolderId=self.drive.folder_id, version=archive.VERSION,
                       scope=rotation.SCOPE, restoreIsolation="separate-database-instance",
                       restoreVerified=True, remoteDownloadVerified=True,
                       evidenceDeleted=False, deletionPermitted=False)
        self.put(proof["archiveId"], f"bob-evidence-{stamp}.zip", path.read_bytes())
        self.put(proof["receiptId"], f"bob-evidence-{stamp}-verified.json",
                 json.dumps(receipt).encode())
        return proof

    def prepare(self):
        return legacy.prepare(self.drive, self.old, self.base, self.reservation,
                              work_directory=self.root)

    def test_prepare_retry_then_recover_without_old_zip(self):
        original = self.objects[self.old["archiveId"]]
        result = self.prepare()
        self.assertTrue(result["byteExactRemoteReadback"])
        self.assertFalse(result["deletionPermitted"])
        self.assertEqual(result["physicalBytesFreed"], 0)
        self.assertLess(result["recipeBytes"], len(original))
        self.assertEqual(result["protectedBase"], self.base)
        self.assertTrue(self.objects[self.old["archiveId"]] == original)
        self.drive.preflight.assert_called()
        self.assertEqual(self.prepare(), result)
        self.drive.upload.assert_called_once()
        self.api.delete.assert_not_called()
        # Verify independently while the original remains present; no metadata
        # request or download may access the old ZIP.
        self.api.get.reset_mock()
        self.drive.download.reset_mock()
        independent = self.root / "replacement-only.zip"
        legacy.recover(self.drive, self.old, self.base, result["recipeDriveFileId"], independent)
        self.assertEqual(independent.read_bytes(), original)
        self.assertNotIn(self.old["archiveId"],
                         [call.kwargs["fileId"] for call in self.api.get.call_args_list])
        self.assertNotIn(self.old["archiveId"],
                         [call.args[0] for call in self.drive.download.call_args_list])
        self.assertIn(self.old["archiveId"], self.objects)
        # Test recovery after hypothetical absence, without actually deleting Drive data.
        del self.objects[self.old["archiveId"]]
        out = self.root / "recovered.zip"
        legacy.recover(self.drive, self.old, self.base, result["recipeDriveFileId"], out)
        self.assertEqual(out.read_bytes(), original)
        self.api.delete.assert_not_called()

    def test_invalid_receipt_and_recovery_key_fail_before_upload(self):
        receipt_id = self.old["receiptId"]
        original = self.objects[receipt_id]
        receipt = json.loads(original)
        receipt["restoreVerified"] = False
        self.objects[receipt_id] = json.dumps(receipt).encode()
        with self.assertRaises(ValueError):
            self.prepare()
        self.objects[receipt_id] = original
        with patch.dict(os.environ, {"BOB_ARCHIVE_RECOVERY_ROOT_TOKEN": "wrong-fixture-key-" * 3}):
            with self.assertRaises(ValueError):
                self.prepare()
        self.drive.upload.assert_not_called()
        self.api.delete.assert_not_called()

    def test_quota_and_alias_stop_before_upload(self):
        self.drive.preflight.side_effect = ValueError("quota unavailable")
        with self.assertRaises(ValueError):
            self.prepare()
        self.drive.preflight.side_effect = None
        self.reservation.return_value = self.base["archiveId"]
        with self.assertRaises(ValueError):
            self.prepare()
        self.drive.upload.assert_not_called()
        self.api.delete.assert_not_called()

    def test_tampered_remote_recipe_rejected(self):
        result = self.prepare()
        recipe_id = result["recipeDriveFileId"]
        data = self.objects[recipe_id]
        self.objects[recipe_id] = data[:-1] + bytes([data[-1] ^ 1])
        with self.assertRaises(ValueError):
            self.prepare()
        self.drive.upload.assert_called_once()
        self.api.delete.assert_not_called()

    def test_recipe_inventory_protects_base_and_rejects_incomplete_listing(self):
        from archive_rotation_restore import incoming_recipe_references
        result = self.prepare()
        recipe_id = result["recipeDriveFileId"]
        entries = [dict(id=key, name=self.names[key], version=self.versions[key],
                        mimeType="application/octet-stream") for key in self.objects]
        listing = self.api.list.return_value.execute
        listing.return_value = {"files": entries}
        def refs(selector):
            return incoming_recipe_references(self.drive, selector["archiveId"],
                                              selector["sha256"], work_directory=self.root)
        self.assertEqual(refs(self.old), ())
        self.assertEqual(refs(self.base), (recipe_id,))
        listing.return_value = {"files": entries, "incompleteSearch": True}
        with self.assertRaises(ValueError):
            refs(self.old)
        listing.return_value = {"files": entries, "nextPageToken": "repeat"}
        with self.assertRaises(ValueError):
            refs(self.old)
        listing.return_value = {"files": entries}
        self.versions[recipe_id] = "2"
        with self.assertRaises(ValueError):
            refs(self.old)
        self.api.delete.assert_not_called()
