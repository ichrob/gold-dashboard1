import hashlib
import hmac
import unittest
from unittest.mock import patch
from r2_render_bridge_probe import BODY,PATH,sign_probe,probe_once


class RenderBridgeProbeTests(unittest.TestCase):
    def test_signature_contract(self):
        key=bytes(range(32))
        nonce="a"*32
        stamp=1795881600
        headers=sign_probe(key,now=stamp,nonce=nonce)
        canonical=f"BOB-R2-CANARY-V1\nPOST\n{PATH}\n{stamp}\n{nonce}\n{hashlib.sha256(BODY).hexdigest()}"
        self.assertEqual(headers["X-Bob-Signature"],hmac.new(key,canonical.encode(),hashlib.sha256).hexdigest())
        self.assertNotEqual(sign_probe(key,now=stamp,nonce="b"*32)["X-Bob-Signature"],headers["X-Bob-Signature"])

    def test_no_network_without_opt_in_or_exact_origin(self):
        with patch("r2_render_bridge_probe.urllib.request.build_opener") as opener:
            for origin,verified,enabled in [
                ("https://pilot.workers.dev","https://pilot.workers.dev",False),
                ("https://wrong.workers.dev","https://pilot.workers.dev",True),
                ("http://pilot.workers.dev","http://pilot.workers.dev",True),
                ("https://pilot.workers.dev/path","https://pilot.workers.dev/path",True),
                ("https://pilot.workers.dev.evil.example","https://pilot.workers.dev.evil.example",True)
            ]:
                with self.assertRaises(ValueError):
                    probe_once(origin,b"k"*32,verified_origin=verified,enabled=enabled)
            opener.assert_not_called()

    def test_strict_secret_and_challenge(self):
        for key in (b"",b"x"*31,b"x"*33):
            with self.assertRaises(ValueError):
                sign_probe(key)
        with self.assertRaises(ValueError):
            sign_probe(b"k"*32,now=1,nonce="wrong")


if __name__=="__main__":
    unittest.main()
