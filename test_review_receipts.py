import copy
import unittest
from review_coverage import plan
from review_receipts import manifest, verify
from test_review_coverage import fixture, H, B


def sample():
    pr, files = fixture()
    c = plan(pr, files, H, B, chunk_limit=20)
    m = manifest(c)
    r = [{"path": p["path"], "part": p["part"], "sha256": p["sha256"],
          "manifest_sha256": m["manifest_sha256"], "head": H, "base": B,
          "status": "complete", "finish_reason": "STOP", "findings": 0}
         for p in m["parts"]]
    return c, r


class Receipts(unittest.TestCase):
    def check(self, c, r):
        return verify(c, r, current_head=H, current_base=B)

    def test_complete_never_approves(self):
        c, r = sample()
        result = self.check(c, r)
        self.assertTrue(result["coverage_complete"])
        self.assertFalse(result["approval"])
        self.assertTrue(result["whole_change_review_required"])

    def test_missing_duplicate_extra(self):
        c, r = sample()
        for x in (r[:-1], r + r[:1], [r[0]] * len(r)):
            with self.assertRaises(ValueError):
                self.check(c, x)

    def test_wrong_bindings(self):
        c, r = sample()
        for k, v in (("sha256", "x"), ("manifest_sha256", "x"), ("base", H), ("head", B)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                x = copy.deepcopy(r)
                x[0][k] = v
                self.check(c, x)

    def test_provider_incomplete(self):
        c, r = sample()
        for k, v in (("status", "error"), ("finish_reason", "MAX_TOKENS"), ("findings", True)):
            with self.subTest(k=k), self.assertRaises(ValueError):
                x = copy.deepcopy(r)
                x[0][k] = v
                self.check(c, x)

    def test_findings_not_lost(self):
        c, r = sample()
        r[0]["findings"] = 2
        self.assertEqual(self.check(c, r)["findings"], 2)
        self.assertFalse(self.check(c, r)["approval"])

    def test_tampered_manifest_and_stale_base(self):
        c, r = sample()
        with self.assertRaises(ValueError):
            verify(c, r, current_head=H, current_base=H)
        c["parts"][0]["text"] += "tampered"
        with self.assertRaises(ValueError):
            self.check(c, r)

    def test_incomplete_plan(self):
        c, r = sample()
        c["parts"].pop()
        with self.assertRaises(ValueError):
            manifest(c)
