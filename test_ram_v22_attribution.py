"""Offline regression of the RAM V22 CLI; no database or network access."""
import json
from pathlib import Path
import subprocess
import unittest

MODULE = Path(__file__).resolve().parent / "ops" / "ram-v22-attribution.mjs"
M = 1024 * 1024


class RamV22AttributionTests(unittest.TestCase):
    def run_cli(self, payload=None, *args):
        return subprocess.run(
            ["node", str(MODULE), *args],
            input=json.dumps(payload), text=True, capture_output=True,
            timeout=10, check=True,
        ).stdout

    def test_embedded_synthetic_cases(self):
        self.assertIn("13 synthetic checks passed", self.run_cli(None, "--self-test"))

    def test_matched_window_selector(self):
        module = MODULE.with_name("ram-v22-match-windows.mjs")
        result = subprocess.run(
            ["node", str(module), "--self-test"], text=True,
            capture_output=True, timeout=10, check=True)
        self.assertIn("8 matched-window checks passed", result.stdout)

    def test_control_overlapping_an_observed_job_is_rejected(self):
        def window(start, status):
            return dict(instance="db", revision="r1", market_band="open",
                        time_band="day", cpu_band="low", connection_band="low",
                        concurrent_jobs="none", metric_definition="provider-total",
                        source="fixture", coverageComplete=True, eventStatus=status,
                        before=[[start + 60*i, 55, 100] for i in range(3)],
                        after=[[start + 60*i, 65, 100] for i in range(3, 6)])

        payload = dict(hypothesis="job", direction="increase", windows=[
            window(0, "observed"), window(600, "absent"), window(600, "observed")])
        module = MODULE.with_name("ram-v22-match-windows.mjs")
        result = subprocess.run(["node", str(module)], input=json.dumps(payload),
                                text=True, capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(result.stdout)["pairs"], [])

    def test_baseline_is_not_the_rebound(self):
        def snap(t, file_mib):
            return dict(timestamp=t, instance="test-db", epoch="test-boot",
                        coTimed=True, limit=256*M, anon=110*M,
                        file=file_mib*M, shmem=20*M, kernel=10*M,
                        usage=(120+file_mib)*M)
        evidence = dict(id="fixture", coverageComplete=True, source="isolated-cgroup",
                        instance="test-db", epoch="test-boot", start=1, end=3,
                        maxGapSeconds=1)
        payload = dict(source="isolated-cgroup", definition="cgroup-v2-memory.current",
                       episodeEvidence=evidence,
                       samples=[snap(1, 100), snap(2, 40), snap(3, 100)])
        report = json.loads(self.run_cli(payload))
        self.assertEqual(report["component"], "fileCache")
        self.assertEqual(report["baseline"]["componentsBytes"]["anon"], 110*M)
        self.assertEqual(report["baseline"]["componentsBytes"]["fileCache"], 80*M)
        self.assertEqual(report["baseline"]["residualBytes"], 0)
        self.assertEqual(report["rebound"]["totalBytes"], 60*M)
        self.assertFalse(report["causalProof"])

        payload["samples"] = [snap(1, 100), snap(86401, 40), snap(604801, 100)]
        for attestation in [None, evidence, dict(evidence, end=604801)]:
            with self.subTest(attestation=attestation):
                unverified = json.loads(self.run_cli(dict(payload, episodeEvidence=attestation)))
                self.assertEqual(unverified["status"], "event-unverified")
                self.assertEqual(unverified["gapsSeconds"], [86400, 518400])
                self.assertEqual(len(unverified["snapshots"]), 3)
                self.assertNotIn("component", unverified)
        evidence.update(end=604801, maxGapSeconds=518400)
        verified = json.loads(self.run_cli(payload))
        self.assertEqual(verified["component"], "fileCache")
        self.assertEqual(verified["episodeEvidenceId"], evidence["id"])

    def test_render_total_only_is_not_physical_evidence(self):
        report = json.loads(self.run_cli(dict(
            source="render-provider", definition="provider-total-unspecified",
            samples=[{"usage": 220*M}, {"usage": 136*M}, {"usage": 198*M}])))
        self.assertEqual(report["status"], "unknown")
        self.assertFalse(report["productionChanges"])


if __name__ == "__main__":
    unittest.main()
