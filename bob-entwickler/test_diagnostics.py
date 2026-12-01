import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import app

class DiagnosticsTests(unittest.TestCase):
    def test_missing_configuration(self):
        with patch.object(app,"TOKEN",""),patch.object(app,"MODEL",""),patch.object(app.drafts,"listing",return_value=[]),patch.object(app,"github",return_value={"object":{"sha":"abc"}}) as git,patch.object(app,"request_json") as http:
            result=app.diagnostics()
            self.assertEqual([x["status"] for x in result["checks"]],["ready","missing","ready"])
            self.assertFalse(result["draft_prerequisites_ready"])
            git.assert_called_once_with("/git/ref/heads/main",timeout=8)
            self.assertIn("ohne Token",result["checks"][0]["message"])
            http.assert_not_called()

    def test_ready_read_only(self):
        with patch.object(app,"TOKEN","secret-token"),patch.object(app,"MODEL","test"),patch.object(app.drafts,"listing",return_value=[]),patch.object(app,"github",return_value={"object":{"sha":"abc"}}) as git,patch.object(app,"request_json",return_value={"models":[{"name":"test:latest"}]}) as http:
            result=app.diagnostics()
            self.assertTrue(result["draft_prerequisites_ready"])
            self.assertNotIn("secret-token",str(result))
            git.assert_called_once_with("/git/ref/heads/main",timeout=8)
            http.assert_called_once_with("http://127.0.0.1:11434/api/tags",timeout=8)
            self.assertIn("Kein Nachweis",result["limitations"])

    def test_failures_are_redacted(self):
        with patch.object(app,"TOKEN","secret-token"),patch.object(app,"MODEL","test"),patch.object(app,"github",side_effect=HTTPError("url",403,"secret-token",None,None)),patch.object(app,"request_json",side_effect=RuntimeError("private-data")),patch.object(app.drafts,"listing",side_effect=OSError("private-path")):
            result=app.diagnostics()
            self.assertEqual([x["status"] for x in result["checks"]],["blocked"]*3)
            for text in ("secret-token","private-data","private-path"):
                self.assertNotIn(text,str(result))

    def test_archive_full_and_model_missing(self):
        with patch.object(app,"TOKEN",""),patch.object(app,"MODEL","test"),patch.object(app,"github",return_value={"object":{"sha":"abc"}}),patch.object(app,"request_json",return_value={"models":[]}),patch.object(app.drafts,"MAX_DRAFTS",1),patch.object(app.drafts,"listing",return_value=[{}]):
            result=app.diagnostics()
            self.assertEqual([x["status"] for x in result["checks"]],["ready","missing","blocked"])

    def test_anonymous_read_and_write_rejection(self):
        with patch.object(app,"TOKEN",""),patch.object(app,"request_json",return_value={"object":{"sha":"abc"}}) as http:
            app.github("/git/ref/heads/main")
            self.assertNotIn("Authorization",http.call_args.args[2])
            for path,payload in (("/issues",{"title":"test"}),("/git/refs",{"ref":"refs/heads/test"}),("/pulls",{}),("/git/commits/abc",None)):
                with self.assertRaises(ValueError):
                    app.github(path,payload)
            self.assertEqual(http.call_count,1)

if __name__=="__main__":
    unittest.main()
