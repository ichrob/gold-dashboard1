import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import gold_research_external as external


class SamsungDispatchTests(unittest.TestCase):
    def test_claim_identifies_application_before_any_research(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.status = 204
        now = datetime(2026, 12, 1, 19, 5, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt.json"
            with patch.dict(external.os.environ,
                            {"BOB_RESEARCH_EXECUTOR_RECEIPT_PATH": str(receipt)}, clear=True), \
                    patch.object(external, "datetime") as clock, \
                    patch.object(external, "closed_seconds", return_value=False), \
                    patch.object(external.request, "build_opener", return_value=opener), \
                    patch.object(external.subprocess, "run") as sign:
                clock.now.return_value = now
                sign.return_value.stdout = b"test signature"
                self.assertEqual(external.main(), 0)
            state = json.loads(receipt.read_text())
            self.assertEqual(state["stage"], "claim-empty")
            self.assertEqual(state["executor"], "samsung")
            self.assertEqual(state["lastWindowDay"], "2026-12-01")
            self.assertEqual(state["lastClaimStatus"], "empty")
        opener.open.assert_called_once()
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.endswith("/claim"))
        self.assertEqual(request.get_header("User-agent"), "Bob-Samsung-Research/1.0")
        self.assertIsNotNone(request.get_header("X-device-signature"))

    def test_receipt_preserves_last_complete_outside_window(self):
        now = datetime(2026, 12, 1, 22, 5, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt.json"
            receipt.write_text(json.dumps({"lastCompleteDay": "2026-11-30",
                                           "unexpectedField": "not-retained"}))
            with patch.dict(external.os.environ,
                            {"BOB_RESEARCH_EXECUTOR_RECEIPT_PATH": str(receipt)}, clear=True), \
                    patch.object(external, "datetime") as clock, \
                    patch.object(external, "closed_seconds", return_value=False), \
                    patch.object(external.request, "build_opener") as opener:
                clock.now.return_value = now
                self.assertEqual(external.main(), 0)
            state = json.loads(receipt.read_text())
            self.assertEqual(state["stage"], "outside-window")
            self.assertEqual(state["lastCompleteDay"], "2026-11-30")
            self.assertEqual(state["lastLocalHour"], 23)
            self.assertNotIn("unexpectedField", state)
            opener.assert_not_called()

    def test_receipt_recovers_from_invalid_previous_json(self):
        now = datetime(2026, 12, 1, 22, 5, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt.json"
            receipt.write_text("not-json")
            with patch.dict(external.os.environ,
                            {"BOB_RESEARCH_EXECUTOR_RECEIPT_PATH": str(receipt)}, clear=True), \
                    patch.object(external, "datetime") as clock, \
                    patch.object(external, "closed_seconds", return_value=False):
                clock.now.return_value = now
                self.assertEqual(external.main(), 0)
            state = json.loads(receipt.read_text())
            self.assertEqual(state["stage"], "outside-window")
            self.assertEqual(state["executor"], "samsung")

    def test_receipt_records_claim_result_and_signed_complete_without_lease_value(self):
        opener = MagicMock()
        claim_response = MagicMock()
        claim_response.__enter__.return_value.status = 200
        claim_response.__enter__.return_value.read.return_value = \
            b'{"day":"2026-12-01","lease":"private-lease"}'
        complete_response = MagicMock()
        opener.open.side_effect = [claim_response, complete_response]
        now = datetime(2026, 12, 1, 19, 5, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt.json"
            env = {"BOB_RESEARCH_EXECUTOR_RECEIPT_PATH": str(receipt),
                   "BOB_RESEARCH_DEVICE_TOKEN": "configured-for-test",
                   "BOB_RESEARCH_DATABASE_URL": "configured-for-test"}
            with patch.dict(external.os.environ, env, clear=True), \
                    patch.object(external, "datetime") as clock, \
                    patch.object(external, "closed_seconds", return_value=False), \
                    patch.object(external.request, "build_opener", return_value=opener), \
                    patch.object(external.daily, "run_once", return_value={"status": "stored"}):
                clock.now.return_value = now
                self.assertEqual(external.main(), 0)
            state_text = receipt.read_text()
            state = json.loads(state_text)
            self.assertEqual(state["stage"], "complete")
            self.assertEqual(state["lastClaimStatus"], "acquired")
            self.assertTrue(state["lastClaimLeaseObserved"])
            self.assertEqual(state["lastResultStatus"], "stored")
            self.assertEqual(state["lastCompleteStatus"], "signed")
            self.assertNotIn("private-lease", state_text)
            self.assertNotIn("configured-for-test", state_text)
