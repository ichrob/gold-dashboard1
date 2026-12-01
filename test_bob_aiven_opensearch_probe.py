import ssl
import unittest
from unittest.mock import Mock

from bob_aiven_opensearch_probe import probe

HOST = "example.project.aivencloud.com"
ENV = {"RENDER": "true", "BOB_OPENSEARCH_PILOT_ENABLED": "1",
       "BOB_OPENSEARCH_PLAN_CONFIRMED": "free",
       "BOB_OPENSEARCH_HOST": HOST,
       "BOB_OPENSEARCH_URI": f"https://fake:synthetic@{HOST}:12345"}


class OpenSearchProbeTests(unittest.TestCase):
    def test_disabled_and_invalid(self):
        factory = Mock()
        self.assertEqual(probe({}, factory), "disabled")
        for uri in (f"http://fake:fake@{HOST}:12345",
                    "https://fake:fake@other.aivencloud.com:12345",
                    f"https://fake:fake@{HOST}:12345/?x=1",
                    f"https://fake:fake@{HOST}:12345/index",
                    f"https://fake@{HOST}:12345"):
            self.assertEqual(probe({**ENV, "BOB_OPENSEARCH_URI": uri}, factory),
                             "invalid-configuration")
        factory.assert_not_called()

    def test_success_and_close(self):
        factory = Mock()
        conn = factory.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"status":"yellow","timed_out":false}'
        self.assertEqual(probe(ENV, factory), "cluster-yellow")
        factory.assert_called_once_with(HOST, 12345)
        self.assertEqual(conn.request.call_args.args[0], "GET")
        self.assertTrue(conn.request.call_args.args[1].startswith("/_cluster/health?"))
        response.read.assert_called_once_with(16385)
        conn.close.assert_called_once()

    def test_error_categories(self):
        for status, raw, expected in (
            (401, b"", "authentication-not-confirmed"),
            (302, b"", "http-not-confirmed"),
            (200, b"x"*16385, "response-not-confirmed"),
            (200, b'{"status":"green","timed_out":true}', "response-not-confirmed"),
            (200, b'{"status":"red","timed_out":false}', "cluster-red"),
        ):
            factory = Mock()
            response = factory.return_value.getresponse.return_value
            response.status = status
            response.read.return_value = raw
            self.assertEqual(probe(ENV, factory), expected)
            factory.return_value.close.assert_called_once()

    def test_tls_failure(self):
        factory = Mock()
        factory.return_value.request.side_effect = ssl.SSLError("synthetic")
        self.assertEqual(probe(ENV, factory), "tls-not-confirmed")
        factory.return_value.close.assert_called_once()
