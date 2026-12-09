"""Offline request/redirect/socket checks for the four reviewed URL sinks."""
import hashlib
import io
import json
import socket
import ssl
import threading
import unittest
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import bob_auth
import bob_oauth
import cloudflare_candle_publish as candles
import offline_bob_hour_archive as hours
import trade_attachment_import as attachments
from candle_reliability import KEYS


class FixedEndpointTests(unittest.TestCase):
    def test_all_existing_candle_series_and_methods_preserve_wire_contract(self):
        self.assertEqual(set(candles._CANDLE_PATHS), KEYS)
        for key in KEYS:
            for method in ('GET', 'HEAD', 'PUT', 'POST'):
                response = io.BytesIO(b'{"ok":true}')
                response.headers = {'ETag': '"abc"', 'X-Bob-Revision': '4'}
                opener = Mock()
                opener.open.return_value = response
                packet = {'rows': ['original'], 'revision': 3} if method in ('PUT', 'POST') else None
                with patch.object(candles, 'build_opener', return_value=opener) as factory:
                    result = candles.exchange(key, 'test-token', method, packet)
                request = opener.open.call_args.args[0]
                self.assertEqual(request.full_url,
                    'https://bob-source-state.robsimon.workers.dev/v1/candles/' + key)
                self.assertEqual(request.get_method(), method)
                self.assertEqual(request.get_header('Authorization'), 'Bearer test-token')
                self.assertEqual(request.data, None if packet is None else candles.canonical(packet).encode('ascii'))
                self.assertIsInstance(factory.call_args.args[0], bob_auth.NoRedirect)
                self.assertEqual(result, {'digest': 'abc', 'revision': 4} if method == 'HEAD' else {'ok': True})

    def test_unknown_candle_paths_and_methods_never_construct_an_opener(self):
        with patch.object(candles, 'build_opener') as factory:
            for key in ('', '../other', 'biquote/1h/../other', 'biquote/1h?write=1',
                        'biquote/1h#other', 'biquote%2f1h', '//127.0.0.1', None, []):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    candles.exchange(key, 'test-token', 'GET')
            with self.assertRaises(ValueError):
                candles.exchange('biquote/1h', 'test-token', 'DELETE')
            factory.assert_not_called()

    def test_hour_page_fixed_series_keep_exact_clock_and_query_boundaries(self):
        clock = 500000 * hours.HOUR
        at = clock + 2 * hours.HOUR
        stamp = datetime.fromtimestamp(at/1000, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        for key in ('biquote/1h', 'xaus/1h'):
            page = dict(key=key, manifest='a'*64, asOf=stamp, firstOpenTime=clock,
                        lastOpenTime=clock, nextBeforeOpenTime=clock)
            opener = Mock()
            opener.open.return_value = io.BytesIO(json.dumps(page).encode())
            result = hours._hour_page(opener, 'test-token', key, [clock], 'a'*64, at, ['b'*64])
            self.assertEqual(result[0], page)
            request = opener.open.call_args.args[0]
            url = urlsplit(request.full_url)
            self.assertEqual(url.netloc, 'bob-source-state.robsimon.workers.dev')
            self.assertEqual(url.path, '/v1/candle-history/' + key + '/page')
            self.assertEqual(parse_qs(url.query), dict(manifest=['a'*64], asOf=[stamp],
                firstOpenTime=[str(clock)], beforeOpenTime=[str(clock+hours.HOUR)], delta=['b'*64]))
            self.assertEqual(opener.open.call_args.kwargs, {'timeout': 3})
        opener = Mock()
        for key in ('biquote/5m', '../other', 'biquote/1h?x=1', 'xaus/1h#x', None, []):
            with self.assertRaises(ValueError):
                hours._hour_page(opener, 'test-token', key, [clock], 'a'*64, at, [])
        opener.open.assert_not_called()

    def test_oauth_all_fixed_actions_preserve_internal_origin_body_and_authority(self):
        expected = {'register', 'begin', 'pending', 'approve', 'deny', 'token',
                    'check', 'list', 'revoke', 'revoke-all', 'revoke-gemini', 'revoke-antigravity'}
        self.assertEqual(set(bob_oauth._RPC_PATHS), expected)
        for base in ('bob-private-push:10000', 'http://10.0.0.8:10000/', 'https://push.example.test/'):
            for action in expected:
                opener = Mock()
                opener.open.return_value = io.BytesIO(b'{"ok":true}')
                with patch.object(bob_auth, 'STORE_URL', base), patch.object(bob_auth, 'STORE_TOKEN', 'test-secret'), \
                     patch.object(bob_oauth, 'build_opener', return_value=opener) as factory:
                    self.assertEqual(bob_oauth.rpc(action, 'owner', token='opaque'), {'ok': True})
                request = opener.open.call_args.args[0]
                origin = base.rstrip('/') if '://' in base else 'http://' + base
                self.assertEqual(request.full_url, origin + '/auth-oauth/' + action)
                self.assertEqual(request.get_header('X-bob-push-token'), 'test-secret')
                self.assertEqual(json.loads(request.data),
                    dict(account=hashlib.sha256(b'owner').hexdigest(), token='opaque'))
                self.assertIsInstance(factory.call_args.args[0], bob_auth.NoRedirect)
        with patch.object(bob_oauth, 'build_opener') as factory:
            for action in ('../auth-session/create', 'check?x=1', 'check#x', '//elsewhere', '', None, []):
                with self.assertRaises(ValueError):
                    bob_oauth.rpc(action, 'owner')
            factory.assert_not_called()


class AttachmentTransportTests(unittest.TestCase):
    signed = 'https://d111111abcdef8.cloudfront.net/path%2Fobject?Signature=a%2Bb&x=1'

    def setUp(self):
        # Patch the module's dependency, never shared stdlib attributes. Other
        # collector/HTTP threads must not consume this test's finite sockets.
        network = SimpleNamespace(AF_INET=socket.AF_INET, AF_INET6=socket.AF_INET6,
            SOCK_STREAM=socket.SOCK_STREAM, IPPROTO_TCP=socket.IPPROTO_TCP,
            getaddrinfo=Mock(side_effect=AssertionError('Unexpected attachment DNS')),
            socket=Mock(side_effect=AssertionError('Unexpected attachment socket')))
        self.enterContext(patch.object(attachments, 'socket', network))

    class WireSocket:
        """Socket/TLS boundary only; HTTP serialization/parsing stays real."""
        def __init__(self, reply):
            self.reply = io.BytesIO(reply)
            self.sent = []
            self.closed = False
            self.send_error = None
        def settimeout(self, value):
            self.timeout = value
        def connect(self, target):
            self.target = target
        def setsockopt(self, *_args):
            pass
        def sendall(self, data):
            if self.send_error:
                raise self.send_error
            self.sent.append(data)
        def makefile(self, mode):
            if mode != 'rb':
                raise AssertionError('Unexpected socket mode')
            return self.reply
        def close(self):
            self.closed = True
        @property
        def request(self):
            return b''.join(self.sent).decode('ascii')

    @staticmethod
    def response(body=b'1234', status=200, extra=''):
        return (f'HTTP/1.1 {status} Synthetic\r\nContent-Length: {len(body)}\r\n'
                f'Connection: close\r\n{extra}\r\n').encode('ascii') + body

    @contextmanager
    def wire(self, *responses):
        sockets = [self.WireSocket(reply) for reply in responses]
        real_connection = attachments._PublicHTTPSConnection
        with ExitStack() as stack:
            dns = stack.enter_context(patch.object(attachments.socket, 'getaddrinfo',
                return_value=[self.answer('8.8.8.8')]))
            stack.enter_context(patch.object(attachments.socket, 'socket', side_effect=sockets))
            tls = Mock(side_effect=lambda sock, **_kwargs: sock)
            def connection(*args, **kwargs):
                # Keep the real connection, default TLS settings and HTTP
                # serializer/parser. Only this instance's TLS socket is local.
                client = real_connection(*args, **kwargs)
                self.assertTrue(client._context.check_hostname)
                self.assertEqual(client._context.verify_mode, ssl.CERT_REQUIRED)
                stack.enter_context(patch.object(client._context, 'wrap_socket', tls))
                return client
            stack.enter_context(patch.object(attachments, '_PublicHTTPSConnection', side_effect=connection))
            yield sockets, dns, tls

    def test_wire_fixture_does_not_replace_concurrent_stdlib_socket_or_tls(self):
        original_socket, original_dns = socket.socket, socket.getaddrinfo
        original_tls = ssl.SSLContext.wrap_socket
        ready, release = threading.Event(), threading.Event()
        observed, failures = [], []
        def unrelated_socket_owner():
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
                    observed.append((type(connection), connection.getsockname()))
                    ready.set()
                    if not release.wait(2):
                        raise AssertionError('Unrelated socket owner not released')
            except BaseException as exc:
                failures.append(exc)
                ready.set()
        with self.wire(self.response()) as (sockets, dns, tls):
            self.assertIs(socket.socket, original_socket)
            self.assertIs(socket.getaddrinfo, original_dns)
            self.assertIs(ssl.SSLContext.wrap_socket, original_tls)
            thread = threading.Thread(target=unrelated_socket_owner)
            thread.start()
            try:
                self.assertTrue(ready.wait(2))
                self.assertEqual(attachments.http_get(self.signed), b'1234')
            finally:
                release.set()
                thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertFalse(failures)
            self.assertEqual(observed, [(original_socket, ('0.0.0.0', 0))])
            self.assertEqual(len(sockets), 1)
            dns.assert_called_once()
            tls.assert_called_once()

    def test_sink_rejects_untrusted_urls_and_credentials_before_any_network(self):
        invalid = ('http://169.254.169.254/latest', 'https://127.0.0.1/a',
                   'https://evil.test/a', 'https://evil.test@x.cloudfront.net/a',
                   'https://@x.cloudfront.net/a', 'https://x.cloudfront.net:8443/a',
                   'https://x.cloudfront.net.evil.test/a', 'https://x.cloudfront.net/a#x',
                   ' https://x.cloudfront.net/a', 'https://x.cloudfront.net/\nfile',
                   'https://x.cloudfront.net\\@127.0.0.1/a')
        with patch.object(attachments, '_PublicHTTPSConnection') as factory:
            for url in invalid:
                with self.subTest(url=url), self.assertRaises(attachments.FetchError):
                    attachments.http_get(url)
            for url in (self.signed, 'https://api.agentmail.to/v0/inboxes/other/messages/m/attachments/a',
                        'https://api.agentmail.to/v0/inboxes/bob-degiro%40agentmail.to/messages/../attachments/a'):
                with self.assertRaises(attachments.FetchError):
                    attachments.http_get(url, {'aUtHoRiZaTiOn': 'Bearer test-secret'})
            for headers in ({'Host': '127.0.0.1'}, {'Cookie': 'private'},
                            {'Accept': 'application/pdf\r\nAuthorization: private'},
                            {'Accept': 'text/plain', 'accept': 'application/pdf'}):
                with self.assertRaises(attachments.FetchError):
                    attachments.http_get(self.signed, headers)
            factory.assert_not_called()

    def test_api_identity_and_signed_bytes_remain_exact_and_size_is_bounded(self):
        endpoint = attachments._metadata_url('<message+tag@sender.test>', 'att-123')
        urls = (endpoint, self.signed, 'https://d111111abcdef8.cloudfront.net/path?',
                'https://D111111ABCDEF8.cloudfront.net:443/?x=%2f&x=%2F')
        for url in urls:
            headers = {'Authorization': 'Bearer test-secret'} if url == endpoint else {'Accept': 'application/pdf'}
            with self.wire(self.response()) as (sockets, dns, tls):
                self.assertEqual(attachments.http_get(url, headers, limit=4), b'1234')
            destination = urlsplit(url)
            target = (destination.path or '/') + ('?' + destination.query if '?' in url else '')
            self.assertTrue(sockets[0].request.startswith('GET ' + target + ' HTTP/1.1\r\n'))
            self.assertIn('Host: ' + destination.netloc + '\r\n', sockets[0].request)
            self.assertEqual('Authorization: Bearer test-secret\r\n' in sockets[0].request, url == endpoint)
            self.assertTrue(sockets[0].closed)
            self.assertTrue(sockets[0].reply.closed)
            dns.assert_called_once_with(destination.hostname, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
            self.assertEqual(tls.call_args.kwargs['server_hostname'], destination.hostname)
        with self.wire(self.response(b'12345')) as (sockets, _dns, _tls):
            with self.assertRaisesRegex(attachments.FetchError, 'size limit'):
                attachments.http_get(self.signed, limit=4)
        self.assertTrue(sockets[0].closed)
        self.assertTrue(sockets[0].reply.closed)
        for mid in ('.', '..', '../other', 'part/other', 'part\\other', 'bad\nidentity'):
            with self.assertRaises(attachments.FetchError):
                attachments._metadata_url(mid, 'att-123')

    def test_real_http_client_rejects_redirects_and_errors_without_another_request(self):
        endpoint = attachments._metadata_url('<message@sender.test>', 'att-123')
        for code in (301, 302, 303, 307, 308, 400, 401, 404, 429, 500, 503):
            response = self.response(b'not a successful receipt', code,
                'Location: http://169.254.169.254/latest/meta-data\r\n')
            with self.wire(response) as (sockets, dns, _tls):
                with self.assertRaisesRegex(attachments.FetchError, 'HTTP status rejected'):
                    attachments.http_get(endpoint, {'Authorization': 'Bearer test-secret'})
            dns.assert_called_once()
            self.assertEqual(sockets[0].request.count('GET '), 1)
            self.assertNotIn('169.254.169.254', sockets[0].request)
            self.assertTrue(sockets[0].closed)
            self.assertTrue(sockets[0].reply.closed)

    def test_failed_send_still_closes_the_pinned_connection(self):
        with self.wire(self.response()) as (sockets, _dns, _tls):
            sockets[0].send_error = OSError('synthetic socket failure')
            with self.assertRaisesRegex(attachments.FetchError, 'request failed'):
                attachments.http_get(self.signed)
        self.assertTrue(sockets[0].closed)

    def test_signed_webhook_identity_cannot_change_metadata_authority(self):
        import trade_email_import
        from test_trade_email_import import signed, SECRET
        from test_trade_attachment_import import event, AID, TEXT
        payload = event()
        mid = '<message?x=1#fragment@sender.test>'
        payload['message']['message_id'] = mid
        raw, headers = signed(payload)
        verified, _ident = trade_email_import.verify_svix(raw, headers, SECRET, now=1000000)
        text_url = self.signed.replace('/path%2Fobject', '/plain%2Fobject')
        metadata = json.dumps(dict(attachment_id=AID, download_url=self.signed, text_url=text_url)).encode()
        with self.wire(self.response(metadata), self.response(b'%PDF-1.4\noriginal'),
                       self.response(TEXT.encode())) as (sockets, dns, tls):
            result = attachments.enrich_event(verified, {}, 'robsimon@gmx.de', 'local-only-test-api-key')
        self.assertEqual(result['status'], 'pending-review')
        self.assertFalse(result['activeTrade'])
        self.assertEqual(result['quantity'], 1)
        target = ('/v0/inboxes/bob-degiro%40agentmail.to/messages/'
                  '%3Cmessage%3Fx%3D1%23fragment%40sender.test%3E/attachments/att-pdf-123')
        self.assertTrue(sockets[0].request.startswith('GET ' + target + ' HTTP/1.1\r\n'))
        self.assertIn('Host: api.agentmail.to\r\n', sockets[0].request)
        self.assertIn('Authorization: Bearer local-only-test-api-key\r\n', sockets[0].request)
        self.assertEqual([call.args[0] for call in dns.call_args_list],
                         ['api.agentmail.to', 'd111111abcdef8.cloudfront.net', 'd111111abcdef8.cloudfront.net'])
        self.assertEqual([call.kwargs['server_hostname'] for call in tls.call_args_list],
                         ['api.agentmail.to', 'd111111abcdef8.cloudfront.net', 'd111111abcdef8.cloudfront.net'])
        self.assertEqual([sock.timeout for sock in sockets], [5, 8, 5])
        for sock in sockets[1:]:
            self.assertNotIn('Authorization:', sock.request)
        self.assertTrue(all(sock.closed and sock.reply.closed for sock in sockets))

    @staticmethod
    def answer(ip):
        family = socket.AF_INET6 if ':' in ip else socket.AF_INET
        target = (ip, 443, 0, 0) if family == socket.AF_INET6 else (ip, 443)
        return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', target)

    def test_private_mixed_and_special_dns_answers_are_rejected_before_dial(self):
        public = self.answer('8.8.8.8')
        for ip in ('127.0.0.1', '10.0.0.1', '172.16.0.1', '192.168.1.1', '169.254.169.254',
                   '100.64.0.1', '0.0.0.0', '224.0.0.1', '::1', 'fd00::1', 'fe80::1',
                   '::ffff:127.0.0.1', '64:ff9b::a00:1', 'ff02::1'):
            with self.subTest(ip=ip), patch.object(attachments.socket, 'getaddrinfo',
                    return_value=[public, self.answer(ip)]), patch.object(attachments.socket, 'socket') as dial:
                with self.assertRaises(attachments.FetchError):
                    attachments._public_socket(('download.cloudfront.net', 443), 5)
                dial.assert_not_called()

    def test_public_addresses_are_resolved_once_and_pinned_with_original_tls_host(self):
        answer = self.answer('8.8.8.8')
        raw_socket = Mock()
        context = ssl.create_default_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        with patch.object(attachments.socket, 'getaddrinfo', return_value=[answer]) as dns, \
             patch.object(attachments.socket, 'socket', return_value=raw_socket), \
             patch.object(context, 'wrap_socket', return_value=Mock()) as tls:
            connection = attachments._PublicHTTPSConnection('download.cloudfront.net', timeout=8, context=context)
            connection.connect()
            connection.close()
        dns.assert_called_once_with('download.cloudfront.net', 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        raw_socket.connect.assert_called_once_with(('8.8.8.8', 443))
        raw_socket.settimeout.assert_called_once_with(8)
        tls.assert_called_once_with(raw_socket, server_hostname='download.cloudfront.net')
        with patch.object(attachments.socket, 'getaddrinfo') as dns:
            connection = attachments._PublicHTTPSConnection('proxy.test', timeout=8)
            connection.set_tunnel('download.cloudfront.net', 443)
            with self.assertRaises(attachments.FetchError):
                connection.connect()
            dns.assert_not_called()

    def test_public_ipv6_fallback_closes_failed_socket_without_resolving_again(self):
        first, second = Mock(), Mock()
        first.connect.side_effect = OSError('synthetic connect failure')
        ipv6 = self.answer('2001:4860:4860::8888')
        with patch.object(attachments.socket, 'getaddrinfo',
                return_value=[self.answer('8.8.8.8'), ipv6]) as dns, \
             patch.object(attachments.socket, 'socket', side_effect=[first, second]):
            self.assertIs(attachments._public_socket(('download.cloudfront.net', 443), 5), second)
        dns.assert_called_once()
        first.close.assert_called_once()
        second.connect.assert_called_once_with(ipv6[-1])
        second.close.assert_not_called()


if __name__ == '__main__':
    unittest.main()
