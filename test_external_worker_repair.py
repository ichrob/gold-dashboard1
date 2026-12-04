import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server


class ExternalRepairTest(unittest.TestCase):
    def test_only_external_authorized_stopped_worker_is_dispatched(self):
        import spot_daily_change
        secret = 'test-only-' * 5
        with (ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http,
              patch.dict(os.environ, BOB_WORKER_REPAIR_TOKEN=secret,
                         BOB_REPAIR_SUPERVISION_EXECUTOR='external', BOB_AUTO_COLLECTION='1'),
              patch.object(spot_daily_change, 'health', return_value={'running': True}) as health,
              patch.object(spot_daily_change, 'start') as start,
              patch.object(server.bob_self_healing, '_LAST_ATTEMPTS', {}),
              patch.object(server.bob_self_healing, '_RESTART_HISTORY', {})):
            threading.Thread(target=http.serve_forever, daemon=True).start()
            def request(token, code='spot-change-worker-stopped'):
                req = Request(f'http://127.0.0.1:{http.server_port}/internal/repair-worker',
                              data=b'', headers={'Authorization':'Bearer ' + token, 'X-Bob-Worker':code})
                with urlopen(req, timeout=2) as reply:
                    return json.load(reply)['attempted']
            try:
                for token, code, status in [('bad', 'spot-change-worker-stopped', 403),
                                            (secret, 'unknown', 400)]:
                    with self.assertRaises(HTTPError) as failure:
                        request(token, code)
                    self.assertEqual(failure.exception.code, status)
                with patch.dict(os.environ, BOB_REPAIR_SUPERVISION_EXECUTOR='local'):
                    with self.assertRaises(HTTPError) as failure:
                        request(secret)
                    self.assertEqual(failure.exception.code, 409)
                self.assertFalse(request(secret))
                health.return_value = {'running':False}
                self.assertTrue(request(secret))
                self.assertFalse(request(secret))
                start.assert_called_once_with()
            finally:
                http.shutdown()
