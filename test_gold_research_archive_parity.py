import io
import json
import unittest
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from gold_research_archive_parity import MINUTE, PAGE, external_page
from test_cloudflare_candle_delta import candles


class ArchiveParityTests(unittest.TestCase):
    def test_research_cursor_keeps_earlier_variants_and_crosses_window(self):
        bars = candles(PAGE+1)
        lower = bars[-1]["openTime"]
        at = datetime.fromtimestamp((lower+MINUTE)/1000, timezone.utc)
        stamp = at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        revisions = []
        for bar in bars:
            revisions.append(dict(source_key="biquote/1m",open_time=bar["openTime"],
                                  fingerprint="1"*64,payload=bar,recorded_at=stamp))
        revisions.append(dict(revisions[-1],fingerprint="2"*64))
        manifest = "a"*64
        delta = "b"*64

        class Opener:
            def __init__(self):
                self.calls = 0

            def open(self, request, timeout):
                self.calls += 1
                query = parse_qs(urlsplit(request.full_url).query)
                assert query["delta"] == [delta]
                assert request.headers["Authorization"] == "Bearer token"
                before = int(query["beforeOpenTime"][0])
                first, last = before-PAGE*MINUTE, before-MINUTE
                items = [row for row in revisions if first<=row["open_time"]<=last]
                return io.BytesIO(json.dumps(dict(key="biquote/1m",manifest=manifest,asOf=stamp,
                    firstOpenTime=first,lastOpenTime=last,nextBeforeOpenTime=first,
                    archiveRevisions=items)).encode())

        opener = Opener()
        result = external_page(opener,"token",manifest,at,[lower,"2"*64],(delta,))
        self.assertEqual(opener.calls, 1)
        self.assertEqual(len(result), PAGE)
        self.assertEqual(result[0], (lower,"1"*64,bars[-1]))
        self.assertEqual(result[-1][0], bars[1]["openTime"])
        opener = Opener()
        result = external_page(opener,"token",manifest,at,[lower,"1"*64],(delta,))
        self.assertEqual(opener.calls, 2)
        self.assertEqual(result[0][0], bars[-2]["openTime"])
        self.assertEqual(result[-1][0], bars[0]["openTime"])

    def test_all_series_use_their_own_clock_and_never_accept_native_d1_as_original(self):
        from candle_reliability import FRAMES, SOURCES
        for source, name in SOURCES.items():
            for frame, minutes in FRAMES.items():
                key = source + "/" + frame
                with self.subTest(key=key):
                    step = minutes * MINUTE
                    clock = 130 * step
                    at = datetime.fromtimestamp((clock + step) / 1000, timezone.utc)
                    stamp = at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                    bar = dict(openTime=clock, open=10, high=12, low=9, close=11,
                               isOpen=False, providerIsOpen=False, instrument="XAU/USD", source=name)
                    row = dict(source_key=key, open_time=clock, fingerprint="a"*64,
                               payload=bar, recorded_at=stamp)
                    manifest = "b"*64
                    calls = []
                    class Opener:
                        def __init__(self, wrong=False):
                            self.wrong=wrong
                        def open(self, request, timeout):
                            url=urlsplit(request.full_url)
                            self_path="/v1/candle-history/"+key+"/page"
                            if url.path != self_path:
                                raise AssertionError("wrong series route")
                            before=int(parse_qs(url.query)["beforeOpenTime"][0])
                            first=max(step,before-PAGE*step)
                            last=before-step
                            calls.append(before)
                            return io.BytesIO(json.dumps(dict(
                                key="xaus/1m" if self.wrong and key!="xaus/1m" else
                                    ("biquote/1m" if self.wrong else key),
                                manifest=manifest,asOf=stamp,
                                firstOpenTime=first,lastOpenTime=last,
                                nextBeforeOpenTime=first if first>step else None,
                                archiveRevisions=[row] if first<=clock<=last else [],
                                d1Revisions=[{"payload":bar,"digest":"c"*64}])).encode())
                    self.assertEqual(external_page(Opener(),"token",manifest,at,key=key),
                                     [(clock,"a"*64,bar)])
                    self.assertEqual(len(calls),2)
                    with self.assertRaisesRegex(ValueError,"boundary mismatch"):
                        external_page(Opener(True),"token",manifest,at,key=key)
                    with self.assertRaisesRegex(ValueError,"invalid comparison cursor"):
                        external_page(Opener(),"token",manifest,at,[clock+1,"a"*64],key=key)
        with self.assertRaisesRegex(ValueError,"invalid external archive series"):
            external_page(None,"token","a"*64,datetime.now(timezone.utc),key="unknown/1m")
