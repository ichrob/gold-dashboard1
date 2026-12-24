"""Actual synthetic local unlink only after independently restored signed evidence.
No production keys, devices, provider or deletion outside TemporaryDirectory.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import handset_list_archive_proof as p


@unittest.skipUnless(shutil.which("java"),"Java runtime unavailable")
class CleanupTest(unittest.TestCase):
    NOW=1_800_000_000_000
    @classmethod
    def setUpClass(cls):
        cls.build=tempfile.TemporaryDirectory()
        cls.out=Path(cls.build.name)
        src=Path(__file__).resolve().parent/"ops/handset-list-archive/reference-java"
        compiler=[shutil.which("javac")] if shutil.which("javac") else ["java","-m","jdk.compiler/com.sun.tools.javac.Main"]
        subprocess.run(compiler+["-d",str(cls.out)]+[str(src/f) for f in (
            "HandsetListArchiveEnvelope.java","HandsetArchiveCandidatePolicy.java","HandsetArchiveCleanup.java","HandsetArchiveCleanupTest.java")],
            check=True,capture_output=True,timeout=40)
        cls.device,cls.encrypt,cls.signer=[rsa.generate_private_key(public_exponent=65537,key_size=2048) for _ in range(3)]
    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def scenario(self,mode):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def named(c):return root/("morning-list-confirmed-"+c*32+".json.gz")
            for i,c in enumerate("abcde"):
                raw=json.dumps({"batchId":c*32,"images":[{"png":"abc"*100}]}).encode()
                named(c).write_bytes(gzip.compress(raw,mtime=0))
                timestamp=(self.NOW-i*100000)/1000
                os.utime(named(c),(timestamp,timestamp))
            target=named("e")
            original=target.read_bytes()
            source=gzip.decompress(original)
            m,ms,cipher=p.seal(original,p.digest(source),len(source),"e"*32,self.encrypt.public_key(),self.device)
            # The independent Python restorer decrypts the stored immutable object.
            objects={}
            def put(key,data,digest):
                self.assertNotIn(key,objects);self.assertEqual(p.digest(data),digest)
                objects[key]=("synthetic-v1",bytes(bytearray(data)));return "synthetic-v1"
            def get(key,version,size):
                self.assertEqual(objects[key][0],version);self.assertEqual(len(objects[key][1]),size);return objects[key]
            admission=p.Admission(True,True,True)
            u=p.upload(m,ms,cipher,device_public=self.device.public_key(),encryption_key_id=p.pubid(self.encrypt),
                        admission=admission,reservation_id="write",reserve=lambda *a,**kw:"reserved",put_once=put)
            r,rs=p.restore(m,ms,u,device_public=self.device.public_key(),recovery_private=self.encrypt,
                receipt_private=self.signer,admission=admission,reservation_id="read",reserve=lambda *a,**kw:"reserved",get_version=get,
                now_ms=self.NOW-(600001 if mode=="stale" else 0))
            (root/"manifest").write_bytes(p.manifest_bytes(m));(root/"device-signature").write_text(ms)
            (root/"receipt").write_bytes(p.receipt_bytes(r));(root/"receipt-signature").write_text(rs)
            for name,key in (("device",self.device),("receipt",self.signer)):
                (root/(name+"-public.der")).write_bytes(key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
            if mode=="changed":
                target.write_bytes(gzip.compress(source+b" ",mtime=0))
                t=(self.NOW-400000)/1000;os.utime(target,(t,t))
            elif mode=="latest":
                os.utime(target,(self.NOW/1000,self.NOW/1000))
            elif mode=="tie":
                t=(self.NOW-200000)/1000;os.utime(target,(t,t))
            elif mode=="pending":(root/"morning-list-pending.json").write_text("pending")
            elif mode=="legacy":(root/("morning-list-received-"+"e"*32+".json.gz")).write_bytes(original)
            elif mode=="raw":(root/("morning-list-confirmed-"+"e"*32+".json")).write_bytes(source)
            elif mode=="journal":
                journal="\n".join(("bob-handset-cleanup-evidence-v1",p._enc(p.manifest_bytes(m)),ms,p._enc(p.receipt_bytes(r)),rs)).encode()
                catalog=root/"morning-list-external-receipts";catalog.mkdir()
                (catalog/(hashlib.sha256(journal).hexdigest()+".receipt")).write_bytes(b"incomplete")
            before={x.name:x.read_bytes() for x in root.glob("morning-list-confirmed-*.json.gz")}
            result=subprocess.run(["java","-cp",str(self.out),"ch.bob.degirocompanion.HandsetArchiveCleanupTest",
                str(root),mode,str(self.NOW)],check=True,capture_output=True,text=True,timeout=20)
            if mode=="success":
                self.assertEqual(result.stdout.strip(),"REMOVED")
                self.assertFalse(target.exists())
                journals=list((root/"morning-list-external-receipts").glob("*.receipt"))
                self.assertEqual(len(journals),1)
                contents=journals[0].read_bytes()
                self.assertEqual(journals[0].stem,hashlib.sha256(contents).hexdigest())
                self.assertIn(rs.encode(),contents)
            else:
                self.assertTrue(result.stdout.strip().startswith("RETAINED"),result.stdout)
                self.assertEqual(target.read_bytes(),before[target.name])
            for c in "abcd":self.assertEqual(named(c).read_bytes(),before[named(c).name])
            self.assertEqual(objects[u["objectKey"]][1],cipher)

    def test_verified_synthetic_archive_removed_and_receipt_persisted(self):
        self.scenario("success")
    def test_protections_and_ambiguous_evidence_keep_original(self):
        for mode in ("active","fallback","latest","tie","pending","legacy","raw","busy","incomplete","changes",
                     "device","escrow","lock","budget","catalog","disabled","expired","manifest","signature",
                     "version","stale","changed","journal"):
            with self.subTest(mode=mode):self.scenario(mode)


if __name__=="__main__":
    unittest.main()
