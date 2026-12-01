import unittest
from unittest.mock import MagicMock, patch

import cumulative_report_runtime_preview as runtime
import storage_brief


class RuntimeTests(unittest.TestCase):
    def test_disabled_never_starts_worker(self):
        with patch.dict(runtime.os.environ,{},clear=True), patch.object(runtime.threading,"Thread") as thread:
            self.assertEqual(runtime.request_preview()["status"],"disabled")
            thread.assert_not_called()

    def test_memory_and_maintenance_precede_connection(self):
        gate=MagicMock()
        gate.return_value.__enter__.return_value=False
        with patch("ocr_workload_priority.try_maintenance_slot",gate), patch.object(runtime,"_connect") as connect:
            self.assertEqual(runtime._sample()["status"],"deferred-workload")
            connect.assert_not_called()
        gate.return_value.__enter__.return_value=True
        with patch("ocr_workload_priority.try_maintenance_slot",gate), patch("gold_research_preflight.headroom",return_value={"allowed":False}), patch.object(runtime,"_connect") as connect:
            self.assertEqual(runtime._sample()["status"],"deferred-memory")
            connect.assert_not_called()

    def test_cached_result_does_not_start_another_worker(self):
        with patch.dict(runtime.os.environ,{runtime.FLAG:"1","DATABASE_URL":"test"},clear=True), patch.object(runtime,"_CACHE",{"status":"sampled","observedAtMs":123}), patch.object(runtime,"_NEXT",10), patch.object(runtime,"_RUNNING",False), patch.object(runtime.time,"monotonic",return_value=1), patch.object(runtime.threading,"Thread") as thread:
            self.assertEqual(runtime.request_preview()["observedAtMs"],123)
            thread.assert_not_called()

    def test_public_projection_redacts_unknown_payloads_and_disallows_deletion(self):
        out=storage_brief.project({"status":"observed","cumulativeReportPreview":{
            "status":"sampled","sourceRows":7,"normalizedSharedEntryBytes":123,
            "deletionAuthorized":True,"physicalBytesFreed":999,"raw":"private"}})["cumulativeReportPreview"]
        self.assertEqual(out["sourceRows"],7)
        self.assertEqual(out["normalizedSharedEntryBytes"],123)
        self.assertNotIn("raw",out)
        self.assertFalse(out["deletionAuthorized"])
        self.assertIsNone(out["physicalBytesFreed"])
