import unittest
from unittest.mock import patch
import app


def item(n, pr=False):
    result = {"number": n, "title": "Regulärer Fall " + str(n), "state": "open"}
    if pr:
        result["pull_request"] = {}
    return result


class OpenWorkTests(unittest.TestCase):
    def test_open_issues_and_prs_are_separate_including_ordinary_titles(self):
        first = [item(n) for n in range(1, 101)]
        with patch.object(app, "github", side_effect=[first, [item(100), item(101, True)]]) as gh:
            r = app.open_work()
        self.assertEqual([x["number"] for x in r["issues"]], list(range(1, 101)))
        self.assertEqual(r["prs"], [{"number": 101, "title": "Regulärer Fall 101"}])
        self.assertTrue(r["complete"])
        self.assertEqual([c.args[0] for c in gh.call_args_list],
                         ["/issues?state=open&sort=created&direction=asc&per_page=100&page=" + str(p) for p in (1, 2)])
    def test_limit_marks_result_partial(self):
        with patch.object(app, "github", return_value=[item(i+1) for i in range(100)]) as gh:
            self.assertFalse(app.open_work()["complete"])
            self.assertEqual(gh.call_count, 3)
    def test_error_is_never_reported_as_empty(self):
        for bad in ({"message": "unavailable"}, [{}], [{"number": True, "title": "x", "state": "open"}]):
            with self.subTest(bad=bad), patch.object(app, "github", return_value=bad):
                with self.assertRaises(ValueError):
                    app.open_work()
        with patch.object(app, "github", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                app.open_work()
    def test_empty_list_and_links(self):
        with patch.object(app, "github", return_value=[]):
            self.assertEqual(app.open_work(), {"issues": [], "prs": [], "complete": True})
        self.assertIn("/api/open-work", app.PAGE)
