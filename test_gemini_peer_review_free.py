"""Offline safety checks; never require a Google API key or send a network call."""
import json
import os
from pathlib import Path
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import gemini_peer_review_free as g


class GeminiReviewSafetyTests(unittest.TestCase):
    def test_opt_in_disabled_by_default(self):
        # Fixed clock avoids failing all of Bob CI when the model cutoff arrives.
        with patch.object(g, "datetime") as clock:
            clock.now.return_value.date.return_value = date(2026, 11, 9)
            with patch.dict(os.environ, {}, clear=True):
                self.assertFalse(g.enabled())
            with patch.dict(os.environ, {
                "BOB_GEMINI_FREE_ONLY": "confirmed-unbilled-free-project"
            }, clear=True):
                self.assertTrue(g.enabled())
            with patch.dict(os.environ, {
                "BOB_GEMINI_AUTO_REVIEW_ENABLED": "1"
            }, clear=True):
                self.assertFalse(g.enabled())
            with patch.dict(os.environ, {
                "BOB_GEMINI_FREE_ONLY": "confirmed-unbilled-free-project",
                "BOB_GEMINI_AUTO_REVIEW_ENABLED": "1",
            }, clear=True):
                self.assertTrue(g.enabled())
            with patch.dict(os.environ, {
                "BOB_GEMINI_FREE_ONLY": "confirmed-unbilled-free-project",
                "BOB_GEMINI_AUTO_REVIEW_ENABLED": "0",
            }, clear=True):
                self.assertFalse(g.enabled())

    def _owner_pr(self):
        return {"state": "open", "draft": False,
                "user": {"login": "ichrob"},
                "base": {"repo": {"full_name": "ichrob/gold-dashboard1"},
                         "sha": "b" * 40},
                "head": {"repo": {"full_name": "ichrob/gold-dashboard1"},
                         "sha": "a" * 40},
                "changed_files": 1, "comments": 0}

    def test_default_review_for_owner_pr_without_repair_marker(self):
        pr = self._owner_pr()
        self.assertEqual(
            g.reviewed_pr_sha(pr, mode="automatic", head_sha="a" * 40),
            "a" * 40)
        # A same-repo Gemini proposal opened by GitHub Actions is also reviewable.
        pr["user"]["login"] = "github-actions[bot]"
        self.assertEqual(g.reviewed_pr_sha(pr, mode="manual"), "a" * 40)

    def test_no_review_for_fork_stranger_draft_or_stale_ci(self):
        pr = self._owner_pr()
        cases = [
            {**pr, "user": {"login": "unknown"}},
            {**pr, "draft": True},
            {**pr, "head": {"repo": {"full_name": "other/fork"},
                             "sha": "a" * 40}},
            {**pr, "base": {"repo": {"full_name": "other/fork"}}},
        ]
        for bad in cases:
            with self.subTest(case=bad), self.assertRaises(ValueError):
                g.reviewed_pr_sha(bad, mode="automatic", head_sha="a" * 40)
        with self.assertRaisesRegex(ValueError, "draft-or-stale-ci"):
            g.reviewed_pr_sha(pr, mode="automatic", head_sha="b" * 40)
        with self.assertRaisesRegex(ValueError, "review-mode-denied"):
            g.reviewed_pr_sha(pr, mode="something-else")

    def test_draft_run_skips_without_provider_or_publication(self):
        pr = {**self._owner_pr(), "draft": True}
        with patch.dict(os.environ, {"GITHUB_TOKEN": "test-token", "GEMINI_API_KEY": "test-key",
                                    "BOB_PR_NUMBER": "1618"}, clear=True), \
             patch.object(g, "enabled", return_value=True), \
             patch.object(g, "request_json", return_value=pr) as request, \
             patch.object(g, "gemini_request") as provider:
            g.run()
        request.assert_called_once_with("https://api.github.com/repos/ichrob/gold-dashboard1/pulls/1618", "test-token")
        provider.assert_not_called()

    def test_automatic_run_skips_closed_pr_before_diff_or_provider(self):
        pr = {**self._owner_pr(), "state": "closed"}
        env = {"GITHUB_TOKEN": "github-token",
               "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "1780",
               "BOB_GEMINI_MODE": "automatic",
               "BOB_CI_HEAD_SHA": "a" * 40}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(g, "enabled", return_value=True), \
             patch.object(g, "request_json", return_value=pr) as request, \
             patch.object(g, "safe_files_with_count") as safe, \
             patch.object(g, "gemini_request") as provider, \
             patch("builtins.print") as output:
            g.run()
        request.assert_called_once_with(
            "https://api.github.com/repos/ichrob/gold-dashboard1/pulls/1780",
            "github-token")
        safe.assert_not_called()
        provider.assert_not_called()
        output.assert_called_once_with(
            "Gemini review skipped: pull request closed after CI.")

    def test_manual_closed_pr_remains_denied(self):
        pr = {**self._owner_pr(), "state": "closed"}
        with self.assertRaisesRegex(ValueError, "review-not-authorized"):
            g.reviewed_pr_sha(pr, mode="manual")

    def test_automatic_superseded_ci_skips_before_any_review_work(self):
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "2602", "BOB_GEMINI_MODE": "automatic",
               "BOB_CI_HEAD_SHA": "c" * 40}
        with (patch.dict(os.environ, env, clear=True),
              patch.object(g, "enabled", return_value=True),
              patch.object(g, "request_json", return_value=self._owner_pr()) as api,
              patch.object(g, "read_comment_history") as history,
              patch.object(g, "read_public_files") as files,
              patch.object(g, "gemini_request") as provider,
              patch("builtins.print") as output):
            g.run()
        api.assert_called_once_with(
            "https://api.github.com/repos/ichrob/gold-dashboard1/pulls/2602", "test")
        history.assert_not_called()
        files.assert_not_called()
        provider.assert_not_called()
        output.assert_called_once_with(
            "Gemini review skipped: CI belongs to a superseded PR head.")

    def test_unknown_ci_identity_and_unauthorized_pr_still_fail(self):
        pr = self._owner_pr()
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "2602", "BOB_GEMINI_MODE": "automatic"}
        cases = [(pr, sha) for sha in (None, "", "c" * 39, "g" * 40)]
        cases.extend((bad, "c" * 40) for bad in (
            {**pr, "user": {"login": "stranger"}},
            {**pr, "head": {"repo": {"full_name": "other/fork"}, "sha": "a" * 40}},
            {**pr, "head": {**pr["head"], "sha": None}},
            {**pr, "head": {**pr["head"], "sha": "a" * 39}},
            {**pr, "base": {**pr["base"], "sha": None}},
            {**pr, "comments": None},
            {**pr, "comments": True},
            {**pr, "comments": 1001},
            {**pr, "changed_files": None},
            {**pr, "changed_files": True},
            {**pr, "changed_files": 51},
        ))
        for current, ci_sha in cases:
            settings = dict(env)
            if ci_sha is not None:
                settings["BOB_CI_HEAD_SHA"] = ci_sha
            with (self.subTest(pr=current, ci_sha=ci_sha),
                  patch.dict(os.environ, settings, clear=True),
                  patch.object(g, "enabled", return_value=True),
                  patch.object(g, "request_json", return_value=current) as api,
                  patch.object(g, "gemini_request") as provider,
                  patch("builtins.print") as output):
                with self.assertRaises(ValueError):
                    g.run()
            self.assertEqual(api.call_count, 1)
            provider.assert_not_called()
            output.assert_not_called()

    def test_manual_review_uses_current_head_without_automatic_skip(self):
        pr = self._owner_pr()
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "2602", "BOB_GEMINI_MODE": "manual",
               "BOB_CI_HEAD_SHA": "c" * 40}
        files = [{"filename": "ok.py", "patch": "@@ -1 +1 @@\n+safe"}]
        with (patch.dict(os.environ, env, clear=True),
              patch.object(g, "enabled", return_value=True),
              patch.object(g, "request_json", return_value=pr) as api,
              patch.object(g, "read_comment_history", return_value=[]),
              patch.object(g, "read_public_files", return_value=files),
              patch.object(g, "gemini_request", return_value="Test") as provider):
            g.run()
        provider.assert_called_once()
        self.assertEqual(api.call_args.args[2], "POST")
        self.assertTrue(api.call_args.args[3]["body"].startswith(g.MARKER + "a" * 40 + ";"))

    def test_missing_bounds_and_later_head_changes_still_fail(self):
        pr = self._owner_pr()
        files = [{"filename": "ok.py", "patch": "@@ -1 +1 @@\n+safe"}]
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "2602", "BOB_CI_HEAD_SHA": "a" * 40}
        cases = (
            ({**pr, "comments": None}, [], "review-history-incomplete"),
            ({**pr, "changed_files": None}, [], "unbounded-changes"),
            ({**pr, "changed_files": 51}, [], "unbounded-changes"),
            (pr, [[], files, {**pr, "head": {**pr["head"], "sha": "c" * 40}}], None),
        )
        for mode in ("automatic", "manual"):
            for current, responses, error in cases:
                # Bound checks use the real paginated readers. A later PR
                # change is rejected before the model, never treated as the
                # initial superseded-trigger skip above.
                replies = [current] + (responses or [[]])
                with (self.subTest(mode=mode, error=error),
                      patch.dict(os.environ, {**env, "BOB_GEMINI_MODE": mode}, clear=True),
                      patch.object(g, "enabled", return_value=True),
                      patch.object(g, "request_json", side_effect=replies) as api,
                      patch.object(g, "gemini_request") as provider,
                      patch("builtins.print") as output):
                    expected = error or ("draft-or-stale-ci" if mode == "automatic"
                                         else "pr-revision-changed")
                    with self.assertRaisesRegex(ValueError, expected):
                        g.run()
                provider.assert_not_called()
                output.assert_not_called()
                self.assertTrue(all(len(call.args) == 2 for call in api.call_args_list))

    def test_owner_default_allow_and_explicit_revocation(self):
        self.assertTrue(g.owner_allows_review([]))
        comments = [
            {"id": 1, "user": {"login": "ichrob"},
             "body": "/bob-peer-review-off"},
            {"id": 2, "user": {"login": "external"},
             "body": "/bob-peer-review-on"},
            {"id": 3, "user": {"login": "github-actions[bot]"},
             "body": "/bob-peer-review-on"},
            {"id": 4, "user": {"login": "ichrob"},
             "body": "/bob-peer-review-on more text"},
        ]
        self.assertFalse(g.owner_allows_review(comments))
        comments.append({"id": 5, "user": {"login": "ichrob"},
                         "body": "/bob-peer-review-on"})
        self.assertTrue(g.owner_allows_review(comments))
        comments.append({"id": 6, "user": {"login": "ichrob"},
                         "body": "/bob-peer-review-off"})
        self.assertFalse(g.owner_allows_review(list(reversed(comments))))
        with self.assertRaisesRegex(ValueError, "review-history-incomplete"):
            g.owner_allows_review([{}] * 1001)
        with self.assertRaisesRegex(ValueError, "review-history-incomplete"):
            g.owner_allows_review([{"user": {"login": "ichrob"},
                                    "body": "/bob-peer-review-off"}])

    def test_owner_veto_stops_api_call_even_when_review_enabled(self):
        pr = self._owner_pr()
        comments = [{"id": 123, "user": {"login": "ichrob"},
                     "body": "/bob-peer-review-off"}]
        env = {"GITHUB_TOKEN": "github-token",
               "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "1563",
               "BOB_GEMINI_MODE": "automatic",
               "BOB_CI_HEAD_SHA": "a" * 40}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(g, "enabled", return_value=True), \
             patch.object(g, "request_json", return_value=pr) as api, \
             patch.object(g, "read_comment_history", return_value=comments), \
             patch.object(g, "gemini_request") as model:
            g.run()
            model.assert_not_called()
            self.assertEqual(api.call_count, 1)

    def test_revocation_during_model_call_blocks_publication(self):
        pr = self._owner_pr()
        off = [{"id": 124, "user": {"login": "ichrob"},
                "body": "/bob-peer-review-off"}]
        env = {"GITHUB_TOKEN": "github-token",
               "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "1563",
               "BOB_GEMINI_MODE": "automatic",
               "BOB_CI_HEAD_SHA": "a" * 40}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(g, "enabled", return_value=True), \
             patch.object(g, "request_json", return_value=pr) as api, \
             patch.object(g, "read_comment_history", side_effect=[[], off]), \
             patch.object(g, "read_public_files", return_value=[]) as files, \
             patch.object(g, "safe_files_with_count", return_value=("FILE: example.py\n@@ -1 +1 @@", 1)) as safe, \
             patch.object(g, "gemini_request", return_value="Kein Fehler.") as model:
            g.run()
            safe.assert_called_once()
            files.assert_called_once()
            model.assert_called_once()
            self.assertEqual(api.call_count, 3)
            self.assertFalse(any(call.args[0].endswith("/comments")
                                 for call in api.call_args_list))

    def test_changes_during_final_history_read_block_publication(self):
        pr = self._owner_pr()
        files = [{"filename": "ok.py", "patch": "@@ -1 +1 @@\n+safe"}]
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a"*40,
               "BOB_PR_NUMBER": "1", "BOB_CI_HEAD_SHA": "a"*40}
        for final, error in (
            ({**pr, "comments": 1}, "review-history-incomplete"),
            ({**pr, "base": {**pr["base"], "sha": "c"*40}},
             "pr-revision-changed"),
        ):
            with (self.subTest(error=error),
                  patch.dict(os.environ, env, clear=True),
                  patch.object(g, "enabled", return_value=True),
                  patch.object(g, "request_json",
                               side_effect=[pr, pr, pr, final]) as api,
                  patch.object(g, "read_comment_history", return_value=[]),
                  patch.object(g, "read_public_files", return_value=files),
                  patch.object(g, "gemini_request", return_value="Test") as model):
                with self.assertRaisesRegex(ValueError, error):
                    g.run()
                model.assert_called_once()
                self.assertEqual(api.call_count, 4)
                self.assertTrue(all(len(call.args) == 2
                                    for call in api.call_args_list))

    def test_partial_review_publishes_actual_filtered_file_count(self):
        pr = self._owner_pr()
        pr["changed_files"] = 3
        files = [{"filename": "ok.py", "patch": "@@ -1 +1 @@\n+safe"},
                 {"filename": "empty.py", "patch": " "},
                 {"filename": "diagram.png", "patch": "+private fixture"}]
        env = {"GITHUB_TOKEN": "test", "GEMINI_API_KEY": "a"*40, "BOB_PR_NUMBER": "1",
               "BOB_CI_HEAD_SHA": "a"*40}
        with (patch.dict(os.environ, env, clear=True),
              patch.object(g, "enabled", return_value=True),
              patch.object(g, "request_json", return_value=pr) as api,
              patch.object(g, "read_comment_history", return_value=[]),
              patch.object(g, "read_public_files", return_value=files),
              patch.object(g, "gemini_request", return_value="Test") as model):
            g.run()
        self.assertNotIn("private fixture", model.call_args.args[0])
        body = api.call_args.args[3]["body"]
        self.assertIn("1 von 3", body)
        self.assertNotIn("diagram.png", body)

    def test_kotlin_only_public_pr_has_bounded_safe_patch(self):
        from ai_peer_review import safe_files

        path = ("android_companion/app/src/main/java/ch/bob/"
                "degirocompanion/TradeReadLeasePolicy.kt")
        patch = "@@ -0,0 +1,2 @@\n+internal fun mayRead() = false\n+// local only"
        safe = safe_files([{"filename": path, "patch": patch}])
        self.assertIn("FILE: " + path, safe)
        self.assertIn("mayRead()", safe)
        # Never pass credential-looking or oversized Kotlin changes to a model.
        with self.assertRaisesRegex(ValueError, "no-safe-reviewable-patches"):
            safe_files([{"filename": path,
                         "patch": "@@ -0,0 +1 @@\n+val API_KEY = 'synthetic'"}])
        with self.assertRaisesRegex(ValueError, "no-safe-reviewable-patches"):
            safe_files([{"filename": path, "patch": "x" * 4501}])

    def test_non_reviewable_pr_skips_without_model_or_publication(self):
        env = {"GITHUB_TOKEN": "github-token",
               "GEMINI_API_KEY": "a" * 40,
               "BOB_PR_NUMBER": "1798",
               "BOB_GEMINI_MODE": "automatic",
               "BOB_CI_HEAD_SHA": "a" * 40}
        pr = self._owner_pr()
        private_or_unsupported = [{"filename": "diagram.png",
                                   "patch": "@@ -0,0 +1 @@\n+image"}]
        with (patch.dict(os.environ, env, clear=True),
              patch.object(g, "enabled", return_value=True),
              patch.object(g, "request_json", return_value=pr) as api,
              patch.object(g, "read_comment_history", return_value=[]),
              patch.object(g, "read_public_files",
                           return_value=private_or_unsupported),
              patch.object(g, "gemini_request") as provider,
              patch("builtins.print") as output):
            g.run()
        self.assertEqual(api.call_count, 1)
        provider.assert_not_called()
        output.assert_called_once_with(
            "Gemini review skipped: no bounded public-safe diff.")

    def test_model_sunset_fails_closed(self):
        with patch.dict(os.environ, {
            "BOB_GEMINI_FREE_ONLY": "confirmed-unbilled-free-project",
            "BOB_GEMINI_AUTO_REVIEW_ENABLED": "1",
        }, clear=True), patch.object(g, "datetime") as clock:
            clock.now.return_value.date.return_value = date(2027, 1, 1)
            self.assertFalse(g.enabled())

    def test_request_has_bounded_thinking_and_no_real_network(self):
        reply = {"candidates": [{"content": {"parts": [{"text": "Keine Regression."}]}}]}
        fake_opener = MagicMock()
        fake_opener.open.return_value.__enter__.return_value.read.return_value = (
            json.dumps(reply).encode("utf-8")
        )
        with patch.object(g.urllib.request, "build_opener", return_value=fake_opener):
            answer = g.gemini_request("PUBLIC-DIFF: test case", "x" * 32)
        self.assertEqual(answer, "Keine Regression.")
        request = fake_opener.open.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["generationConfig"]["thinkingConfig"]["thinkingLevel"], "minimal")
        self.assertNotIn("temperature", payload["generationConfig"])
        self.assertIn("gemini-3.5-flash-lite:generateContent", request.full_url)
        self.assertEqual(payload["generationConfig"]["maxOutputTokens"], 1800)

    def test_budget_rejects_incomplete_history(self):
        with self.assertRaises(ValueError):
            g.review_budget([{}] * 1001, "a" * 40)
        with self.assertRaises(ValueError):
            g.review_budget([], "wrong")

    def test_duplicate_same_sha(self):
        sha = "b" * 40
        rows = [{"user": {"login": "github-actions[bot]"},
                 "body": g.MARKER + sha + ";utcday=2026-11-09 -->\nreview"}]
        self.assertIsNone(g.review_budget(rows, sha))

    def test_two_per_day(self):
        day = datetime(2026, 11, 9, tzinfo=timezone.utc)
        rows = [{"user": {"login": "github-actions[bot]"},
                 "body": g.MARKER + (str(i) * 40) + ";utcday=2026-11-09 -->"}
                for i in (1, 2)]
        self.assertIsNone(g.review_budget(rows, "a" * 40, now=day))
        self.assertEqual(g.review_budget(rows[:1], "a" * 40, now=day),
                         "2026-11-09")

    def test_other_bot_comments_do_not_count(self):
        day = datetime(2026, 11, 9, tzinfo=timezone.utc)
        rows = [{"user": {"login": "someone-else"},
                 "body": g.MARKER + "a" * 40 + ";utcday=2026-11-09 -->"}]
        self.assertEqual(g.review_budget(rows, "b" * 40, now=day), "2026-11-09")

    def test_provider_request_refuses_short_key_before_network(self):
        with self.assertRaises(ValueError):
            g.gemini_request("A" * 100, "invalid")
        with self.assertRaises(ValueError):
            g.gemini_request("short", "x" * 50)

    def test_github_pr_timeline_comment_permissions(self):
        workflow = Path(".github/workflows/bob-gemini-free-review.yml").read_text()
        self.assertIn("issues: write", workflow)
        self.assertIn("pull-requests: write", workflow)
        self.assertNotIn("pull-requests: read", workflow)

    def test_no_network_when_unconfigured(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(g, "request_json") as api:
            g.run()
            api.assert_not_called()

    def test_comment_history_is_paginated_projected_and_complete(self):
        unrelated = [{"id": i, "user": {"login": "someone"},
                      "body": "x" * 10000} for i in range(1, 25)]
        owner = {"id": 25, "user": {"login": "ichrob"},
                 "body": g.REVIEW_OFF}
        marker = {"id": 26, "user": {"login": "github-actions[bot]"},
                  "body": g.MARKER + "a" * 40
                  + ";utcday=2026-12-07 -->\n" + "y" * 10000}
        with patch.object(g, "request_json",
                          side_effect=[unrelated + [owner], [marker]]) as api:
            rows = g.read_comment_history(
                "https://api.github.com/repos/ichrob/gold-dashboard1",
                "2437", "token", 26)
        self.assertEqual(len(rows), 26)
        self.assertEqual(rows[0]["body"], "")
        self.assertEqual(rows[24]["body"], g.REVIEW_OFF)
        self.assertLessEqual(len(rows[25]["body"]), 125)
        self.assertEqual(api.call_count, 2)
        for call in api.call_args_list:
            self.assertEqual(call.kwargs["max_response_bytes"],
                             g.GITHUB_PAGE_BYTES)

    def test_partial_comment_inventory_cannot_authorize_review(self):
        for count in (True, None, -1, 1):
            with self.subTest(count=count), patch.object(g, "request_json", return_value=[]), self.assertRaisesRegex(ValueError, "review-history-incomplete"):
                g.read_comment_history("https://api.github.com/repos/ichrob/gold-dashboard1", "2437", "token", count)

    def test_comment_history_fails_closed_at_bound_or_duplicate(self):
        pages = []
        next_id = 1
        for _ in range(g.MAX_COMMENT_PAGES + 1):
            pages.append([
                {"id": next_id + offset,
                 "user": {"login": "someone"}, "body": ""}
                for offset in range(g.COMMENT_PAGE_SIZE)
            ])
            next_id += g.COMMENT_PAGE_SIZE
        with patch.object(g, "request_json", side_effect=pages), \
             self.assertRaisesRegex(ValueError, "review-history-incomplete"):
            g.read_comment_history("https://api.github.com/repos/ichrob/gold-dashboard1",
                                   "2437", "token", 26)
        first = [{"id": i, "user": {"login": "someone"}, "body": ""}
                 for i in range(1, g.COMMENT_PAGE_SIZE + 1)]
        with patch.object(g, "request_json",
                          side_effect=[first, [first[0]]]), \
             self.assertRaisesRegex(ValueError, "review-history-incomplete"):
            g.read_comment_history("https://api.github.com/repos/ichrob/gold-dashboard1",
                                   "2437", "token", 26)

    def test_public_files_are_paginated_and_bounded(self):
        first = [{"filename": "f%d.py" % i, "patch": "+x"}
                 for i in range(g.FILE_PAGE_SIZE)]
        second = [{"filename": "last.py", "patch": "+y"}]
        with patch.object(g, "request_json",
                          side_effect=[first, second]) as api:
            files = g.read_public_files(
                "https://api.github.com/repos/ichrob/gold-dashboard1",
                "2536", "token", g.FILE_PAGE_SIZE + 1)
        self.assertEqual(len(files), g.FILE_PAGE_SIZE + 1)
        self.assertEqual(api.call_count, 2)
        for call in api.call_args_list:
            self.assertEqual(call.kwargs["max_response_bytes"],
                             g.GITHUB_PAGE_BYTES)

    def test_public_files_require_exact_unique_inventory(self):
        row = {"filename": "same.py", "patch": "+x"}
        with patch.object(g, "request_json", return_value=[row, row]), \
             self.assertRaisesRegex(ValueError, "changed-files-incomplete"):
            g.read_public_files(
                "https://api.github.com/repos/ichrob/gold-dashboard1",
                "2536", "token", 2)
        with patch.object(g, "request_json", return_value=[row]), \
             self.assertRaisesRegex(ValueError, "changed-files-incomplete"):
            g.read_public_files(
                "https://api.github.com/repos/ichrob/gold-dashboard1",
                "2536", "token", 2)
        with self.assertRaisesRegex(ValueError, "unbounded-changes"):
            g.read_public_files(
                "https://api.github.com/repos/ichrob/gold-dashboard1",
                "2536", "token", 51)

    def test_revision_binding_covers_base_head_and_inventory(self):
        original = self._owner_pr()
        g.assert_same_pr_revision(original, dict(original), "a" * 40,
                                  "automatic")
        for changed in (
            {**original, "base": {**original["base"], "sha": "c" * 40}},
            {**original, "head": {**original["head"], "sha": "d" * 40}},
            {**original, "changed_files": 2},
        ):
            with self.subTest(changed=changed), \
                 self.assertRaises(ValueError):
                g.assert_same_pr_revision(original, changed, "a" * 40,
                                          "automatic")


if __name__ == "__main__":
    unittest.main()
