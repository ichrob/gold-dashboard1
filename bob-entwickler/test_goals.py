import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import app
import drafts
import goals


class GoalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for ctx in (
            patch.object(drafts, "DB_PATH", Path(temp.name) / "test.sqlite3"),
            patch.object(app, "find_sources", return_value={"files": []}),
            patch.object(app, "github", return_value={"state": "open", "title": "RAM-Befund"}),
        ):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_spoken_intents(self):
        for goal, kind in (("Warum ist der RAM hoch?", "Untersuchung"),
                           ("Prüf mal die Favoriten", "Kontrolle"),
                           ("Behebe den Fehler", "Reparatur"),
                           ("Bau mir eine Glocke", "Entwicklung")):
            self.assertEqual(goals.classify(goal), kind)

    def test_simultaneous_goal_includes_screenshot_and_report(self):
        with patch.object(goals, "screenshot_text", return_value="RAM 85 %"), patch.object(
                app, "plan", return_value={"plan": "Messwert prüfen"}) as plan:
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda _: goals.handle("Warum so hoch?", "image", "", app), range(2)))
            self.assertEqual(results[0], results[1])
            plan.assert_called_once()
            self.assertIn("RAM 85 %", plan.call_args.args[0])
            self.assertIn("RAM-Befund", plan.call_args.args[0])

    def test_recover_persisted_failure(self):
        with patch.object(app, "plan", side_effect=ValueError("Modell fehlt")):
            with self.assertRaises(ValueError):
                goals.handle("Untersuche den RAM", "", "", app)
        with patch.object(app, "plan", return_value={"plan": "RAM-Messung"}):
            self.assertEqual(goals.resume_pending(app)[0]["status"], "Analyseplan erstellt")
            self.assertEqual(goals.resume_pending(app), [])

    def test_invalid_screenshot_rejected(self):
        with self.assertRaises(ValueError):
            goals.screenshot_text(base64.b64encode(b"invalid").decode())
