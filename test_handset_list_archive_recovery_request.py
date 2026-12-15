import gzip
import json
import unittest
from cryptography.hazmat.primitives.asymmetric import rsa
import handset_list_archive_proof as p
import handset_list_archive_recovery_request as r


class RecoveryRequestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.device,cls.encryption,cls.receipt=[rsa.generate_private_key(public_exponent=65537,key_size=2048) for _ in range(3)]
        raw=json.dumps({"batchId":"a"*32,"images":[{"png":"test"}]}).encode()
        cls.m,cls.s,cls.c=p.seal(gzip.compress(raw),p.digest(raw),len(raw),"a"*32,cls.encryption.public_key(),cls.device)

    def headers(self,**changes):
        args={"device_public":self.device.public_key(),"encryption_key_id":p.pubid(self.encryption),
              "receipt_private":self.receipt,"receipt_key_id":p.pubid(self.receipt),"now_ms":1_800_000_000_000}
        args.update(changes)
        return r.recovery_headers(self.m,self.s,"v1",**args)

    def test_independent_signature_domain_and_exact_version(self):
        h=self.headers(); raw=p._dec(h["X-Bob-Manifest"],4096)
        msg="\n".join((r.DOMAIN,"POST","/v1/recover",h["X-Bob-Request-Time"],
                         h["X-Bob-Request-Nonce"],p.digest(raw),"v1")).encode()
        p._verify(self.receipt.public_key(),h["X-Bob-Request-Signature"],msg)
        self.assertNotEqual(h["X-Bob-Request-Nonce"],self.headers()["X-Bob-Request-Nonce"])
        with self.assertRaises(ValueError):p._verify(self.device.public_key(),h["X-Bob-Request-Signature"],msg)
        with self.assertRaises(ValueError):self.headers(receipt_private=self.device,receipt_key_id=p.pubid(self.device))
        with self.assertRaises(ValueError):self.headers(receipt_private=self.encryption,receipt_key_id=p.pubid(self.encryption))

    def test_recovery_body_checks_before_decrypting(self):
        h={"X-Bob-Object-Version":"v1","X-Bob-Ciphertext-Sha256":self.m["ciphertextSha256"],
           "Content-Length":str(len(self.c)),"Content-Type":"application/octet-stream"}
        self.assertEqual(r.checked_ciphertext(self.m,"v1",200,h,self.c),("v1",self.c))
        for bad in ({**h,"X-Bob-Object-Version":"v2"},{**h,"Content-Length":"0"},
                    {**h,"x-bob-object-version":"v1"},{**h,"Content-Type":"text/html"}):
            with self.assertRaises(ValueError):r.checked_ciphertext(self.m,"v1",200,bad,self.c)
        with self.assertRaises(ValueError):r.checked_ciphertext(self.m,"v1",302,h,self.c)
        with self.assertRaises(ValueError):r.checked_ciphertext(self.m,"v1",200,h,self.c[:-1]+bytes([self.c[-1]^1]))


if __name__=="__main__":
    unittest.main()
