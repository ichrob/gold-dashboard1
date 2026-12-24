import gzip
import json
import unittest
from unittest.mock import Mock
from cryptography.hazmat.primitives.asymmetric import rsa
import handset_list_archive_proof as p


class HandsetListProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.device, cls.recovery, cls.receipt, cls.stranger = [
            rsa.generate_private_key(public_exponent=65537,key_size=2048) for _ in range(4)]
        cls.batch = "a"*32
        cls.raw = json.dumps({"batchId":cls.batch,"images":[{"original":"XYZ"*25000}],
                              "appText":"GOLD", "localRecognitionRevision":12},
                             separators=(",",":")).encode()
        cls.zipped = gzip.compress(cls.raw,mtime=0)
        cls.now = 1_800_000_000_000

    def setUp(self):
        self.m,self.sig,self.cipher=p.seal(self.zipped,p.digest(self.raw),len(self.raw),
                self.batch,self.recovery.public_key(),self.device)
        self.ok=p.Admission(True,True,True)
        self.reserve=Mock(return_value="reserved")
        self.objects={}
        def put(k,data,sha):
            if k in self.objects: raise ValueError("overwrite")
            self.assertEqual(p.digest(data),sha)
            self.objects[k]=("opaque-version-1",bytes(bytearray(data)))
            return "opaque-version-1"
        self.put=Mock(side_effect=put)
        def get(k,v,size):
            version,data=self.objects[k]
            self.assertEqual(size,len(data))
            return version,bytes(bytearray(data))
        self.get=Mock(side_effect=get)

    def upload(self,**overrides):
        kwargs=dict(device_public=self.device.public_key(),encryption_key_id=p.pubid(self.recovery),
         admission=self.ok,reservation_id="write-one",reserve=self.reserve,put_once=self.put)
        kwargs.update(overrides)
        return p.upload(self.m,self.sig,self.cipher,**kwargs)

    def restore(self,u,**overrides):
        kwargs=dict(device_public=self.device.public_key(),recovery_private=self.recovery,
            receipt_private=self.receipt,admission=self.ok,reservation_id="read-one",
            reserve=self.reserve,get_version=self.get,now_ms=self.now)
        kwargs.update(overrides)
        return p.restore(self.m,self.sig,u,**kwargs)

    def verify(self,r,s,**overrides):
        kwargs=dict(receipt_public=self.receipt.public_key(),expected_version="opaque-version-1",
                    local_gzip=self.zipped,now_ms=self.now)
        kwargs.update(overrides)
        return p.verify_receipt(self.m,r,s,**kwargs)

    def test_complete_separate_readback_and_exact_original(self):
        u=self.upload()
        self.assertFalse(u["externalRestoreVerified"])
        self.assertFalse(u["deletionPermitted"])
        r,s=self.restore(u)
        self.assertEqual(r["sourceSha256"],p.digest(self.raw))
        self.assertEqual(r["gzipSha256"],p.digest(self.zipped))
        self.assertEqual(r["objectVersion"],"opaque-version-1")
        self.assertEqual(self.verify(r,s),{"externalRestoreVerified":True,
            "exactLocalCopyVerified":True,"deletionPermitted":False})
        self.put.assert_called_once()
        self.get.assert_called_once()
        self.reserve.assert_any_call("write-one",added_bytes=len(self.cipher),class_a=1,class_b=0)
        self.reserve.assert_any_call("read-one",added_bytes=0,class_a=0,class_b=1)
        self.assertNotIn(self.raw,self.cipher)
        self.assertNotIn(self.zipped,self.cipher)

    def test_preconditions_and_account_reservation_fail_before_provider_call(self):
        for blocked in (p.Admission(False,True,True),p.Admission(True,False,True),
                        p.Admission(True,True,False)):
            with self.assertRaises(ValueError): self.upload(admission=blocked)
        self.reserve.assert_not_called()
        self.put.assert_not_called()
        self.reserve.return_value="denied"
        with self.assertRaisesRegex(ValueError,"budget"): self.upload()
        self.put.assert_not_called()

    def test_tampered_manifest_or_wrong_device_blocks_upload(self):
        with self.assertRaises(ValueError): self.upload(device_public=self.stranger.public_key())
        m=dict(self.m,sourceBytes=self.m["sourceBytes"]+1)
        with self.assertRaises(ValueError): p.verify_device_manifest(m,self.sig,
                            self.device.public_key(),p.pubid(self.recovery))
        self.put.assert_not_called()
        self.reserve.assert_not_called()

    def test_remote_version_and_ciphertext_must_match(self):
        u=self.upload()
        for observed,data in (("wrong-version",self.cipher),
                              ("opaque-version-1",self.cipher[:-1]+bytes([self.cipher[-1] ^ 1])),
                              ("opaque-version-1",self.cipher[:-1])):
            with self.assertRaises(ValueError): self.restore(u,get_version=lambda *a:(observed,data))
        with self.assertRaises(ValueError): self.restore(u,recovery_private=self.stranger)
        with self.assertRaises(ValueError): self.restore(u,receipt_private=self.recovery)

    def test_receipt_cannot_authorize_another_version_key_or_local_copy(self):
        r,s=self.restore(self.upload())
        with self.assertRaises(ValueError): self.verify(r,s,expected_version="newer")
        with self.assertRaises(ValueError): self.verify(r,s,receipt_public=self.stranger.public_key())
        with self.assertRaises(ValueError): self.verify(r,s,local_gzip=self.zipped+b"x")
        with self.assertRaises(ValueError): self.verify(r,s,now_ms=self.now+p.RECEIPT_MAX_AGE_MS+1)
        with self.assertRaises(ValueError): self.verify(dict(r,sourceBytes=r["sourceBytes"]+1),s)
        with self.assertRaises(ValueError): self.verify(r,("A" if s[0]!="A" else "B")+s[1:])

    def test_cannot_substitute_gzip_of_other_original_or_duplicate_batch(self):
        other=b'{"batchId":"'+b'b'*32+b'"}'
        with self.assertRaises(ValueError): p.seal(gzip.compress(other),p.digest(other),len(other),
                        self.batch,self.recovery.public_key(),self.device)
        dupe=b'{"batchId":"'+b'a'*32+b'","batchId":"'+b'a'*32+b'"}'
        with self.assertRaises(ValueError): p.seal(gzip.compress(dupe),p.digest(dupe),len(dupe),
                        self.batch,self.recovery.public_key(),self.device)


if __name__ == "__main__":
    unittest.main()
