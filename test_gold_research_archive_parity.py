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
