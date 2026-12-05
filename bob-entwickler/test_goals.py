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
            self.assertEqual(goals.resume_pending(app)[0]["status"], "Quellenanalyse erstellt")
            self.assertEqual(goals.resume_pending(app), [])

    def test_invalid_screenshot_rejected(self):
        with self.assertRaises(ValueError):
            goals.screenshot_text(base64.b64encode(b"invalid").decode())

    def test_python_failure_uses_feedback_and_saves_one_draft(self):
        import json
        reply = lambda code: {"message": {"content": json.dumps({"replacement": code})}}
        with patch.object(app, "MODEL", "local"), patch.object(app, "read_source", return_value="x = 1"), patch.object(
                app, "request_json", side_effect=[reply("def broken("), reply("x = 2")]) as model:
            report = goals.handle("Repariere den Wert", "", "example.py", app)
            self.assertIn("Python-Syntaxfehler", str(model.call_args))
            self.assertEqual(drafts.listing()[0]["id"], report["draft_id"])
            self.assertEqual(len(drafts.listing()), 1)
            self.assertEqual(goals.resume_pending(app), [])

    def test_crash_after_saving_draft_resumes_without_second_inference(self):
        import json
        save = drafts.save

        def interrupted(*args, **kwargs):
            save(*args, **kwargs)
            raise OSError("interrupted")

        with patch.object(app, "MODEL", "local"), patch.object(app, "read_source", return_value="x = 1"), patch.object(
                app, "request_json", return_value={"message": {"content": json.dumps({"replacement": "x = 2"})}}) as model:
            with patch.object(drafts, "save", side_effect=interrupted), self.assertRaises(OSError):
                goals.handle("Repariere den Wert", "", "example.py", app)
            report = goals.resume_pending(app)[0]
            self.assertEqual(drafts.listing()[0]["id"], report["draft_id"])
            model.assert_called_once()

    def test_specialists_reuse_existing_issues_and_limit(self):
        from unittest.mock import Mock
        git = Mock(return_value={"state": "open", "title": "Befund"})
        names, notes = goals.evidence_for("Prüfe #2139 Werkzeugbibliothek, RAM, Gemini, D1 und CI", git)
        ids = [c.args[0] for c in git.call_args_list]
        self.assertEqual(len(ids), 4)
        self.assertEqual(ids.count("/issues/2139"), 1)
        self.assertIn("Werkzeugbibliothek", names)
        self.assertEqual(len(notes), 4)

    def test_coordination_reports_pending_not_success(self):
        initial = goals.coordination_summary()
        self.assertEqual(initial["pending"], 0)
        self.assertEqual(initial["reports"], 0)
        with patch.object(app, "plan", side_effect=ValueError("Modell fehlt")):
            with self.assertRaises(ValueError):
                goals.handle("Untersuche den RAM", "", "", app)
        summary = goals.coordination_summary()
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["reports"], 0)
        with patch.object(app, "plan", return_value={"plan": "RAM-Messung"}):
            goals.resume_pending(app)
        summary = goals.coordination_summary()
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["reports"], 1)
        self.assertIn("Nicht", summary["production_acceptance"])
