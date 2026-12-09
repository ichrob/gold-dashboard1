import copy
from email.message import Message
import gzip
import http.client
import io
import json
import subprocess
import sys
import textwrap
import threading
import unittest
from unittest.mock import MagicMock, patch

import json_response
import push_server
import server


class TransportCodecTests(unittest.TestCase):
    def test_negotiation_honors_refusal_and_wildcards(self):
        for value in ('gzip', 'br, GZIP;q=0.5', '*;q=1', 'gzip;q=1.000'):
            with self.subTest(value=value):
                self.assertTrue(json_response.accepts_gzip(value))
        for value in ('', 'identity', 'br', 'gzip;q=0', '*;q=0',
                      'gzip;q=0,*;q=1', 'gzip,gzip;q=0',
                      'gzip;q=invalid,*', 'gzip;q=1.1', 'gzip;q=-1',
                      'gzip;q=1;extra=yes', 'gzip;q=0.0000', None):
            with self.subTest(value=value):
                self.assertFalse(json_response.accepts_gzip(value))

    def test_exact_bytes_and_temporary_file_cleanup(self):
        payload = {'originalAt': 1796770000123, 'text': 'Gold € ä 😀' * 5000}
        expected = json.dumps(payload, separators=(',', ':')).encode()
        for accepted in (False, True):
            with json_response.http_response(payload, gzip_accepted=accepted) as (body, length, encoding):
                wire = body.read()
                self.assertEqual(length, len(wire))
                self.assertEqual(encoding, 'gzip' if accepted else None)
                self.assertEqual(gzip.decompress(wire) if encoding else wire, expected)
                if accepted:
                    self.assertLess(length, len(expected))
            self.assertTrue(body.closed)
        with json_response.http_response({'small': True}, gzip_accepted=True) as (body, length, encoding):
            self.assertIsNone(encoding)
            self.assertEqual(json.loads(body.read()), {'small': True})

    def test_large_response_compression_keeps_bounded_memory(self):
        result = subprocess.run([sys.executable, '-c', textwrap.dedent('''
            import json, tracemalloc
            from json_response import http_response, BUFFER_BYTES
            payload = {'rows': [{'id': n, 'source': 'x' * 200} for n in range(40000)]}
            tracemalloc.start()
            with http_response(payload, gzip_accepted=True) as (stream, length, encoding):
                peak = tracemalloc.get_traced_memory()[1]
                while stream.read(BUFFER_BYTES):
                    pass
            print(json.dumps({'length': length, 'peak': peak, 'encoding': encoding}))
        ''')], check=True, capture_output=True, text=True, timeout=60)
        measured = json.loads(result.stdout)
        self.assertEqual(measured['encoding'], 'gzip')
        self.assertLess(measured['length'], 500_000)
        self.assertLess(measured['peak'], 2_000_000)

    def test_compression_failure_precedes_headers(self):
        handler = MagicMock(command='GET', path='/simulation-status')
        handler.headers = Message()
        handler.headers['Accept-Encoding'] = 'gzip'
        with patch.object(json_response.gzip, 'GzipFile', side_effect=OSError('fixture')):
            with self.assertRaises(OSError):
                push_server.send_json(handler, 200, {'rows': ['abc' * 1000]})
        handler.send_response.assert_not_called()

    def test_other_routes_methods_and_errors_keep_original_wire_format(self):
        payload = {'rows': ['fixture' * 1000]}
        for method, path, status in (('GET', '/research-status', 200),
                                     ('POST', '/simulation-status', 200),
                                     ('GET', '/simulation-status', 503)):
            handler = MagicMock(command=method, path=path)
            handler.headers = Message()
            handler.headers['Accept-Encoding'] = 'gzip'
            handler.wfile = io.BytesIO()
            with patch.object(push_server, 'cors'):
                push_server.send_json(handler, status, payload)
            self.assertEqual(json.loads(handler.wfile.getvalue()), payload)
            self.assertNotIn('Content-Encoding', [call.args[0] for call in handler.send_header.call_args_list])

    def test_bounded_decoder_rejects_bad_gzip_and_oversize_bodies(self):
        def read(raw, encoding, limit=1024):
            response = io.BytesIO(raw)
            response.headers = {'Content-Encoding': encoding}
            return json_response.read_http_body(response, limit)
        raw = b'{"status":"observed"}'
        self.assertEqual(read(raw, 'identity'), raw)
        self.assertEqual(read(gzip.compress(raw), 'gzip'), raw)
        for body, encoding in ((b'x' * 1025, 'identity'),
                               (b'x' * (1024 + 4096 + 1), 'gzip'),
                               (gzip.compress(b'x' * 1025), 'gzip'),
                               (gzip.compress(raw)[:-1], 'gzip'),
                               (b'not-gzip', 'gzip'),
                               (raw, 'br'), (raw, 'gzip, br')):
            with self.subTest(encoding=encoding, size=len(body)):
                with self.assertRaises((ValueError, OSError, EOFError)):
                    read(body, encoding)


class SimulationHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = push_server.ThreadingHTTPServer(('127.0.0.1', 0), push_server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()

    def setUp(self):
        self.enterContext(patch.dict('os.environ', BOB_SOURCE_D1_TOKEN=''))
        self.enterContext(patch.object(push_server, 'PUSH_SERVICE_TOKEN', 'fixture-token'))
        self.enterContext(patch('runtime_watchdog.snapshot', return_value={'state': 'observed'}))
        self.payload = {'status': 'observed', 'observedAt': 1796770000123,
                        'statusSource': {'stale': True, 'ageSeconds': 70},
                        'rows': [{'originalAt': 1796770000000, 'value': 'fixture'}] * 500}

    def request(self, *, encoding=None, token='fixture-token', duplicate=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        connection.putrequest('GET', '/simulation-status', skip_accept_encoding=True)
        connection.putheader('X-Bob-Push-Token', token)
        if encoding is not None:
            connection.putheader('Accept-Encoding', encoding)
        if duplicate is not None:
            connection.putheader('Accept-Encoding', duplicate)
        connection.endheaders()
        response = connection.getresponse()
        status, headers, body = response.status, response.headers, response.read()
        connection.close()
        return status, headers, body

    def test_http_parity_no_store_and_fresh_read_on_every_request(self):
        with patch.object(push_server, 'load_simulation_view',
                          side_effect=lambda: copy.deepcopy(self.payload)) as load:
            plain_status, plain_headers, plain = self.request()
            status, headers, wire = self.request(encoding='gzip')
            self.assertEqual(load.call_count, 2)
            self.payload['observedAt'] += 1
            _, _, changed = self.request(encoding='gzip')
            self.assertEqual(load.call_count, 3)
        self.assertEqual((plain_status, status), (200, 200))
        self.assertEqual(gzip.decompress(wire), plain)
        self.assertEqual(json.loads(gzip.decompress(changed))['observedAt'], self.payload['observedAt'])
        self.assertTrue(json.loads(plain)['statusSource']['stale'])
        self.assertEqual(headers['Content-Encoding'], 'gzip')
        self.assertEqual(headers['Content-Length'], str(len(wire)))
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['Vary'], 'Accept-Encoding')
        self.assertIsNone(plain_headers['Content-Encoding'])
        self.assertLess(len(wire), len(plain))

    def test_explicit_refusal_in_repeated_header_keeps_identity(self):
        with patch.object(push_server, 'load_simulation_view', return_value=self.payload):
            status, headers, body = self.request(encoding='gzip', duplicate='gzip;q=0,*;q=1')
        self.assertEqual(status, 200)
        self.assertIsNone(headers['Content-Encoding'])
        self.assertEqual(json.loads(body)['observedAt'], self.payload['observedAt'])

    def test_unauthorized_and_source_failure_do_not_gain_data_or_success(self):
        with patch.object(push_server, 'load_simulation_view') as load:
            status, headers, body = self.request(encoding='gzip', token='wrong')
            load.assert_not_called()
        self.assertEqual(status, 401)
        self.assertIsNone(headers['Content-Encoding'])
        self.assertEqual(json.loads(body), {'error': 'Unauthorized'})
        with patch.object(push_server, 'load_simulation_view', side_effect=TimeoutError()):
            status, headers, body = self.request(encoding='gzip')
        self.assertEqual(status, 503)
        self.assertIsNone(headers['Content-Encoding'])
        self.assertTrue(json.loads(body)['retryable'])

    def test_existing_d1_status_and_freshness_remain_unmodified(self):
        with patch.dict('os.environ', BOB_SOURCE_D1_TOKEN='fixture-d1'), \
                patch('simulation_status_window.window_start', return_value=None), \
                patch.object(push_server.status_views, 'single', return_value=self.payload) as single, \
                patch.object(push_server, 'load_simulation_view') as load:
            status, headers, wire = self.request(encoding='gzip')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(gzip.decompress(wire)), self.payload)
        single.assert_called_once()
        load.assert_not_called()

    def test_external_reader_uses_real_gzip_http_without_additional_source_read(self):
        with patch.object(server, 'PUSH_SERVICE_URL', f'http://127.0.0.1:{self.port}'), \
                patch.object(server, 'PUSH_SERVICE_TOKEN', 'fixture-token'), \
                patch.object(push_server, 'load_simulation_view', return_value=self.payload) as load, \
                patch.object(json_response, 'read_http_body', wraps=json_response.read_http_body) as read:
            result = server.read_private_report_for_mcp('/simulation-status')
        self.assertEqual(result, self.payload)
        self.assertEqual(read.call_args.args[0].headers['Content-Encoding'], 'gzip')
        load.assert_called_once_with()


class PrivateReportConsumerTests(unittest.TestCase):
    def test_known_external_reader_negotiates_and_accepts_older_identity_server(self):
        original = {'status': 'observed', 'observedAt': 1796770000123,
                    'statusSource': {'stale': True, 'ageSeconds': 70}}
        raw = json.dumps(original).encode()
        for encoding in ('identity', 'gzip'):
            response = io.BytesIO(gzip.compress(raw) if encoding == 'gzip' else raw)
            response.headers = {} if encoding == 'identity' else {'Content-Encoding': encoding}
            with patch.object(server, 'PUSH_SERVICE_URL', 'https://fixture.invalid'), \
                    patch.object(server, 'PUSH_SERVICE_TOKEN', 'fixture-token'), \
                    patch.object(server, 'urlopen', return_value=response) as open_request:
                self.assertEqual(server.read_private_report_for_mcp('/simulation-status'), original)
            request = open_request.call_args.args[0]
            self.assertEqual(request.get_header('Accept-encoding'), 'gzip')
            self.assertEqual(request.get_header('X-bob-push-token'), 'fixture-token')
            self.assertEqual(open_request.call_args.kwargs['timeout'], 8)
            open_request.assert_called_once()

    def test_other_report_readers_keep_identity_behavior(self):
        response = io.BytesIO(b'{"status":"observed"}')
        with patch.object(server, 'PUSH_SERVICE_URL', 'https://fixture.invalid'), \
                patch.object(server, 'PUSH_SERVICE_TOKEN', 'fixture-token'), \
                patch.object(server, 'urlopen', return_value=response) as open_request:
            self.assertEqual(server.read_private_report_for_mcp('/product-audit'), {'status': 'observed'})
        self.assertIsNone(open_request.call_args.args[0].get_header('Accept-encoding'))


if __name__ == '__main__':
    unittest.main()
