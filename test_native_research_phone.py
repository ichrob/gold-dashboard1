import hashlib
import importlib.util
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

module = Path(__file__).parent / 'android_companion/app/src/main/python/bob_native_research.py'
spec = importlib.util.spec_from_file_location('bob_native_research', module)
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


class NativeResearchTest(unittest.TestCase):
    def setUp(self):
        self.cutoff = 1796238000
        self.before = self.cutoff * 1000 // 60000 * 60000
        self.first = self.before - 128 * 60000
        stamp = datetime.fromtimestamp(self.cutoff, timezone.utc).isoformat()
        self.rows = []
        for i in range(128):
            t = self.first + i * 60000
            bar = dict(openTime=t, open=1, high=2, low=1, close=2, source=native.SOURCE,
                       instrument="XAU/USD", isOpen=False, providerIsOpen=False)
            self.rows.append(dict(open_time=t, source_key="biquote/1m", fingerprint="a"*64,
                                  recorded_at=stamp, payload=bar))
        self.page = dict(firstOpenTime=self.first,lastOpenTime=self.before-60000,
                         nextBeforeOpenTime=self.first,key="biquote/1m",archiveRevisions=self.rows,d1Revisions=[])
        self.bridge = Mock()

    def calculate(self):
        self.bridge.page.return_value = json.dumps(self.page)
        with patch.object(native.core, 'MAX_INPUT_BARS', 100):
            return json.loads(native.run(self.bridge,self.cutoff,"null"))

    def test_exact_cutoff_and_report(self):
        report = self.calculate()
        self.assertEqual(report['evidence']['bars'],100)
        self.assertEqual(report['operatingSample']['runtime'],'bob-handy')
        self.assertFalse(report['automaticOrder'])
        self.bridge.page.assert_called_once_with(self.before)

    def live_revision(self, raw):
        return dict(open_time=self.first, payload=raw,
                    d1_first_seen_ms=self.cutoff * 1000,
                    digest=hashlib.sha256(raw.encode()).hexdigest())

    def test_live_revision_identity_and_cutoff(self):
        revision = self.live_revision(json.dumps(self.rows[0]['payload']))
        self.page['d1Revisions'] = [revision]
        self.assertEqual(self.calculate()['evidence']['bars'], 100)
        for changes in [dict(digest='0' * 64), dict(d1_first_seen_ms=self.cutoff * 1000 + 1)]:
            with self.subTest(changes=changes):
                self.page['d1Revisions'] = [dict(revision, **changes)]
                with self.assertRaisesRegex(ValueError, 'invalid live revision'):
                    self.calculate()

    def test_live_revision_without_archived_original(self):
        self.page['d1Revisions']=[self.live_revision('{}')]
        with self.assertRaisesRegex(ValueError,'coverage incomplete'): self.calculate()

    def test_clipping_and_ambiguous_minutes(self):
        # Newest has two revisions. At the boundary a two-revision minute
        # straddles the row limit and must be entirely excluded, incl. count.
        rows = self.rows
        for i in (127, 124):
            self.page["archiveRevisions"].append(dict(rows[i], fingerprint="b"*64))
        self.bridge.page.return_value = json.dumps(self.page)
        with patch.object(native.core, "MAX_INPUT_BARS", 5):
            bars, ambiguous = native._window(self.bridge, self.cutoff, datetime.fromtimestamp(self.cutoff, timezone.utc))
        self.assertEqual([b["openTime"] for b in bars], [rows[125]["open_time"], rows[126]["open_time"]])
        self.assertEqual(ambiguous, 1)

    def test_cache_validates_each_input_and_expires_on_failure(self):
        a = [self.rows[0]["payload"]]
        lab = native.lab
        with self.assertRaisesRegex(RuntimeError, "stop"):
            with lab.share_handset_inputs(a):
                rows = lab.normalize(a)
                self.assertIs(lab.normalize(a), rows)
                self.assertIs(lab.features(rows), lab.features(rows))
                with self.assertRaises(ValueError):
                    lab.normalize([dict(a[0], isOpen=True)])
                other = list(rows)
                self.assertIsNot(lab.features(other), lab.features(rows))
                raise RuntimeError("stop")
        self.assertIsNot(lab.normalize(a), rows)

    def test_full_shared_and_independent_reports_match(self):
        bars = []
        for i in range(2400):
            b = dict(self.rows[0]["payload"])
            v = 3000 + i % 101 * .03
            b.update(openTime=self.before-(2400-i)*60000, open=v, high=v+1, low=v-1, close=v+.1)
            bars.append(b)
        now = datetime.fromtimestamp(self.cutoff, timezone.utc)
        expected = native.core.compute(bars, None, now=now)
        with patch.object(native.lab, "_features", wraps=native.lab._features) as features:
            with native.lab.share_handset_inputs(bars):
                actual = native.core.compute(bars, None, now=now)
            self.assertEqual(features.call_count, 1)
        self.assertEqual(native.center.canonical(expected), native.center.canonical(actual))
