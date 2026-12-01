import sqlite3
import unittest
from unittest.mock import Mock

from cloudflare_d1_catalog import D1CatalogTransport, publish_summary
from cloudflare_research_extension import CATALOG_SCHEMA, CATALOG_INSERT, CATALOG_GET


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute(CATALOG_SCHEMA)
        self.calls = []
        self.reserve = Mock(return_value="reserved")

    def query(self, sql, params):
        self.calls.append(sql)
        rows = self.db.execute(sql, params).fetchall()
        return {"success": True, "results": [dict(r) for r in rows]}

    def publish(self, **kwargs):
        args = dict(query=self.query, reserve=self.reserve,
                    source_verified=True, external_scope_approved=True,
                    private_catalog_verified=True)
        args.update(kwargs)
        return publish_summary("repair-summary", {"fixture": "synthetic"}, "test-id", **args)

    def test_roundtrip_and_idempotent_record(self):
        a = self.publish()
        b = self.publish()
        self.assertEqual(a, b)
        self.assertEqual(self.calls, [CATALOG_INSERT, CATALOG_GET]*2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM bob_derived_catalog_v1").fetchone()[0], 1)
        self.assertTrue(a["readbackVerified"])
        self.assertFalse(a["backupVerified"])
        self.assertFalse(a["deletionPermitted"])
        self.assertEqual(self.reserve.call_count, 2)

    def test_denied_before_network(self):
        self.reserve.return_value = "denied"
        with self.assertRaisesRegex(ValueError, "budget"):
            self.publish()
        self.assertEqual(self.calls, [])
        with self.assertRaisesRegex(ValueError, "private-catalog"):
            self.publish(private_catalog_verified=False)
        self.assertEqual(self.calls, [])

    def test_ambiguous_write_no_read_or_retry(self):
        query = Mock(side_effect=RuntimeError("unconfirmed"))
        with self.assertRaises(RuntimeError):
            self.publish(query=query)
        self.assertEqual(query.call_count, 1)

    def test_wrong_readback(self):
        query = Mock(side_effect=[{"success": True}, {"success": True, "results": []}])
        with self.assertRaisesRegex(ValueError, "readback"):
            self.publish(query=query)
        self.assertEqual(query.call_count, 2)

    def test_no_arbitrary_query(self):
        client = D1CatalogTransport("a"*32, "11111111-1111-1111-1111-111111111111", "a"*32)
        with self.assertRaisesRegex(ValueError, "query-not-allowed"):
            client("DROP TABLE bob_derived_catalog_v1", ())
        with self.assertRaisesRegex(ValueError, "invalid-account"):
            D1CatalogTransport("https://evil.invalid", "11111111-1111-1111-1111-111111111111", "a"*32)


if __name__ == "__main__":
    unittest.main()
