"""Offline R2 pilot tests. No AWS or Cloudflare credentials or calls."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from r2_archive_transfer import transfer_pilot, SingleRequestR2


class FakeTransport:
    def __init__(self, *, corrupt=False, fail_write=False):
        self.corrupt = corrupt
        self.fail_write = fail_write
        self.calls = []
        self.objects = {}

    def put_once(self, key, path, size, checksum):
        self.calls.append("put")
        if self.fail_write:
            raise OSError("private provider message")
        data = Path(path).read_bytes()
        assert len(data) == size and hashlib.sha256(data).hexdigest() == checksum
        if key in self.objects:
            raise ValueError("overwrite")
        self.objects[key] = data

    def get_once(self, key, destination, size):
        self.calls.append("get")
        data = self.objects[key]
        if self.corrupt:
            data = data[:-1] + bytes([data[-1] ^ 1])
        Path(destination).write_bytes(data)


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "original"
        self.original = b"synthetic private fixture" * 20
        self.src.write_bytes(self.original)
        self.sha = hashlib.sha256(self.original).hexdigest()
        self.seen = []
        self.transport = FakeTransport()
        env = patch.dict(os.environ, PUSH_SERVICE_TOKEN="offline-fixture-key-" + "x"*32)
        env.start()
        self.addCleanup(env.stop)

    def reserve(self, key, **counts):
        self.seen.append((key, counts))
        return "reserved"

    def run_pilot(self, **kwargs):
        args = dict(transport=self.transport, reserve=self.reserve,
                    private_standard_verified=True)
        args.update(kwargs)
        return transfer_pilot(self.src, self.sha, "test-id", **args)

    def test_roundtrip(self):
        result = self.run_pilot()
        self.assertEqual(self.transport.calls, ["put", "get"])
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(self.seen[0][1], dict(added_bytes=result["ciphertextBytes"], class_a=1, class_b=1))
        self.assertTrue(result["encryptionVerified"])
        self.assertTrue(result["remoteDownloadVerified"])
        self.assertFalse(result["restoreVerified"])
        self.assertFalse(result["deletionPermitted"])
        self.assertEqual(self.src.read_bytes(), self.original)
        self.assertNotIn(self.original, next(iter(self.transport.objects.values())))

    def test_missing_bucket_proof(self):
        with self.assertRaisesRegex(ValueError, "private-standard"):
            self.run_pilot(private_standard_verified=False)
        self.assertFalse(self.seen)
        self.assertFalse(self.transport.calls)

    def test_denied_budget(self):
        with self.assertRaisesRegex(ValueError, "budget-reservation"):
            self.run_pilot(reserve=lambda *args, **kwargs: "storage-cap")
        self.assertFalse(self.transport.calls)

    def test_corrupt_download(self):
        self.transport.corrupt = True
        with self.assertRaisesRegex(ValueError, "ciphertext-readback"):
            self.run_pilot()
        self.assertEqual(self.transport.calls, ["put", "get"])
        self.assertEqual(self.src.read_bytes(), self.original)

    def test_ambiguous_write_is_not_retried(self):
        self.transport.fail_write = True
        with self.assertRaisesRegex(RuntimeError, "^r2-write-unconfirmed$"):
            self.run_pilot()
        self.assertEqual(self.transport.calls, ["put"])
        self.assertEqual(len(self.seen), 1)
        self.assertEqual(self.src.read_bytes(), self.original)

    def test_source_digest_mismatch(self):
        self.src.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "source-digest-mismatch"):
            self.run_pilot()
        self.assertFalse(self.seen)
        self.assertFalse(self.transport.calls)

    def test_invalid_endpoint_and_credentials(self):
        for account, bucket, key in [
            ("example.org", "bob-test", "key"),
            ("a"*32, "../private", "key"),
            ("a"*32, "bob-test", ""),
        ]:
            with self.assertRaises(ValueError):
                SingleRequestR2(account, bucket, key, "secret")


if __name__ == "__main__":
    unittest.main()
