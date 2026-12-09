import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import paper_classic_handset as handset


class ClassicCandleHistory(unittest.TestCase):
    step = 3600000
    base = 400000

    def row(self, hour):
        return dict(openTime=(self.base + hour) * self.step, open=10, high=12,
                    low=9, close=11, source='biquote · XAU/USD Broker/MT5',
                    instrument='XAU/USD', isOpen=False, providerIsOpen=False)

    def provider(self, hours):
        bars = []
        for hour in hours:
            row = self.row(hour)
            at = datetime.fromtimestamp(row['openTime']/1000, timezone.utc).isoformat()
            bars.append({**row, 'openTime': at})
        return dict(symbol='XAUUSD', interval='1h', bars=bars)

    def test_short_provider_window_keeps_original_history_and_reuses_current_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / 'history-1h.json'
            seed.write_text(json.dumps(dict(sourceKey='biquote/1h', rows=[self.row(i) for i in range(230)])))
            with patch.object(handset.writer, 'ROOT', root), patch.object(handset.time, 'time',
                    return_value=(self.base + 250)*3600), patch.object(handset, 'get',
                    return_value=self.provider(range(82, 250))) as get:
                rows = handset.bars('1h')
                self.assertEqual(rows, [self.row(i) for i in range(10, 250)])
                self.assertEqual(handset.bars('1h'), rows)
                get.assert_called_once()
            seed.unlink()
            with patch.object(handset.writer, 'ROOT', root), patch.object(handset.time, 'time',
                    return_value=(self.base + 251)*3600), patch.object(handset, 'get',
                    return_value=self.provider(range(83, 251))):
                self.assertEqual(handset.bars('1h'), [self.row(i) for i in range(11, 251)])

    def test_current_provider_gaps_and_corrections_win(self):
        previous = [self.row(i) for i in range(25)]
        current = [self.row(i) for i in range(15, 35) if i != 18]
        current[1]['close'] = 12
        self.assertEqual(handset.extend_history(current, previous), previous[:15] + current)
        self.assertEqual(handset.extend_history(current, previous[:15]), current)
        self.assertEqual(handset.extend_history(current, previous[:16]), current)

    def test_missing_seed_stale_last_bar_and_wrong_series_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(handset.writer, 'ROOT', Path(tmp)), patch.object(
                handset.time, 'time', return_value=(self.base+250)*3600):
            for span in [range(82, 250), range(80, 249)]:
                with patch.object(handset, 'get', return_value=self.provider(span)), self.assertRaises(ValueError):
                    handset.bars('1h')
            wrong = [self.row(i) for i in range(230)]
            wrong[0]['source'] = 'other'
            (Path(tmp)/'history-1h.json').write_text(json.dumps(dict(sourceKey='biquote/1h', rows=wrong)))
            with patch.object(handset,'get',return_value=self.provider(range(82,250))), self.assertRaises(ValueError):
                handset.bars('1h')
            self.assertFalse((Path(tmp)/'closed-1h.json').exists())
