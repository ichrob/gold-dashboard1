"""Reference handset candidate and request tests, no network or production keys."""
import base64
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding


@unittest.skipUnless(shutil.which("java"), "Java runtime unavailable")
class HandsetClientTest(unittest.TestCase):
    def test_candidate_and_signed_requests_match_worker_wire_contract(self):
        src = Path(__file__).resolve().parent / "ops/handset-list-archive/reference-java"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            classes=root/"classes"; classes.mkdir()
            compiler=[shutil.which("javac")] if shutil.which("javac") else [
                "java","-m","jdk.compiler/com.sun.tools.javac.Main"]
            subprocess.run(compiler+["-d",str(classes)]+[str(src/f) for f in (
                "HandsetListArchiveEnvelope.java","HandsetArchiveCandidatePolicy.java",
                "HandsetArchiveRequest.java","HandsetArchiveClientTest.java")],
                check=True,capture_output=True,timeout=40)
            subprocess.run(["java","-cp",str(classes),"ch.bob.degirocompanion.HandsetArchiveClientTest",str(root)],
                check=True,capture_output=True,timeout=20)
            def un64(s):
                return base64.urlsafe_b64decode(s+"="*((-len(s))%4))
            h=dict(line.split(":",1) for line in (root/"request.headers").read_text().splitlines())
            self.assertEqual(set(h),{"X-Bob-Manifest","X-Bob-Manifest-Signature","X-Bob-Request-Time",
                                    "X-Bob-Request-Nonce","X-Bob-Request-Signature"})
            manifest=un64(h["X-Bob-Manifest"])
            key=serialization.load_der_public_key((root/"device-public.der").read_bytes())
            key.verify(un64(h["X-Bob-Manifest-Signature"]),manifest,padding.PKCS1v15(),hashes.SHA256())
            canonical="\n".join(("bob-handset-list-transport-v1","POST","/v1/archive",h["X-Bob-Request-Time"],
                                  h["X-Bob-Request-Nonce"],hashlib.sha256(manifest).hexdigest(),"-")).encode()
            key.verify(un64(h["X-Bob-Request-Signature"]),canonical,padding.PKCS1v15(),hashes.SHA256())
            restore=dict(line.split(":",1) for line in (root/"restore.headers").read_text().splitlines())
            self.assertEqual(set(restore),set(h)|{"X-Bob-Object-Version"})
            self.assertEqual(restore["X-Bob-Manifest"],h["X-Bob-Manifest"])
            self.assertEqual(restore["X-Bob-Object-Version"],"synthetic-version")
            rcanon="\n".join(("bob-handset-list-transport-v1","POST","/v1/restore-proof",
                restore["X-Bob-Request-Time"],restore["X-Bob-Request-Nonce"],
                hashlib.sha256(manifest).hexdigest(),restore["X-Bob-Object-Version"])).encode()
            key.verify(un64(restore["X-Bob-Request-Signature"]),rcanon,padding.PKCS1v15(),hashes.SHA256())
            self.assertEqual(manifest.decode().splitlines()[1],"d"*32)
            self.assertEqual(manifest.decode().splitlines()[9],hashlib.sha256((root/"cipher.bin").read_bytes()).hexdigest())


if __name__=="__main__":
    unittest.main()
