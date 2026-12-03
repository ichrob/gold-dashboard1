import io
import json
import textwrap
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch


class CollectionHealthWorkflowTests(unittest.TestCase):
    def test_registered_paper_inventory_is_checked_without_legacy_five_limit(self):
        workflow = Path('.github/workflows/bob-collection-health.yml').read_text(encoding='utf-8')
        self.assertNotIn("accountsTotal')==5", workflow)
        self.assertIn("accounts_total>=7", workflow)
        self.assertIn("accounts_checked==accounts_total", workflow)
        self.assertIn("all registered paper ledgers", workflow)

    def test_runtime_watchdog_does_not_gate_its_own_deployment(self):
        workflow = Path('.github/workflows/bob-collection-health.yml').read_text(encoding='utf-8')
        import yaml
        config = yaml.safe_load(workflow)
        triggers = config.get('on', config.get(True))
        self.assertNotIn('push', triggers)
        self.assertIn('schedule', triggers)
        self.assertIn('workflow_dispatch', triggers)
        self.assertNotIn('GITHUB_SHA', workflow)
        self.assertIn("monitor.get('status')=='ok'", workflow)
        self.assertIn("paper.get('realOrders') is False", workflow)

    def test_owner_storage_pause_during_market_hours(self):
        workflow = Path(__file__).with_name(".github") / "workflows/bob-collection-health.yml"
        block = workflow.read_text().split("          python - <<'PY'\n")[-1]
        script = textwrap.dedent(block.split("          PY\n")[0])

        class TradingTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 3, 9, 30, tzinfo=tz)

        for phase, reason, paper_state, running, healthy in [
            ("owner-storage-pause", "owner-storage-pause", "paused", False, True),
            ("stopped", "owner-storage-pause", "paused", False, False),
            ("owner-storage-pause", None, "paused", False, False),
            ("owner-storage-pause", "owner-storage-pause", "ok", False, False),
            ("owner-storage-pause", "owner-storage-pause", "paused", True, False),
            ("ready", None, "ok", True, True),
        ]:
            with self.subTest(phase=phase, reason=reason, paper_state=paper_state, running=running):
                snapshots = {
                    "bob-health": {
                        "status": "ok", "automaticCollection": {"enabled": True, "running": True},
                        "strategyResearch": {"phase": phase, "enabled": running, "running": running,
                                             "lastAttemptAt": "2026-12-03T08:00:00Z"},
                    },
                    "bob-monitor-health": {"status": "ok", "monitorStatus": "active"},
                    "bob-push-health": {"ok": True, "paperObservation": {
                        "state": paper_state, "pauseReason": reason, "accountsTotal": 8,
                        "accountsChecked": 8, "realOrders": False, "maxCheckAgeSeconds": 30,
                    }},
                }

                def read_snapshot(path, **kwargs):
                    return io.StringIO(json.dumps(snapshots[Path(path).stem]))

                with patch("datetime.datetime", TradingTime), patch("builtins.open", read_snapshot):
                    if healthy:
                        exec(script, {"print": lambda *_: None})
                    else:
                        with self.assertRaises(AssertionError):
                            exec(script, {})


if __name__ == '__main__':
    unittest.main()
