"""One bounded diagnostic on the existing PR CI runner; never a scheduled job.

The target is the isolated synthetic-only Worker, with no bindings or account
data. Outside the explicitly bounded investigation window this test is skipped.
Remove this transient test after collecting the provider result.
"""
from datetime import datetime, timezone
import json
import os
import unittest
from urllib.request import Request, build_opener, HTTPRedirectHandler

import paper_offload_worker_probe as probe

URL = "https://039d3e65-bob-paper-synthetic-probe.robsimon.workers.dev"
DEADLINE = datetime(2026, 11, 30, 11, 55, tzinfo=timezone.utc)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OneTimeWorkerHTTPS(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
                         and os.environ.get("GITHUB_HEAD_REF") ==
                         "bob/paper-offload-entry-opportunity-pilot-2310"
                         and datetime.now(timezone.utc) < DEADLINE,
                         "bounded external diagnostic only")
    def test_real_provider_https(self):
        opener = build_opener(NoRedirect())
        for path in ("/probe/winter", "/probe/summer"):
            with self.subTest(path=path):
                req = Request(URL + path, headers={"Accept": "application/json",
                              "User-Agent": "Bob-synthetic-ci-probe/1"})
                with opener.open(req, timeout=10) as response:
                    raw = response.read(16385)
                    self.assertLessEqual(len(raw), 16384)
                    self.assertEqual(response.status, 200)
                    actual = json.loads(raw)
                    self.assertEqual(actual, probe.run_probe(path))
                    print("BOB_PAPER_HTTP_PROOF", path, "status=200",
                          "cf-ray=" + response.headers.get("cf-ray", "missing"),
                          "nextStateDigest=" + actual["nextStateDigest"],
                          "providerCpuVerified=false")


if __name__ == "__main__":
    unittest.main()
