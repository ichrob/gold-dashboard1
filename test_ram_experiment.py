import unittest
from ram_experiment import CONTEXT, EVIDENCE, PHASES, evaluate


def trial(start):
    result = dict(job="historical-repair", **dict.fromkeys(EVIDENCE, True))
    for i, phase in enumerate(PHASES):
        rows = [[start + (30*i + j)*60, (80, 59, 83)[i], 100] for j in range(30)]
        result[phase] = dict(minutes=rows, **dict.fromkeys(CONTEXT, "verified"))
    return result


class ExperimentTests(unittest.TestCase):
    def test_independent_reversals(self):
        r = evaluate([trial(0), trial(5400)])
        self.assertTrue(r["verdict"].startswith("repeatable-association"))
        self.assertEqual(r["accepted"][0]["windows"]["paused"]["in_target"], 30)

    def test_overlap_gap_context_and_missing_evidence(self):
        for change in (lambda t: t.update(job_stopped=False),
                       lambda t: t["returned"].update(instance="unknown"),
                       lambda t: t["paused"]["minutes"].pop(2),
                       lambda t: t["paused"].update(cpu_band="different")):
            t = trial(5400)
            change(t)
            self.assertEqual(evaluate([trial(0), t])["verdict"], "insufficient-evidence")
        self.assertEqual(evaluate([trial(0), trial(0)])["verdict"], "insufficient-evidence")

    def test_failed_reversal_and_singleton(self):
        t = trial(5400)
        for row in t["returned"]["minutes"]:
            row[1] = 59
        self.assertTrue(evaluate([trial(0), t])["verdict"].startswith("consistent-reversible"))
        self.assertEqual(evaluate([t])["verdict"], "insufficient-evidence")
