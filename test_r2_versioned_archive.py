"""Synthetic writer/reader integration, no Cloudflare calls."""
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from r2_versioned_archive import upload,recover
from r2_archive_keyring import key_id


class ArchiveIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"source"
        self.source.write_bytes(b"synthetic archive evidence")
        self.sha=hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.key=b"k"*32
        self.remote=self.root/"remote"
        self.writer=Mock()
        self.reader=Mock()
        self.writer.put_once.side_effect=lambda key,src,size,checksum:shutil.copyfile(src,self.remote)
        self.writer.get_once.side_effect=lambda key,dst,size:shutil.copyfile(self.remote,dst)
        self.reader.get_once.side_effect=lambda key,dst,size:shutil.copyfile(self.remote,dst)
        self.reserve=Mock(return_value="reserved")

    def upload(self,**kwargs):
        args=dict(transport=self.writer,reserve=self.reserve,archive_key=self.key,
                  private_standard_verified=True,independent_key_backup_verified=True)
        args.update(kwargs)
        return upload(self.source,self.sha,"write",**args)

    def recover(self,proof,**kwargs):
        args=dict(read_transport=self.reader,reserve=self.reserve,
                  recovery_key_lookup={key_id(self.key):self.key}.__getitem__,
                  private_standard_verified=True)
        args.update(kwargs)
        return recover(proof,self.root/"recovered","restore",**args)

    def test_separate_readback_reservation(self):
        proof=self.upload()
        self.assertFalse(proof["independentRestoreVerified"])
        self.assertFalse(proof["deletionPermitted"])
        self.reserve.assert_called_once_with("write",added_bytes=proof["ciphertextBytes"],class_a=1,class_b=1)
        result=self.recover(proof)
        self.assertTrue(result["byteRecoveryVerified"])
        self.assertFalse(result["databaseRestoreVerified"])
        self.assertFalse(result["deletionPermitted"])
        self.assertEqual((self.root/"recovered").read_bytes(),self.source.read_bytes())
        self.reserve.assert_called_with("restore",added_bytes=0,class_a=0,class_b=1)
        self.reader.get_once.assert_called_once()

    def test_missing_backup_and_denied_budget(self):
        with self.assertRaisesRegex(ValueError,"prerequisites"):
            self.upload(independent_key_backup_verified=False)
        self.reserve.assert_not_called()
        self.reserve.return_value="denied"
        with self.assertRaisesRegex(ValueError,"budget"):
            self.upload()
        self.writer.put_once.assert_not_called()

    def test_wrong_recovery_key_and_tampered_proof(self):
        proof=self.upload()
        with self.assertRaisesRegex(ValueError,"recovery-key"):
            self.recover(proof,recovery_key_lookup=lambda _:b"z"*32)
        with self.assertRaisesRegex(ValueError,"proof-invalid"):
            self.recover({**proof,"key":"other"})
        self.reader.get_once.assert_not_called()

    def test_corrupted_remote_never_published(self):
        proof=self.upload()
        b=bytearray(self.remote.read_bytes())
        b[-1]^=1
        self.remote.write_bytes(b)
        with self.assertRaisesRegex(ValueError,"readback-mismatch"):
            self.recover(proof)
        self.assertFalse((self.root/"recovered").exists())


if __name__=="__main__":
    unittest.main()
