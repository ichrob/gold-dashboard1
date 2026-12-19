"""Actual Java native transport envelope through Python verification and revision store."""
import json, pathlib, subprocess, tempfile, unittest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from owner_policy_v44 import PolicyService, DEFAULT
ROOT=pathlib.Path(__file__).parent
class TestJavaInterop(unittest.TestCase):
 def test_native_request_wire(self):
    with tempfile.TemporaryDirectory() as tmp:
     t=pathlib.Path(tmp);key=ec.generate_private_key(ec.SECP256R1());f=t/'ephemeral.der';f.write_bytes(key.private_bytes(Encoding.DER,PrivateFormat.PKCS8,NoEncryption()));
     subprocess.run(['java','-m','jdk.compiler/com.sun.tools.javac.Main','-d',tmp,str(ROOT/'client/V44PolicyClient.java'),str(ROOT/'client/V44TestSigner.java')],check=True,capture_output=True)
     s=PolicyService(str(t/'v44.sqlite'),key.public_key(),'unit-owner-v44')
     def request(action,*args):
      out=subprocess.check_output(['java','-cp',tmp,'ch.robert.bobowner151.V44TestSigner',str(f),action,*args],text=True)
      return s.handle(json.loads(out))
     self.assertEqual(request('read')['revision'],0)
     p=request('preview');a=request('apply',p['draft']['id'],p['digest']);self.assertEqual(a['policy']['limit'],50)
     self.assertEqual(request('read')['revision'],1)
     r=request('restore');b=request('apply',r['draft']['id'],r['digest']);self.assertEqual(b['policy'],DEFAULT);self.assertEqual(b['revision'],2)
if __name__=='__main__':unittest.main(verbosity=2)
