import unittest
from ram_experiment import CONTEXT, EVIDENCE, PHASES, evaluate


def trial(start):
    result = dict(job="historical-repair", **dict.fromkeys(EVIDENCE, True))
    for i, phase in enumerate(PHASES):
        rows = [[start + (30*i + j)*60, (80, 59, 83)[i], 100] for j in range(30)]
        result[phase] = dict(minutes=rows, **dict.fromkeys(CONTEXT, "verified"))
    return result


class ExperimentTests(unittest.TestCase):
    def test_low_band_uses_interpolated_tenth_percentile(self):
        from ram_experiment import window_summary
        rows = [[i * 60, i, 100] for i in range(30)]
        self.assertAlmostEqual(window_summary(rows)["p10"], 2.9)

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


class RenderJoinTests(unittest.TestCase):
    def test_exact_join_preserves_zero_reports_gap(self):
        from ram_experiment import render_minutes
        def series(name, value):
            return {"type": name, "data": [{"values": [
                {"timestamp": "1970-01-01T00:00:00Z", "value": value}]}]}
        metrics = [series(k, v) for k, v in
                   (("memory_usage", 2), ("memory_limit", 1), ("cpu_usage", 0),
                    ("active_connections", 0))]
        result = render_minutes({"metrics": metrics}, 0, 120)
        self.assertEqual(result["minutes"], [[0, 2, 1, 0, 0]])
        self.assertEqual(result["missing_minutes"], [60])
        for bad in (metrics + metrics[:1], [series("active_connections", 1.5)],
                    [series("memory_limit", 0)], [series("cpu_usage", None)]):
            with self.assertRaises(ValueError):
                render_minutes({"metrics": bad}, 0, 60)
