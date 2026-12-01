import base64
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from test_gold_research_archive import FakeConnection
from test_gold_intraday_research import bars
import candle_reliability
import gold_research_archive as archive
import gold_research_handoff as handoff
from gold_research_handset_data import read_archive


class HandoffTest(unittest.TestCase):
    def test_signed_body_and_clock(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        stamp, body = "1795806000", b'{"action":"ping"}'
        sig = key.sign(handoff.signed_message(stamp,body),padding.PKCS1v15(),hashes.SHA256())
        headers = {"X-Device-Time":stamp,"X-Device-Signature":base64.b64encode(sig).decode()}
        with patch.dict(os.environ,{"BOB_RESEARCH_DEVICE_PUBLIC_KEY":base64.b64encode(public).decode()}):
            with patch("time.time",return_value=int(stamp)):
                self.assertTrue(handoff.authorized(headers,body))
                self.assertFalse(handoff.authorized(headers,body+b" "))
                self.assertFalse(handoff.authorized({},body))
            with patch("time.time",return_value=int(stamp)+61):
                self.assertFalse(handoff.authorized(headers,body))

    def test_paged_input_equivalent_including_duplicate_and_cutoff(self):
        raw = bars(601)[1:]
        for b in raw:
            b["source"] = candle_reliability.SOURCES["biquote"]
        records = [(b["openTime"],"f",b) for b in reversed(raw)]
        records.insert(128,(records[127][0],"e",records[127][2]))
        at = datetime(2026,11,27,19,tzinfo=timezone.utc)
        def page(action, before):
            return {"rows":[r for r in records if before is None or list(r[:2])<before][:handoff.PAGE]}
        with patch.object(archive,"MAX_RECORDS",513):
            actual = read_archive(page,at)
        self.assertEqual(actual,archive.read_rows(FakeConnection(records[:514]),as_of=at,limit=513))

    def test_ping_and_closed_market_do_not_open_database(self):
        at = datetime(2026,11,29,19,tzinfo=timezone.utc)
        self.assertEqual(handoff.handle(None,{"action":"ping"},at),{"status":"paired"})
        with patch.object(handoff.daily,"enabled",return_value=True):
            self.assertEqual(handoff.handle(None,{"action":"page","cutoff":int(at.timestamp())},at),{"status":"market_closed"})
