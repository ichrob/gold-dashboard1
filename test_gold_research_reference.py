import unittest
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import gold_research_reference as ref


class ReplayTest(unittest.TestCase):
    def test_reference_replayed_and_input_changes_detected(self):
        day = date(2026, 11, 27)
        cutoff = "2026-11-27T19:00:00+00:00"
        provenance = {"archiveAsOf": cutoff, "rowLimit": 8400}
        expected = ref.daily.center.run([])
        expected.update(archiveEvidence=provenance, forwardReview={"status":"test"},
                        operatingSample={"calculationSeconds":2}, legacyReview={})
        @contextmanager
        def db():
            def execute(sql, params=None):
                row = (expected,) if "WHERE run_day=%s" in sql else None
                return SimpleNamespace(fetchone=lambda: row)
            yield SimpleNamespace(execute=execute)
        with patch.object(ref.daily.archive, "read_rows", return_value=([], provenance)), \
             patch.object(ref.daily.forward, "advance", return_value={"status":"test"}):
            self.assertEqual(ref.replay(day, db), "matched")
            expected["evidence"]["sha256"] = "0"*64
            self.assertEqual(ref.replay(day, db), "mismatch")
