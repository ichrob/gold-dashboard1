import unittest
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch
import report_window as w


class WindowTests(unittest.TestCase):
    def test_daily_boundaries_and_previous_day_rejected(self):
        start = datetime(2026,11,29,16,8,tzinfo=w.ZONE).timestamp()
        with patch.dict('os.environ',BOB_SOURCE_D1_TOKEN='test'):
            self.assertFalse(w.active(start-1))
            self.assertTrue(w.active(start))
            self.assertTrue(w.active(start+359))
            self.assertFalse(w.active(start+360))
        with patch.object(w,'request',return_value={'at':start-86400,'report':{}}):
            with self.assertRaises(ValueError):
                w.read_report('comparison-status', start)
        with patch.object(w,'request',return_value={'at':start-299,'report':{'test':42}}):
            self.assertEqual(w.read_report('comparison-status',start)['test'],42)

    def test_journal_acknowledgement_only_after_commit(self):
        events = []
        @contextmanager
        def database():
            yield object()
            events.append('committed')
        rows=[{'event':{'id':'a'*32},'received':1}]
        def transport(path,method='GET',value=None):
            if method=='GET':
                return rows
            self.assertEqual(events,['committed'])
            self.assertEqual(value, {'ids':['a'*32]})
        with patch.object(w,'request',side_effect=transport), patch.object(w,'active',return_value=False), \
                patch('diagnostic_history.write') as write:
            self.assertTrue(w.flush(database))
            self.assertEqual(write.call_args.kwargs,{'received_at':1})
        with patch.object(w,'request',return_value=rows) as api, patch.object(w,'active',return_value=False), \
                patch('diagnostic_history.write',side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                w.flush(database)
            self.assertEqual(api.call_count,1)
