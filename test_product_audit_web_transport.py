import gzip
import io
import json
import pathlib
import textwrap
from urllib.error import HTTPError, URLError
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import product_audit_web_transport as transport


class ProductAuditWebTransportTests(unittest.TestCase):
    def test_overlaps_share_one_original_read_and_no_finished_cache(self):
        entered, release = threading.Event(), threading.Event()
        calls = []
        report = {'status': 'ok', 'lastCheckedAt': '2026-12-14T18:00:00Z',
                  'items': [{'research': 'synthetic ' * 12000, 'tradeApproved': False}]}

        def load():
            calls.append(1)
            entered.set()
            if not release.wait(3):
                raise TimeoutError('test release')
            return report

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(transport.read, load)
            self.assertTrue(entered.wait(2))
            second = executor.submit(transport.read, load)
            try:
                until = time.monotonic() + 2
                while time.monotonic() < until:
                    with transport._lock:
                        if transport._followers == 1:
                            break
                    time.sleep(.005)
                else:
                    self.fail('second request never joined')
                self.assertEqual(len(calls), 1)
            finally:
                release.set()
            a, b = first.result(3), second.result(3)
        self.assertEqual(a, b)
        self.assertEqual(json.loads(a[0]), report)
        self.assertLess(len(a[1]), len(a[0]))
        self.assertEqual(gzip.decompress(a[1]), a[0])
        self.assertEqual(len(calls), 1)
        self.assertEqual(transport.read(load), a)
        self.assertEqual(len(calls), 2, 'no stale completed-result cache')

    def test_invalid_report_fails_before_http_success(self):
        with self.assertRaises(ValueError):
            transport.read(lambda: {'bad': float('nan')})
        with self.assertRaises(ValueError):
            transport.read(lambda: {'oversize': 'x' * transport.MAX_BYTES})
        with self.assertRaises(TimeoutError):
            transport.read(lambda: (_ for _ in ()).throw(TimeoutError('test')))
        plain, packed = transport.read(lambda: {'status': 'ok'})
        self.assertEqual(json.loads(plain), {'status': 'ok'})
        self.assertIsNone(packed)

    def test_actual_http_route_framing_and_failure(self):
        source = pathlib.Path('server.py').read_text()
        route = source.split('if path == "/api/degiro/audit":', 1)[1].split(
            'if path == "/api/degiro/candidates":', 1)[0]
        code = 'def serve(self):\n' + textwrap.indent(textwrap.dedent(route).strip(), '    ') + '\n'
        report = {'status': 'ok', 'lastCheckedAt': '2026-12-14T18:00:00Z',
                  'items': [{'privateResearch': 'fixture ' * 30000, 'tradeApproved': False}]}
        calls = []
        def load(*, timeout):
            calls.append(timeout)
            return report
        scope = dict(product_audit_web_transport=transport,
                     read_private_product_audit_for_mcp=load, time=time, json=json,
                     HTTPError=HTTPError, URLError=URLError)
        exec(code, scope)

        class Handler:
            def __init__(self, encoding):
                self.headers = {'Accept-Encoding': encoding}
                self.response_headers = {}
                self.wfile = io.BytesIO()
            def send_response(self, status):
                self.status = status
            def send_header(self, key, value):
                self.response_headers[key] = value
            def end_headers(self):
                pass

        for accept in ('gzip', 'gzip;q=0'):
            handler = Handler(accept)
            scope['serve'](handler)
            self.assertEqual(handler.status, 200)
            raw = handler.wfile.getvalue()
            self.assertEqual(int(handler.response_headers['Content-Length']), len(raw))
            self.assertEqual(handler.response_headers['Cache-Control'], 'no-store')
            if accept == 'gzip':
                self.assertEqual(handler.response_headers.get('Content-Encoding'), 'gzip')
                raw = gzip.decompress(raw)
            else:
                self.assertNotIn('Content-Encoding', handler.response_headers)
            self.assertEqual(json.loads(raw), report)
        self.assertEqual(calls, [26, 26])
        self.assertGreater(transport.WAIT_SECONDS, transport.UPSTREAM_SECONDS)
        # A measured slow, successful upstream response outlasted the former
        # 18-second browser relay budget. Emulate its latency without sleeping.
        def slow_success(*, timeout):
            if timeout < 21:
                raise TimeoutError('synthetic late response')
            return report
        scope['read_private_product_audit_for_mcp'] = slow_success
        handler = Handler('gzip')
        scope['serve'](handler)
        self.assertEqual(handler.status, 200)
        self.assertEqual(json.loads(gzip.decompress(handler.wfile.getvalue())), report)
        def failed(**_):
            raise TimeoutError('fixture private message')
        scope['read_private_product_audit_for_mcp'] = failed
        handler = Handler('gzip')
        scope['serve'](handler)
        self.assertEqual(handler.status, 503)
        self.assertEqual(handler.response_headers['Retry-After'], '15')
        self.assertEqual(int(handler.response_headers['Content-Length']), len(handler.wfile.getvalue()))
        self.assertNotIn(b'fixture private message', handler.wfile.getvalue())
        self.assertEqual(json.loads(handler.wfile.getvalue())['items'], [])


if __name__ == '__main__':
    unittest.main()
