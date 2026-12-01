"""Offline source packaging and response evidence regressions."""
import io
import unittest
import zipfile
from pathlib import Path

import paper_offload_worker_package as package
import paper_offload_worker_probe as probe


class PackageTests(unittest.TestCase):
    def test_package_has_only_explicit_synthetic_sources(self):
        root = Path(__file__).resolve().parent
        raw, manifest = package.build(root)
        self.assertEqual(package.build(root), (raw, manifest))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(set(z.namelist()), set(manifest) | {"source-manifest.json"})
            self.assertEqual(set(manifest), {"src/" + f for f in package.SOURCE_FILES}
                             | {"wrangler.json", "pyproject.toml"})
            for filename, digest in manifest.items():
                self.assertEqual(package.sha(z.read(filename)), digest)
        self.assertFalse(package.CONFIG["workers_dev"])
        self.assertFalse(package.CONFIG["preview_urls"])
        self.assertNotIn("routes", package.CONFIG)
        self.assertNotIn("triggers", package.CONFIG)
        self.assertNotIn("bindings", package.CONFIG)

    def test_evidence_gate_rejects_mismatch_unverified_cpu_and_wrong_version(self):
        refs = {path: probe.run_probe(path) for path in package.SCENARIOS}
        samples = [{"requestId": str(i), "scenario": path, "workerVersion": "v1",
                    "httpStatus": 200, "body": body}
                   for i, (path, body) in enumerate(sorted(refs.items()))]
        cpu = {s["requestId"]: {"requestId": s["requestId"],
                                "workerVersion": "v1", "cpuMs": 5}
               for s in samples}
        def check(s=samples, c=cpu):
            return package.compare_responses(refs, s, version="v1",
                                             provider_cpu_by_request=c)
        self.assertTrue(check()["comparisonPassed"])
        self.assertFalse(check()["productionAuthorized"])
        self.assertFalse(check()["planAndQuotaVerified"])
        self.assertIn("provider-cpu-missing", check(c={})["issues"])
        self.assertIn("free-cpu-limit-exceeded", check(c={
            **cpu, "0": {**cpu["0"], "cpuMs": 10.01}})["issues"])
        self.assertIn("scenario-not-observed", check(s=samples[:1])["issues"])
        self.assertIn("missing-or-duplicate-request-id", check(
            s=samples + [samples[0]])["issues"])
        self.assertIn("wrong-scenario-or-version", check(
            s=[{**samples[0], "workerVersion": "v0"}, samples[1]])["issues"])
        self.assertIn("response-mismatch", check(
            s=[{**samples[0], "body": {}}, samples[1]])["issues"])


if __name__ == "__main__":
    unittest.main()
