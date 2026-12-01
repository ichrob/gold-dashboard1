from datetime import datetime
import unittest
from unittest.mock import patch
import simulation_status_window as view


class WindowTests(unittest.TestCase):
    def test_clock_boundaries_in_both_seasons(self):
        for date in ('2026-06-01', '2026-11-29'):
            for clock, active in [('16:07:59',False),('16:08:00',True),('16:09:59',True),('16:10:00',True),('16:11:59',True),
                                  ('16:13:59',True),('16:14:00',False),('03:20:59',True),('03:21:00',False)]:
                stamp = datetime.fromisoformat(date+'T'+clock).replace(tzinfo=view.ZONE).timestamp()
                self.assertEqual(view.window_start(stamp) is not None, active)

    def test_read_preserves_timestamp_and_rejects_previous_window(self):
        start = 1700000000
        observed = datetime.fromtimestamp(start-50, view.timezone.utc).isoformat()
        with patch.object(view,'exchange',return_value={'observedAt':observed}), patch.object(view.time,'time',return_value=start+100):
            self.assertEqual(view.read(start)['statusSource']['ageSeconds'],150)
            with self.assertRaises(ValueError):
                view.read(start+3600)

    def test_authenticated_window_route_uses_external_reader_only(self):
        import push_server as push
        handler = object.__new__(push.Handler)
        handler.path = '/simulation-status'
        handler.headers = {'X-Bob-Push-Token':'test'}
        for external, status in [({'observedAt':'original'},200), (OSError(),503)]:
            with patch.dict('os.environ',BOB_SOURCE_D1_TOKEN='test'), patch.object(push,'PUSH_SERVICE_TOKEN','test'), \
                    patch.object(view,'window_start',return_value=50), patch.object(push,'db') as db, \
                    patch.object(view,'read',side_effect=[external]), patch.object(push,'send_json') as send:
                handler.do_GET()
                db.assert_not_called()
                self.assertEqual(send.call_args.args[1],status)
