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

if __name__=="__main__":
    unittest.main()
