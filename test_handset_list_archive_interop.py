"""Cross-runtime test with never-production generated keys and in-memory mock object store."""
from pathlib import Path
import tempfile
import subprocess
import shutil
import json
import gzip
import unittest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import handset_list_archive_proof as p


@unittest.skipUnless(shutil.which("java"), "Java runtime unavailable")
class InteropTest(unittest.TestCase):
    def test_java_to_independent_python_to_java(self):
        src=Path(__file__).resolve().parent/"ops/handset-list-archive/reference-java"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            out=root/"classes";out.mkdir()
            compiler=[shutil.which("javac")] if shutil.which("javac") else [
                "java","-m","jdk.compiler/com.sun.tools.javac.Main"]
            subprocess.run(compiler+["-d",str(out)]+[str(src/f) for f in
                ("HandsetListArchiveEnvelope.java","HandsetArchiveInterop.java")],
                check=True,capture_output=True,timeout=40)
            keys=[rsa.generate_private_key(public_exponent=65537,key_size=2048) for _ in range(3)]
            device,recovery,receipt=keys
            for label,key in zip(("device","recovery","receipt"),keys):
                (root/(label+"-public.der")).write_bytes(key.public_key().public_bytes(
                    serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
            (root/"device-private.der").write_bytes(device.private_bytes(
                    serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            raw=json.dumps({"batchId":"a"*32,"images":[{"original":"abcde"*50000}],"extra":"€"},
                           ensure_ascii=False,separators=(",",":")).encode()
            source=root/("morning-list-confirmed-"+"a"*32+".json.gz")
            source.write_bytes(gzip.compress(raw,mtime=0))
            def java(*args,ok=True):
                result=subprocess.run(["java","-cp",str(out),
                       "ch.bob.degirocompanion.HandsetArchiveInterop",*map(str,args)],
                       capture_output=True,text=True,timeout=20)
                self.assertEqual(result.returncode==0,ok,result.stderr)
            legacy=root/("morning-list-received-"+"a"*32+".json.gz")
            source.rename(legacy)
            java("seal",root,legacy,ok=False)  # Ambiguous legacy names must not authorize an upload.
            legacy.rename(source)
            java("seal",root)
            vals=(root/"manifest").read_text().split("\n")
            m={k:int(v) if k.endswith("Bytes") else v for k,v in zip(p.MANIFEST_FIELDS,vals)}
            sig=(root/"device-signature").read_text()
            cipher=(root/"ciphertext").read_bytes()
            objects={};admission=p.Admission(True,True,True)
            def put(key,data,digest):
                self.assertNotIn(key,objects)
                self.assertEqual(p.digest(data),digest)
                objects[key]=("version-interop",bytes(bytearray(data)))
                return "version-interop"
            def get(key,version,size):
                self.assertEqual(len(objects[key][1]),size)
                return objects[key]
            u=p.upload(m,sig,cipher,device_public=device.public_key(),encryption_key_id=p.pubid(recovery),
                admission=admission,reservation_id="synthetic-write",reserve=lambda *a,**kw:"reserved",put_once=put)
            now=1_800_000_000_000
            r,s=p.restore(m,sig,u,device_public=device.public_key(),recovery_private=recovery,
                receipt_private=receipt,admission=admission,reservation_id="synthetic-read",
                reserve=lambda *a,**kw:"reserved",get_version=get,now_ms=now)
            (root/"receipt").write_bytes(p.receipt_bytes(r))
            (root/"receipt-signature").write_text(s)
            java("verify",root,"version-interop",now)
            java("verify",root,"different-version",now,ok=False)
            java("verify",root,"version-interop",now+p.RECEIPT_MAX_AGE_MS+1,ok=False)
            source.write_bytes(gzip.compress(raw+b"\n",mtime=0))
            java("verify",root,"version-interop",now,ok=False)
            self.assertTrue(source.exists())


if __name__=="__main__":
    unittest.main()
