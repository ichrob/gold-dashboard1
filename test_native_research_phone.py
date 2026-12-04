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
