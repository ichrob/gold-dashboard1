"""Regression checks for marker ordering and bounded, read-only diagnostics."""
import contextlib
import unittest

from paper_family_marker import Capture, MAX_BATCHES


class FamilyMarkerTests(unittest.TestCase):
    def setUp(self):
        self.clock = 1000.125
        self.monotone = 10.
        self.lines = []
        self.capture = Capture(1100, "a"*40, wall=lambda: self.clock,
                               mono=lambda: self.monotone,
                               emit=lambda line, **kw: self.lines.append(line))

    @staticmethod
    def fields(line):
        return dict(token.split("=", 1) for token in line.split()[1:])

    def rows(self):
        return [self.fields(line) for line in self.lines
                if line.startswith("BOB_PAPER_FAMILY_V1 ")]

    @contextlib.contextmanager
    def db(self, fail=False):
        yield
        self.lines.append("DB rollback" if fail else "DB committed")
        if fail:
            raise RuntimeError("commit failed")

    def test_two_families_one_batch_after_outer_commit(self):
        with self.capture.batch() as b, self.db():
            with b.family("independent-intraday"):
                self.clock += .037
                self.monotone += .037
            with b.family("confirmed-scenario"):
                pass
            self.assertNotIn("outer-commit-confirmed", " ".join(self.lines))
        r = self.rows()
        self.assertEqual([x["phase"] for x in r],
                         ["begin","tick-returned","begin","tick-returned",
                          "outer-commit-confirmed","outer-commit-confirmed"])
        self.assertEqual(len({x["batch"] for x in r}), 1)
        self.assertEqual(len({x["run"] for x in r}), 2)
        self.assertEqual(r[0]["at_ms"], "1000125")
        self.assertEqual(r[1]["run"], r[0]["run"])
        self.assertEqual(r[4]["run"], r[0]["run"])
        self.assertTrue(self.lines[4] == "DB committed")
        self.assertTrue(all(x["session"]=="unknown" and x["revision"]=="a"*40 for x in r))

    def test_inner_success_outer_failure(self):
        with self.assertRaisesRegex(RuntimeError, "commit failed"):
            with self.capture.batch() as b, self.db(fail=True):
                with b.family("independent-intraday"):
                    pass
        self.assertEqual([x["phase"] for x in self.rows()],
                         ["begin","tick-returned","rolled-back-or-unknown"])

    def test_failed_family_and_successful_sibling(self):
        with self.capture.batch() as b, self.db():
            with self.assertRaises(ValueError):
                with b.family("independent-intraday"):
                    raise ValueError("bad")
            with b.family("confirmed-scenario"):
                pass
        self.assertEqual([x["phase"] for x in self.rows()],
                         ["begin","rolled-back-or-unknown","begin","tick-returned",
                          "outer-commit-confirmed"])
        self.assertEqual(self.rows()[-1]["family"],"confirmed-scenario")

    def test_unfinished_batch_has_no_commit_and_overlap_has_distinct_ids(self):
        a, b = self.capture.batch(), self.capture.batch()
        with a.family("independent-intraday"):
            pass
        with b:
            with b.family("independent-intraday"):
                pass
        r = self.rows()
        self.assertNotEqual(r[0]["batch"],r[2]["batch"])
        self.assertNotEqual(r[0]["run"],r[2]["run"])
        self.assertFalse(any(x["phase"]=="outer-commit-confirmed" and
                             x["batch"]==r[0]["batch"] for x in r))

    def test_wall_clock_jump_keeps_monotonic_duration(self):
        with self.capture.batch() as b:
            with b.family("independent-intraday"):
                self.clock -= 30
                self.monotone += .5
        r = self.rows()
        self.assertLess(int(r[1]["at_ms"]),int(r[0]["at_ms"]))
        self.assertEqual(r[1]["elapsed_ms"],"500")

    def test_batches_without_a_family_preserve_capture_budget(self):
        for _ in range(MAX_BATCHES):
            with self.capture.batch():
                pass
        with self.capture.batch() as batch:
            with batch.family("confirmed-scenario"):
                pass
        self.assertEqual([row["phase"] for row in self.rows()],
                         ["begin", "tick-returned", "outer-commit-confirmed"])

    def test_cap_and_disabled_windows(self):
        for _ in range(MAX_BATCHES+3):
            with self.capture.batch() as b:
                with b.family("confirmed-scenario"):
                    pass
        self.assertEqual(len(self.rows()),MAX_BATCHES*3)
        for deadline in (None, "invalid", 1000, 2001):
            cap = Capture(deadline, "bad", wall=lambda:1000, emit=self.lines.append)
            with cap.batch() as b:
                self.assertIsNone(b.id)
        self.assertEqual(len(self.rows()),MAX_BATCHES*3)

    def test_expiration_duplicate_family_and_untrusted_revision(self):
        cap = Capture(1001,"not-a-revision",wall=lambda:self.clock,
                      emit=lambda line, **kw: self.lines.append(line))
        with cap.batch() as b:
            with b.family("independent-intraday"):
                pass
            with b.family("independent-intraday"):
                pass
        self.clock=1002
        with cap.batch() as b:
            self.assertIsNone(b.id)
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(self.rows()[0]["revision"],"unknown")

    def test_log_failure_never_changes_transaction_result(self):
        def bad(*args,**kwargs):
            raise OSError("log unavailable")
        cap = Capture(1100,"a"*40,wall=lambda:self.clock,emit=bad)
        with cap.batch() as b, self.db():
            with b.family("independent-intraday"):
                pass
        self.assertEqual(self.lines,["DB committed"])


if __name__ == "__main__":
    unittest.main()
