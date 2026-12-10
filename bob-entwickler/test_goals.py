import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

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

    def test_explicit_correction_request_without_model(self):
        with patch.object(app, "MODEL", "fixture"), patch.object(app, "request_json",
                side_effect=AssertionError("explicit intent must not invoke the model")):
            for goal in ("Beim Öffnen tritt eine Ausnahme auf. Gewünscht ist eine Fehlerkorrektur.",
                         "Fehlerkorrektur", "Bitte um die Fehlerkorrektur."):
                self.assertEqual(goals.classify(goal, app), "Reparatur")
            self.assertEqual(goals.classify("Prüfe die Fehlerkorrektur.", app), "Kontrolle")
            self.assertEqual(goals.classify("Untersuche die Fehlerkorrektur.", app), "Untersuchung")
        self.assertEqual(goals.classify("Ich möchte keine Fehlerkorrektur."), "Untersuchung")

    def make_due(self):
        with drafts.connection() as db:
            db.execute("UPDATE pending_goals SET retry_after=0")

    def test_control_recovers_after_github_comment_read_fails(self):
        issue = {"state": "open", "title": "Befund", "comments": 1}
        with patch.object(app, "github", side_effect=[issue, URLError("private detail")]):
            with self.assertRaises(goals.EvidenceUnavailable) as failure:
                goals.handle("Prüfe #2139", "", "", app)
        self.assertNotIn("private detail", str(failure.exception))
        summary = goals.coordination_summary()
        self.assertEqual(summary["failures"], {"SOURCE_UNAVAILABLE": 1})
        self.assertEqual(summary["reports"], 0)
        self.assertEqual(goals.resume_pending(app), [])
        self.make_due()
        with patch.object(app, "github", side_effect=[issue, [{"body": "Wieder erreichbar"}]]):
            report, = goals.resume_pending(app)
        self.assertEqual(report["status"], "Quellen geprüft")
        self.assertEqual(report["recovery"], {"attempts": 2, "previous_failure": "SOURCE_UNAVAILABLE"})
        self.assertIn("Letzter Bericht: Wieder erreichbar", report["sources"])
        self.assertEqual(goals.coordination_summary()["pending"], 0)

    def test_missing_announced_comment_defers_control_until_next_read(self):
        issue = {"state": "open", "title": "Befund", "comments": 1}
        with patch.object(app, "github", side_effect=[issue, []]):
            with self.assertRaises(goals.EvidenceUnavailable):
                goals.handle("Prüfe #2139", "", "", app)
        self.assertEqual(goals.coordination_summary()["reports"], 0)
        self.assertEqual(goals.coordination_summary()["failures"], {"SOURCE_UNAVAILABLE": 1})
        self.make_due()
        with patch.object(app, "github", side_effect=[issue, [{"body": "Vollständig"}]]):
            report, = goals.resume_pending(app)
        self.assertEqual(report["status"], "Quellen geprüft")
        self.assertIn("Letzter Bericht: Vollständig", report["sources"])

    def test_source_text_cannot_signal_a_failed_read(self):
        with patch.object(app, "github", return_value={"state": "open", "title": "Abruf fehlgeschlagen."}):
            report = goals.handle("Prüfe #2139", "", "", app)
        self.assertEqual(report["status"], "Quellen geprüft")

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
        self.make_due()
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
            self.make_due()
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
        self.make_due()
        with patch.object(app, "plan", return_value={"plan": "RAM-Messung"}):
            goals.resume_pending(app)
        summary = goals.coordination_summary()
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["reports"], 1)
        self.assertIn("Nicht", summary["production_acceptance"])


    def test_retry_cooldown_persists_and_pauses_after_limit(self):
        with patch.object(app, "plan", side_effect=ValueError("private error")) as plan:
            with self.assertRaises(ValueError):
                goals.handle("Untersuche den RAM", "", "", app)
            self.assertEqual(goals.resume_pending(app), [])
            plan.assert_called_once()
            for _ in range(goals.MAX_AUTOMATIC_ATTEMPTS - 1):
                self.make_due()
                self.assertEqual(goals.resume_pending(app)[0]["status"], "Wiederaufnahme ausstehend")
            self.make_due()
            self.assertEqual(goals.resume_pending(app), [])
            self.assertEqual(plan.call_count, goals.MAX_AUTOMATIC_ATTEMPTS)
        summary = goals.coordination_summary()
        self.assertEqual(summary["paused"], 1)
        self.assertEqual(summary["ready"], 0)
        self.assertEqual(summary["failures"], {"INPUT_OR_PREREQUISITE": 1})
        self.assertNotIn("private error", str(summary))
        with patch.object(app, "plan", return_value={"plan": "Jetzt verfügbar"}):
            report = goals.handle("Untersuche den RAM", "", "", app)
        self.assertEqual(report["status"], "Quellenanalyse erstellt")
        self.assertEqual(report["recovery"]["previous_failure"], "INPUT_OR_PREREQUISITE")
        self.assertEqual(goals.recent_reports()[0]["recovery"], report["recovery"])
        self.assertEqual(goals.coordination_summary()["pending"], 0)

    def test_legacy_queue_is_retained(self):
        with drafts.connection() as db:
            db.execute("""CREATE TABLE pending_goals(id TEXT PRIMARY KEY, goal TEXT,
                evidence TEXT, path TEXT, draft_id TEXT, last_attempt INTEGER)""")
            db.execute("INSERT INTO pending_goals VALUES ('old','Auftrag','','','d',0)")
        summary = goals.coordination_summary()
        self.assertEqual(summary["pending"], 1)
        self.assertEqual(summary["ready"], 1)
        with drafts.connection() as db:
            self.assertEqual(db.execute("SELECT goal FROM pending_goals WHERE id='old'").fetchone()[0], "Auftrag")


    def test_cooling_task_does_not_block_due_task(self):
        with patch.object(app, "plan", side_effect=ValueError("not ready")):
            for word in ("RAM", "Favoriten"):
                with self.assertRaises(ValueError):
                    goals.handle("Untersuche " + word, "", "", app)
        with drafts.connection() as db:
            db.execute("UPDATE pending_goals SET retry_after=0 WHERE goal='Untersuche Favoriten'")
        with patch.object(app, "plan", return_value={"plan": "Quellenanalyse"}) as plan:
            self.assertEqual(len(goals.resume_pending(app)), 1)
            plan.assert_called_once()
            self.assertIn("Favoriten", plan.call_args.args[0])
        self.assertEqual(goals.coordination_summary()["pending"], 1)
