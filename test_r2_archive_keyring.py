"""Offline R2 key rotation and integrity tests. No real secrets or network."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from cryptography.exceptions import InvalidTag
from r2_archive_keyring import seal, unseal, key_id, MAGIC, OVERHEAD


class ArchiveKeyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.source=self.root/"source"
        self.original=b"synthetic research evidence\n"*50000
        self.source.write_bytes(self.original)
        self.sha=hashlib.sha256(self.original).hexdigest()
        self.old=b"o"*32
        self.new=b"n"*32

    def test_rotation_preserves_old_archives(self):
        a=self.root/"old.sealed"
        b=self.root/"new.sealed"
        old=seal(self.source,a,self.sha,key=self.old)
        new=seal(self.source,b,self.sha,key=self.new)
        self.assertNotEqual(old["keyId"],new["keyId"])
        self.assertEqual(old["keyId"],key_id(self.old))
        for path,proof in ((a,old),(b,new)):
            self.assertEqual(proof["ciphertextBytes"],len(self.original)+OVERHEAD)
            self.assertEqual(proof["ciphertextSha256"],hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertTrue(path.read_bytes().startswith(MAGIC))
            recovered=self.root/(path.name+".restored")
            recovery={key_id(self.old):self.old,key_id(self.new):self.new}
            result=unseal(path,recovered,self.sha,lookup_key=recovery.__getitem__)
            self.assertEqual(recovered.read_bytes(),self.original)
            self.assertFalse(result["deletionPermitted"])

    def test_wrong_key_missing_key_and_tamper(self):
        a=self.root/"sealed"
        seal(self.source,a,self.sha,key=self.old)
        out=self.root/"out"
        with self.assertRaisesRegex(ValueError,"key-unavailable"):
            unseal(a,out,self.sha,lookup_key=lambda _:self.new)
        with self.assertRaisesRegex(ValueError,"key-unavailable"):
            unseal(a,out,self.sha,lookup_key={}.__getitem__)
        corrupt=bytearray(a.read_bytes())
        corrupt[-1]^=1
        a.write_bytes(corrupt)
        with self.assertRaises(InvalidTag):
            unseal(a,out,self.sha,lookup_key=lambda _:self.old)
        self.assertFalse(out.exists())
        self.assertEqual(list(self.root.glob(".bob-r2-*")),[])

    def test_digest_and_existing_files_are_protected(self):
        out=self.root/"existing"
        out.write_bytes(b"retain")
        with self.assertRaises(FileExistsError):
            seal(self.source,out,self.sha,key=self.old)
        self.assertEqual(out.read_bytes(),b"retain")
        sealed=self.root/"sealed"
        with self.assertRaises(ValueError):
            seal(self.source,sealed,"0"*64,key=self.old)
        self.assertFalse(sealed.exists())
        seal(self.source,sealed,self.sha,key=self.old)
        with self.assertRaises(FileExistsError):
            unseal(sealed,out,self.sha,lookup_key=lambda _:self.old)
        self.assertEqual(out.read_bytes(),b"retain")
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_distinct_nonce_and_strict_key_size(self):
        a=self.root/"first"
        b=self.root/"second"
        seal(self.source,a,self.sha,key=self.old)
        seal(self.source,b,self.sha,key=self.old)
        self.assertNotEqual(a.read_bytes(),b.read_bytes())
        for key in (b"",b"x"*31,"x"*32):
            with self.assertRaises(ValueError):
                key_id(key)


if __name__=="__main__":
    unittest.main()
