import copy
import unittest
from review_coverage import plan, digest

H, B = "a" * 40, "b" * 40
REPO = {"full_name": "ichrob/gold-dashboard1"}


def fixture():
    patch = "@@ -1 +1,2 @@\n-old\n+new\n+extra"
    pr = {"state": "open", "draft": False, "head": {"sha": H, "repo": REPO},
          "base": {"sha": B, "repo": REPO, "ref": "main"},
          "changed_files": 1, "additions": 2, "deletions": 1}
    files = [{"filename": "test.py", "status": "modified", "patch": patch,
              "additions": 2, "deletions": 1}]
    return copy.deepcopy(pr), files


class Coverage(unittest.TestCase):
    def test_lossless_split(self):
        p, f = fixture()
        r = plan(p, f, H, B, chunk_limit=20)
        self.assertGreater(len(r["parts"]), 1)
        self.assertEqual("".join(x["text"] for x in r["parts"]), f[0]["patch"])
        self.assertTrue(all(digest(x["text"]) == x["sha256"] for x in r["parts"]))
        self.assertFalse(r["approval"])

    def test_no_silent_skip(self):
        for key, value in [("patch", None), ("patch", "@@ -1 +1,2 @@\n-old\n+new"),
                           ("filename", "../test.py"), ("status", "renamed"),
                           ("patch", "@@ -1 +1,2 @@\n-old\n+new\n+password: x"),
                           ("additions", 3)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                p, f = fixture()
                f[0][key] = value
                plan(p, f, H, B)

    def test_inventory_and_totals(self):
        for key, value in [("changed_files", 2), ("additions", 4), ("deletions", 0)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                p, f = fixture()
                p[key] = value
                plan(p, f, H, B)

    def test_stale_head_or_base(self):
        for head, base in [("c"*40, B), (H, "c"*40)]:
            p, f = fixture()
            with self.assertRaises(ValueError):
                plan(p, f, head, base)

    def test_budget_exhaustion(self):
        p, f = fixture()
        with self.assertRaises(ValueError):
            plan(p, f, H, B, chunk_limit=20, max_chunks=1)

    def test_duplicate_path(self):
        p, f = fixture()
        p["changed_files"] = 2
        with self.assertRaises(ValueError):
            plan(p, f + f, H, B)


if __name__ == "__main__":
    unittest.main()
