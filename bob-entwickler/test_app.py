import unittest
from unittest.mock import patch
import app

class TestConsole(unittest.TestCase):
    def test_invalid_task(self):
        for value in ("", "  ", None, 2, "x"*6001):
            with self.assertRaises(ValueError):
                app.validate_task(value)
    def test_public_ack_required(self):
        with patch.object(app, "github") as github:
            with self.assertRaises(ValueError):
                app.submit("Fehler beheben", False)
            github.assert_not_called()
    def test_submit_issue(self):
        with patch.object(app, "github", return_value={"number": 42, "html_url":"https://github.com/ichrob/gold-dashboard1/issues/42", "state":"open"}) as github:
            self.assertEqual(app.submit("Fehler beheben", True)["number"],42)
            path, payload=github.call_args.args
            self.assertEqual(path,"/issues")
            self.assertTrue(payload["title"].startswith(app.PREFIX))
            self.assertIn("noch keine automatische Ausführung",payload["body"])
    def test_task_filter(self):
        items=[{"number":1,"title":app.PREFIX+"Test","state":"open","html_url":"x","updated_at":"now"},{"title":"other"},{"title":app.PREFIX+"PR","pull_request":{}}]
        with patch.object(app,"github",return_value=items):
            self.assertEqual(len(app.tasks()),1)
    def test_path_validation(self):
        with patch.object(app,"github") as github:
            for path in ("../file",".env","config/secret.json","signing.jks","x//y"):
                with self.assertRaises(ValueError):
                    app.read_source(path)
            github.assert_not_called()
    def test_sensitive_path_components_are_rejected_before_source_request(self):
        paths = ("src/.ENV.local/report.py", "src/myCredential/report.py",
                 "src/private-key.py", "src/private_key.py", "src/privatekey.py",
                 "src/signing.PEM/report.py", "src/config.P12", "src/config.KEY")
        with patch.object(app, "github") as github:
            for path in paths:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    app.read_source(path)
            github.assert_not_called()
        with patch.object(app, "github", return_value={"type":"file", "encoding":"base64",
                                                       "size":4, "content":"c2FmZQ=="}):
            self.assertEqual(app.read_source("src/private.py"), "safe")

    def test_repository_path_filter_preserves_case_and_component_boundaries(self):
        cases = {"report.py":False, "builder/report.py":False, "src/.env/report.py":True,
                 "BUILD/report.py":True, "dİst/report.py":True, "ſecret/report.py":True,
                 "Keystore/report.py":True, "private-key/report.py":True,
                 "report.pem.py":False, "secret\n/report.py":False,
                 "x\nsecret/report.py":False, "x\n/secret/report.py":True,
                 "secret.py\n":True, ".env\nx/report.py":True}
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(app._blocked_source_path(path, index=True), expected)

    def test_long_repository_path_does_not_need_wildcard_backtracking(self):
        path = ("component/" * 10000) + "report.py"
        with patch.object(app, "github", return_value={"tree":[{"type":"blob", "path":path, "size":4}]}):
            self.assertEqual(app.find_sources("report")["files"][0]["path"], path)
    def test_no_model(self):
        with patch.object(app,"MODEL",""):
            with self.assertRaises(ValueError):
                app.plan("Verbesserung")
    def test_model_plan(self):
        with patch.object(app,"MODEL","test"), patch.object(app,"find_sources",return_value={"files":[]}), patch.object(app,"request_json",return_value={"message":{"content":"Plan"}}):
            self.assertEqual(app.plan("Verbesserung"),{"plan":"Plan"})

    def test_find_sources(self):
        tree = {"truncated": True, "tree": [
            {"type":"blob","path":"android/DiagnosticReport.java","size":200},
            {"type":"blob","path":"config/secret_error.json","size":100},
            {"type":"blob","path":"build/error.py","size":100},
            {"type":"blob","path":"chart.py","size":200},
            {"type":"tree","path":"error.py"}]}
        with patch.object(app,"github",return_value=tree):
            result=app.find_sources("Fehler beheben")
        self.assertTrue(result["truncated"])
        self.assertEqual([x["path"] for x in result["files"]],["android/DiagnosticReport.java"])
    def test_plan_auto_context(self):
        with patch.object(app,"MODEL","test"), patch.object(app,"find_sources",return_value={"files":[{"path":"report.py","size":100}]}), patch.object(app,"read_source",return_value="def report(): pass"), patch.object(app,"request_json",return_value={"message":{"content":"Plan"}}) as api:
            self.assertEqual(app.plan("Fehler"),{"plan":"Plan"})
            self.assertIn("def report(): pass",api.call_args.args[1]["messages"][1]["content"])
    def test_page_search_js_escaping(self):
        self.assertIn("r.method+'\\n'", app.PAGE)

    def test_proposal_preview(self):
        import json
        response={"message":{"content":json.dumps({"summary":"Test","replacement":"x = 2\n","tests":["Check x"]})}}
        with patch.object(app,"MODEL","test"), patch.object(app,"read_source",return_value="x = 1\n"), patch.object(app,"request_json",return_value=response), patch.object(app,"github") as git:
            result=app.propose_change("Verbessere Beispiel","example.py")
            self.assertIn("-x = 1",result["diff"])
            self.assertIn("+x = 2",result["diff"])
            self.assertEqual(len(result["base_sha256"]),64)
            self.assertIn("nicht ausgeführt",result["status"])
            git.assert_not_called()

    def test_proposal_rejects_invalid_python(self):
        import json
        response={"message":{"content":json.dumps({"replacement":"def broken(\n"})}}
        with patch.object(app,"MODEL","test"), patch.object(app,"read_source",return_value="x = 1\n"), patch.object(app,"request_json",return_value=response):
            with self.assertRaisesRegex(ValueError,"Syntaxfehler"):
                app.propose_change("Verbessere Beispiel","example.py")

    def test_proposal_requires_concrete_file(self):
        with patch.object(app,"MODEL","test"), patch.object(app,"read_source") as source:
            with self.assertRaises(ValueError):
                app.propose_change("Verbessere Beispiel","")
            source.assert_not_called()

    def test_proposal_refusal_or_no_change(self):
        import json
        for replacement in (None,"x = 1\n"):
            response={"message":{"content":json.dumps({"replacement":replacement})}}
            with patch.object(app,"MODEL","test"), patch.object(app,"read_source",return_value="x = 1\n"), patch.object(app,"request_json",return_value=response):
                with self.assertRaises(ValueError):
                    app.propose_change("Test","example.py")

    def test_start_task_with_explicit_path(self):
        with patch.object(app,"MODEL","test"), patch.object(app,"find_sources") as search, patch.object(app,"propose_change",return_value={"path":"example.py"}) as propose:
            result=app.start_task("Beispiel verbessern","example.py")
            self.assertEqual(result["status"],"draft_ready")
            propose.assert_called_once_with("Beispiel verbessern","example.py",save_draft=True)
            search.assert_not_called()

    def test_start_task_automatic_selection(self):
        candidates={"files":[{"path":"report.py","score":6,"size":100},{"path":"notes.md","score":2,"size":100}]}
        with patch.object(app,"MODEL","test"), patch.object(app,"find_sources",return_value=candidates), patch.object(app,"propose_change",return_value={"path":"report.py"}) as propose:
            self.assertEqual(app.start_task("Bericht")["status"],"draft_ready")
            propose.assert_called_once_with("Bericht","report.py",save_draft=True)

    def test_start_task_ambiguous_or_truncated(self):
        for index in ({"files":[{"path":"a.py","score":6,"size":10},{"path":"b.py","score":5,"size":10}]},{"files":[{"path":"a.py","score":6,"size":10}],"truncated":True},{"files":[{"path":"a.py","score":1,"size":10}]}):
            with patch.object(app,"MODEL","test"), patch.object(app,"find_sources",return_value=index), patch.object(app,"propose_change") as propose:
                self.assertEqual(app.start_task("Test")["status"],"needs_file")
                propose.assert_not_called()

    def test_start_task_skips_unsupported_and_oversized_files(self):
        index={"files":[{"path":"build.yml","score":12,"size":100},{"path":"big.py","score":9,"size":app.LIMIT+1}]}
        with patch.object(app,"MODEL","test"), patch.object(app,"find_sources",return_value=index), patch.object(app,"propose_change") as propose:
            self.assertEqual(app.start_task("Test")["candidates"],[])
            propose.assert_not_called()

    def test_start_task_model_missing(self):
        with patch.object(app,"MODEL",""), patch.object(app,"find_sources") as search:
            with self.assertRaisesRegex(ValueError,"KI-Modell"):
                app.start_task("Test")
            search.assert_not_called()

if __name__=="__main__":
    unittest.main()
