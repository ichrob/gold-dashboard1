import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

import gold_research_center as center
import gold_research_forward as forward
import gold_research_offline_bundle as bundle
import gold_research_offline_core as core
from test_gold_intraday_research import bars

NOW = datetime(2026, 12, 2, 19, 15, tzinfo=timezone.utc)

ISOLATED = """
import json, sys
from datetime import datetime
sys.path.insert(0, sys.argv[1])
def audit(event, args):
    if event.startswith(('socket.', 'subprocess.')) or event == 'os.system':
        raise RuntimeError('offline computation attempted external access')
sys.addaudithook(audit)
import gold_research_offline_core as core
assert core.__file__.startswith(sys.argv[1])
payload = json.load(sys.stdin)
report = core.compute(payload['raw'], payload['previous'],
                      now=datetime.fromisoformat(payload['now']))
assert 'psycopg' not in sys.modules
assert 'gold_research_daily' not in sys.modules
assert 'gold_research_handset_data' not in sys.modules
assert 'candle_reliability' not in sys.modules
print(json.dumps(report, sort_keys=True, separators=(',', ':'), allow_nan=False))
"""


class OfflineResearchBundleTest(unittest.TestCase):
    def test_deterministic_bundle_exact_allowlist_and_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            first, second = Path(d)/'a.zip', Path(d)/'b.zip'
            manifest = bundle.build(first)
            self.assertEqual(manifest, bundle.build(second))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as archive:
                self.assertEqual(set(archive.namelist()), set(bundle.MODULES)|{'manifest.json'})
                self.assertEqual(json.loads(archive.read('manifest.json')), manifest)
                for name in bundle.MODULES:
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(),
                                     manifest['modules'][name])

    def test_isolated_calculation_matches_current_research_algorithm(self):
        raw = bars(2400)
        expected = center.run(raw)
        expected['forwardReview'] = forward.advance(raw, expected, None, now=NOW)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'research.zip'
            bundle.build(path)
            result = subprocess.run(
                [sys.executable, '-I', '-S', '-c', ISOLATED, str(path)],
                input=json.dumps(dict(raw=raw, previous=None, now=NOW.isoformat())),
                capture_output=True, text=True, check=True, timeout=120)
        actual = json.loads(result.stdout)
        self.assertEqual(center.canonical(expected), center.canonical(actual))
        self.assertEqual(actual['status'], 'descriptive_only')
        self.assertFalse(actual['automaticOrder'])
        self.assertFalse(actual['storageWritten'])
        self.assertFalse(actual['liveRuleChanged'])
        self.assertNotIn('archiveEvidence', actual)
        self.assertNotIn('operatingSample', actual)

    def test_bounds_and_existing_validation(self):
        with self.assertRaises(ValueError):
            core.compute([None]*(core.MAX_INPUT_BARS+1), None, now=NOW)
        with self.assertRaises(ValueError):
            core.compute([], None, now=NOW.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            core.compute([], {'oversize': 'x'*65537}, now=NOW)
        invalid = bars(3)
        invalid[1]['isOpen'] = True
        with self.assertRaises(ValueError):
            core.compute(invalid, None, now=NOW)
        self.assertEqual(core.compute(bars(10), None, now=NOW)['status'],
                         'insufficient_data')
