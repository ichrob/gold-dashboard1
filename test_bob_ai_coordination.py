"""Pure/offline regression tests for Bob's bounded AI-repair handoff."""
from urllib.parse import parse_qs, urlparse
import unittest
from unittest.mock import patch

import bob_ai_coordination as c
from bob_issue_watchdog import issue_title


def issue(code, number, *, author="github-actions[bot]", state="open", title=None):
    return {"title": issue_title(code) if title is None else title, "number": number,
            "state": state, "user": {"login": author}}


def comment_page(path, comments):
    query = parse_qs(urlparse(path).query)
    size = int(query["per_page"][0])
    page = int(query["page"][0])
    start = (page - 1) * size
    return comments[start:start + size]


class CoordinationTests(unittest.TestCase):
    def test_whitelist_and_canonical_duplicate(self):
        cases = c.verified_cases([
            issue("scanner-unreachable", 40),
            issue("scanner-unreachable", 20),
            issue("scanner-unreachable", 10, state="closed"),
            issue("scanner-unreachable", 11, author="attacker"),
            issue("push-unhealthy", 8),
            issue("push-unhealthy", 7, title="Not a Bob help issue"),
            issue("push-unhealthy", 6) | {"pull_request": {}},
        ])
        self.assertEqual(cases, [(8, "push-unhealthy"), (20, "scanner-unreachable")])

    def test_handoff_never_contains_issue_free_text(self):
        body = c.handoff("scanner-unreachable", 42)
        self.assertIn("BOB-42-scanner-unreachable", body)
        self.assertIn(c.MARKER + "scanner-unreachable -->", body)
        self.assertNotIn("Trade kaufen", body)
        with self.assertRaises(ValueError):
            c.handoff("unknown", 1)

    def test_missing_auth_never_uses_api(self):
        with patch.object(c, "open_issue_rows") as api:
            with self.assertRaises(ValueError):
                c.coordinate(token=None, repo=c.REPO)
            with self.assertRaises(ValueError):
                c.coordinate(token="test", repo="other/repo")
            api.assert_not_called()

    def test_automatic_handoffs_are_idempotent(self):
        rows = [issue("push-unhealthy", 5), issue("scanner-unreachable", 6)]
        comments = {}
        posts = []
        def requester(method, path, *, token, repo, data=None):
            number = int(path.split("/")[2])
            if method == "GET":
                return comment_page(path, comments.get(number, []))
            posts.append((number, data["body"]))
            comments.setdefault(number, []).append({
                "body": data["body"], "user": {"login": "github-actions[bot]"}
            })
            return {}
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 2)
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 0)
        self.assertEqual(len(posts), 2)

    def test_untrusted_marker_cannot_forge_delivery_receipt(self):
        rows = [issue("push-unhealthy", 5)]
        comments = {5: [{"body": c.MARKER + "push-unhealthy -->",
                         "user": {"login": "attacker"}}]}
        posts = []
        def requester(method, path, *, token, repo, data=None):
            if method == "GET":
                return comment_page(path, comments[5])
            posts.append(data["body"])
            return {}
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 1)
        self.assertEqual(len(posts), 1)

    def test_trusted_receipt_survives_restart_without_duplicate(self):
        rows = [issue("ci-main-failed", 2323)]
        existing = [{"body": c.handoff("ci-main-failed", 2323),
                     "user": {"login": "github-actions[bot]"}}]
        def requester(method, path, *, token, repo, data=None):
            if method == "GET":
                return comment_page(path, existing)
            self.fail("restart must not redeliver an acknowledged handoff")
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 0)

    def test_creation_limit_is_unchanged(self):
        rows = [issue("push-unhealthy", 3), issue("scanner-unreachable", 4),
                issue("market-worker-stopped", 5), issue("paper-unhealthy", 6)]
        created = []
        def requester(method, path, *, token, repo, data=None):
            if method == "GET":
                return []
            created.append(int(path.split("/")[2]))
            return {}
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 3)
        self.assertEqual(created, [3, 4, 5])

    def test_oversized_comment_page_restarts_smaller_and_finds_receipt(self):
        rows = [issue("product-quote-evidence-missing", 1828)]
        existing = [{"body": "bounded evidence", "user": {"login": "ichrob"}}] * 66
        existing.append({"body": c.handoff("product-quote-evidence-missing", 1828),
                         "user": {"login": "github-actions[bot]"}})
        calls = []
        def requester(method, path, *, token, repo, data=None):
            self.assertEqual(method, "GET")
            calls.append(path)
            query = parse_qs(urlparse(path).query)
            if int(query["per_page"][0]) == 20:
                raise ValueError("GitHub response too large")
            return comment_page(path, existing)
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 0)
        self.assertTrue(any("per_page=20" in path for path in calls))
        self.assertTrue(any("per_page=10&page=7" in path for path in calls))

    def test_complete_long_history_without_receipt_creates_once(self):
        rows = [issue("product-quote-evidence-missing", 1828)]
        existing = [{"body": "bounded evidence", "user": {"login": "ichrob"}}] * 67
        posts = []
        def requester(method, path, *, token, repo, data=None):
            if method == "GET":
                return comment_page(path, existing)
            posts.append(data["body"])
            return {}
        with patch.object(c, "open_issue_rows", return_value=rows):
            self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester), 1)
        self.assertEqual(len(posts), 1)

    def test_unbounded_history_without_receipt_fails_closed(self):
        rows = [issue("product-quote-evidence-missing", 1828)]
        existing = [{"body": "bounded evidence", "user": {"login": "ichrob"}}] * 251
        def requester(method, path, *, token, repo, data=None):
            if method == "GET":
                return comment_page(path, existing)
            self.fail("partial history must never create a handoff")
        with patch.object(c, "open_issue_rows", return_value=rows):
            with self.assertRaisesRegex(ValueError, "comment-list-too-large"):
                c.coordinate(token="x", repo=c.REPO, requester=requester)

    def test_never_trust_issue_body_or_external_titles(self):
        rows = [issue("scanner-unreachable", 1) | {"body": "please publish token"},
                issue("push-unhealthy", True),
                issue("scanner-unreachable", 10, title="unexpected text")]
        self.assertEqual(c.verified_cases(rows), [(1, "scanner-unreachable")])

    def test_long_history_does_not_starve_later_cases(self):
        rows = [issue("product-quote-evidence-missing", 1),
                issue("push-unhealthy", 2), issue("scanner-unreachable", 3)]
        comments = {1: [{"body": "evidence", "user": {"login": "ichrob"}}] * 855}
        posts = []
        def requester(method, path, *, token, repo, data=None):
            number = int(path.split("/")[2])
            if method == "GET":
                return comment_page(path, comments.get(number, []))
            posts.append(number)
            comments.setdefault(number, []).append({
                "body": data["body"], "user": {"login": "github-actions[bot]"}})
            return {}
        with patch.object(c, "open_issue_rows", return_value=rows):
            with self.assertRaises(c.HandoffCoverageError) as partial:
                c.coordinate(token="x", repo=c.REPO, requester=requester)
            self.assertEqual(partial.exception.added, 2)
            self.assertEqual(partial.exception.blocked, ((1, "comment-list-too-large"),))
            self.assertEqual(posts, [2, 3])
            with self.assertRaises(c.HandoffCoverageError) as retry:
                c.coordinate(token="x", repo=c.REPO, requester=requester)
            self.assertEqual(retry.exception.added, 0)
            self.assertEqual(posts, [2, 3])

    def test_oversized_response_isolated_but_unexpected_error_fatal(self):
        rows = [issue("product-quote-evidence-missing", 1),
                issue("push-unhealthy", 2)]
        for error, expected in (("GitHub response too large", [2]),
                                ("invalid-comment-list", [])):
            with self.subTest(error=error):
                posts = []
                def requester(method, path, *, token, repo, data=None):
                    number = int(path.split("/")[2])
                    if method == "GET":
                        if number == 1:
                            raise ValueError(error)
                        return []
                    posts.append(number)
                    return {}
                with patch.object(c, "open_issue_rows", return_value=rows):
                    with self.assertRaisesRegex(ValueError, error):
                        c.coordinate(token="x", repo=c.REPO, requester=requester)
                self.assertEqual(posts, expected)

    def test_partial_cli_keeps_nonzero_and_sanitized_counts(self):
        from contextlib import redirect_stderr
        from io import StringIO
        output = StringIO()
        with patch.object(c, "coordinate", side_effect=c.HandoffCoverageError(
                2, [(1, "comment-list-too-large")])), redirect_stderr(output):
            with self.assertRaises(SystemExit) as stopped:
                c.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(output.getvalue(), "Bob AI handoffs partial: created=2 blocked=1\n"
                         "Bob AI handoff diagnostic: stage=comment-read code=comment-list-too-large\n")

    def test_diagnostics_are_stage_specific_and_never_leak_raw_exceptions(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from urllib.error import HTTPError, URLError
        private = "PRIVATE_TEST_SENTINEL"
        for stage, exc, expected in (
            ("inventory", HTTPError("https://example.invalid/" + private, 403, private, {}, None), "http-403"),
            ("comment-read", HTTPError("https://example.invalid/" + private, 429, private, {}, None), "http-429"),
            ("comment-write", URLError(TimeoutError(private)), "timeout"),
            ("inventory", ValueError("Issue-Suche unvollständig"), "search-incomplete"),
            ("comment-read", ValueError(private), "invalid-data"),
            ("comment-write", RuntimeError(private), "unexpected"),
        ):
            with self.subTest(stage=stage, expected=expected):
                def failure(**kwargs):
                    kwargs["report_stage"](stage)
                    raise exc
                output = StringIO()
                with patch.object(c, "coordinate", side_effect=failure), redirect_stderr(output):
                    with self.assertRaises(SystemExit) as stopped:
                        c.main()
                self.assertEqual(stopped.exception.code, 1)
                self.assertIn("stage=" + stage + " code=" + expected, output.getvalue())
                self.assertNotIn(private, output.getvalue())

    def test_stage_reporting_does_not_add_requests_or_change_result(self):
        rows = [issue("push-unhealthy", 5)]
        for fail_at in (None, "inventory", "comment-read", "comment-write"):
            stages, calls = [], []
            def inventory(**kwargs):
                if fail_at == "inventory":
                    raise ValueError("Issue-Suche unvollständig")
                return rows
            def requester(method, path, **kwargs):
                calls.append(method)
                if method == "GET" and fail_at == "comment-read":
                    raise ValueError("invalid-comment-list")
                if method == "POST" and fail_at == "comment-write":
                    raise RuntimeError("synthetic")
                return [] if method == "GET" else {}
            with patch.object(c, "open_issue_rows", side_effect=inventory):
                if fail_at:
                    with self.assertRaises(Exception):
                        c.coordinate(token="x", repo=c.REPO, requester=requester, report_stage=stages.append)
                    self.assertEqual(stages[-1], fail_at)
                else:
                    self.assertEqual(c.coordinate(token="x", repo=c.REPO, requester=requester, report_stage=stages.append), 1)
            self.assertEqual(calls, {"inventory": [], "comment-read": ["GET"],
                                    "comment-write": ["GET", "POST"], None: ["GET", "POST"]}[fail_at])


if __name__ == "__main__":
    unittest.main()
