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

    def test_fixed_endpoints_and_methods(self):
        with patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='test'), \
                patch.object(w, 'build_opener') as opener:
            opener.return_value.open.return_value.__enter__.return_value.status = 204
            operations = [(f'report/{name}', method) for name in w.REPORTS
                          for method in ('GET', 'PUT')]
            operations += [('journal', method) for method in ('GET', 'POST', 'DELETE')]
            for path, method in operations:
                with self.subTest(path=path, method=method):
                    w.request(path, method)
                    req = opener.return_value.open.call_args.args[0]
                    self.assertEqual(req.full_url, w.BASE + path)
                    self.assertEqual(req.get_method(), method)
                    self.assertEqual(req.get_header('Authorization'), 'Bearer test')
            opener.reset_mock()
            for path, method in [('report/unknown', 'GET'), ('../statistics', 'GET'),
                                 ('journal?extra=1', 'GET'), ('report/product-audit', 'DELETE'),
                                 ('journal', 'PUT'), ('report/product-audit/../journal', 'GET')]:
                with self.subTest(path=path, method=method):
                    with self.assertRaises(ValueError):
                        w.request(path, method)
            opener.assert_not_called()
