import hashlib
import json
import sqlite3
import unittest

from cloudflare_research_extension import (
    CATALOG_SCHEMA, CATALOG_INSERT, CATALOG_GET, catalog_record,
    job_message, candidate_route, ROUTES,
)


class CloudflareResearchTests(unittest.TestCase):
    def record(self, summary, **overrides):
        args = dict(source_verified=True, external_scope_approved=True)
        args.update(overrides)
        return catalog_record("repair-summary", summary, **args)

    def test_catalog_reconstructible_idempotent(self):
        a = self.record({"result": "synthetic", "count": 3})
        b = self.record({"count": 3, "result": "synthetic"})
        self.assertEqual(a, b)
        self.assertEqual(hashlib.sha256(a[4].encode()).hexdigest(), a[3])
        with sqlite3.connect(":memory:") as db:
            db.execute(CATALOG_SCHEMA)
            db.execute(CATALOG_INSERT, a)
            db.execute(CATALOG_INSERT, b)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bob_derived_catalog_v1").fetchone()[0], 1)
            self.assertEqual(db.execute(CATALOG_GET, (a[0],)).fetchone(), a[1:])

    def test_unverified_and_oversize(self):
        for key in ("source_verified", "external_scope_approved"):
            with self.assertRaises(ValueError):
                self.record({}, **{key: False})
        with self.assertRaises(ValueError):
            self.record({"value": "x" * 16384})
        with self.assertRaises(ValueError):
            self.record({"value": float("nan")})

    def test_queue_only_opaque_id_and_job_kind(self):
        a = self.record({"result": "synthetic"})
        self.assertEqual(json.loads(job_message(a[0], "catalog-refresh")),
                         {"v": 1, "record_id": a[0], "job_kind": "catalog-refresh"})
        for bad in ("../private", "x"*64, ""):
            with self.assertRaises(ValueError):
                job_message(bad, "catalog-refresh")
        with self.assertRaises(ValueError):
            job_message(a[0], "place-order")

    def test_fail_closed_routing(self):
        ready = dict(reconstructible=True, scope_approved=True, provider_ready=True,
                     free_plan_verified=True, quota_reserved=True)
        for task, provider in ROUTES.items():
            if task == "code-regression":
                continue
            self.assertEqual(candidate_route(task, **ready), provider)
            for key in ready:
                self.assertEqual(candidate_route(task, **{**ready, key: False}), "defer")
        self.assertEqual(candidate_route("hyperdrive", **ready), "defer-private-connection")
        self.assertEqual(candidate_route("trade", **ready), "defer")
        self.assertEqual(candidate_route("code-regression", **ready), "defer")
        self.assertEqual(candidate_route("code-regression", synthetic_ci_input=True, **ready), "github-actions")


if __name__ == "__main__":
    unittest.main()
