"""Header-boundary checks with a real HTTP response writer, without a listener."""
import io
import unittest
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch

import bob_auth
import push_server


class ResponseHeaderBoundaries(unittest.TestCase):
    def handler(self):
        handler = object.__new__(BaseHTTPRequestHandler)
        handler.request_version = 'HTTP/1.1'
        handler.protocol_version = 'HTTP/1.1'
        handler.command = 'GET'
        handler.headers = {}
        handler.wfile = io.BytesIO()
        handler.log_request = lambda *args: None
        return handler

    def test_redirect_and_cookie_controls_fail_before_response_bytes(self):
        for control in ('\r', '\n', '\r\n', '\x00', '\t', '\x7f'):
            for field in ('location', 'cookie'):
                with self.subTest(control=repr(control), field=field):
                    handler = self.handler()
                    kwargs = {'location': '/safe', 'cookies': ('session=valid; Secure',)}
                    if field == 'location':
                        kwargs['location'] = '/safe' + control + 'Injected: yes'
                    else:
                        kwargs['cookies'] = ('session=valid' + control + 'Injected: yes',)
                    with self.assertRaises(ValueError):
                        bob_auth.send(handler, 303, **kwargs)
                    self.assertEqual(handler.wfile.getvalue(), b'')
                    self.assertFalse(getattr(handler, '_headers_buffer', []))

    def test_valid_oauth_location_and_cookie_generator_are_preserved(self):
        handler = self.handler()
        target = 'https://client.example/callback?code=a%2Fb&state=abc'
        cookies = (value for value in ('a=1; Secure', 'b=2; HttpOnly'))
        bob_auth.send(handler, 303, location=target, cookies=cookies)
        wire = handler.wfile.getvalue()
        self.assertIn(('Location: ' + target + '\r\n').encode(), wire)
        self.assertIn(b'Set-Cookie: a=1; Secure\r\n', wire)
        self.assertIn(b'Set-Cookie: b=2; HttpOnly\r\n', wire)
        self.assertIn(b'Content-Length: 0\r\n', wire)

    def test_cors_rejects_controls_before_echo_with_or_without_configuration(self):
        for configured in ('', 'https://bob.example'):
            with patch.object(push_server, 'BOB_ORIGIN', configured):
                for suffix in ('\r\nInjected: yes', '\nInjected: yes', '\x00', '\t', '\x7f'):
                    handler = self.handler()
                    handler.headers['Origin'] = 'https://bob.example' + suffix
                    self.assertFalse(push_server.cors(handler))
                    self.assertFalse(getattr(handler, '_headers_buffer', []))
                handler = self.handler()
                handler.headers['Origin'] = 'https://bob.example'
                self.assertTrue(push_server.cors(handler))
                handler.end_headers()
                self.assertIn(b'Access-Control-Allow-Origin: https://bob.example\r\n',
                              handler.wfile.getvalue())


if __name__ == '__main__':
    unittest.main()
