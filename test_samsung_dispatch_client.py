import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import gold_research_external as external


class SamsungDispatchTests(unittest.TestCase):
    def test_claim_identifies_application_before_any_research(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.status = 204
        now = datetime(2026, 12, 1, 19, 5, tzinfo=timezone.utc)
        with patch.dict(external.os.environ, {}, clear=True), \
                patch.object(external, "datetime") as clock, \
                patch.object(external, "closed_seconds", return_value=False), \
                patch.object(external.request, "build_opener", return_value=opener), \
                patch.object(external.subprocess, "run") as sign:
            clock.now.return_value = now
            sign.return_value.stdout = b"test signature"
            self.assertEqual(external.main(), 0)
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.endswith("/claim"))
        self.assertEqual(request.get_header("User-agent"), "Bob-Samsung-Research/1.0")
        self.assertIsNotNone(request.get_header("X-device-signature"))
