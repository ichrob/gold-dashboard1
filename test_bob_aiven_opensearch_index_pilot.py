import json
import unittest
from unittest.mock import Mock

from bob_aiven_opensearch_index_pilot import run_pilot, inspect_retained_index, _SAMPLE

HOST = "example.project.aivencloud.com"
NONCE = "a" * 32
INDEX = "bob-synthetic-pilot-" + NONCE
ENV = {"RENDER": "true", "BOB_OPENSEARCH_PLAN_CONFIRMED": "free",
       "BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED": "1",
       "BOB_OPENSEARCH_HOST": HOST,
       "BOB_OPENSEARCH_URI": f"https://fake:synthetic@{HOST}:12345"}


def responses(items):
    factory = Mock()
    connections = []
    for status, value in items:
        conn = Mock()
        conn.getresponse.return_value.status = status
        conn.getresponse.return_value.read.return_value = json.dumps(value).encode()
        connections.append(conn)
    factory.side_effect = connections
    return factory, connections


def success_items():
    return [(200, {"acknowledged": True, "index": INDEX})] + [
        (201, {"_index": INDEX, "_id": str(i), "result": "created"}) for i in range(3)
    ] + [(200, {"timed_out": False, "_shards": {"failed": 0},
                "hits": {"total": {"value": 2, "relation": "eq"}},
                "aggregations": {"count_sum": {"value": 5.0}}}),
         (200, {"acknowledged": True})]


class IndexPilotTests(unittest.TestCase):
    def test_disabled_or_invalid(self):
        factory = Mock()
        self.assertEqual(run_pilot({}, factory)["status"], "disabled")
        self.assertEqual(run_pilot({**ENV, "BOB_OPENSEARCH_URI": "https://other.example"}, factory)["status"], "invalid-configuration")
        self.assertEqual(run_pilot(ENV, factory, lambda: "*")["status"], "invalid-pilot-id")
        factory.assert_not_called()

    def test_exact_synthetic_roundtrip_and_cleanup(self):
        factory, conns = responses(success_items())
        result = run_pilot(ENV, factory, lambda: NONCE)
        self.assertEqual(result, {"status": "synthetic-search-confirmed", "cleanup": "confirmed"})
        self.assertEqual(factory.call_count, 6)
        self.assertEqual(conns[-1].request.call_args.args[:2], ("DELETE", "/" + INDEX))
        for conn in conns:
            conn.close.assert_called_once()

    def test_unacknowledged_creation_never_deleted(self):
        factory, conns = responses([(200, {"acknowledged": False, "index": INDEX})])
        self.assertEqual(run_pilot(ENV, factory, lambda: NONCE),
                         {"status": "create-not-confirmed", "cleanup": "creation-uncertain"})
        self.assertEqual(factory.call_count, 1)

    def test_wrong_index_never_deleted(self):
        factory, conns = responses([(200, {"acknowledged": True, "index": "other"})])
        self.assertEqual(run_pilot(ENV, factory, lambda: NONCE)["status"], "create-not-confirmed")
        self.assertEqual(factory.call_count, 1)

    def test_write_failure_still_cleans_only_owned_index(self):
        factory, conns = responses([success_items()[0], (403, {}), (200, {"acknowledged": True})])
        self.assertEqual(run_pilot(ENV, factory, lambda: NONCE),
                         {"status": "write-not-confirmed", "cleanup": "confirmed"})
        self.assertEqual(conns[-1].request.call_args.args[:2], ("DELETE", "/" + INDEX))

    def test_cleanup_failure_is_not_successful_cleanup(self):
        items = success_items()
        items[-1] = (403, {})
        factory, _ = responses(items)
        self.assertEqual(run_pilot(ENV, factory, lambda: NONCE),
                         {"status": "synthetic-search-confirmed", "cleanup": "not-confirmed"})

    def test_retained_startup_index_prevents_duplicate_writes(self):
        factory, conns = responses(success_items()[:-1] + [(400, {"error": {"type": "resource_already_exists_exception"}})])
        first = run_pilot(ENV, factory, lambda: NONCE, retain_index=True)
        self.assertEqual(first, {"status": "synthetic-search-confirmed",
                                 "cleanup": "retained-for-controlled-cleanup"})
        second = run_pilot(ENV, factory, lambda: NONCE, retain_index=True)
        self.assertEqual(second, {"status": "create-not-confirmed", "cleanup": "not-owned"})
        self.assertEqual(factory.call_count, 6)
        self.assertTrue(all(c.request.call_args.args[0] != "DELETE" for c in conns))


class RetainedInspectionTests(unittest.TestCase):
    def setUp(self):
        self.env = {**ENV, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED": "0",
                    "BOB_OPENSEARCH_SYNTHETIC_PILOT_ID": NONCE}
        self.mapping = {INDEX: {"mappings": {"dynamic": "strict",
            "_meta": {"bob_synthetic_pilot": NONCE},
            "properties": {"kind": {"type": "keyword"},
                           "family": {"type": "keyword"},
                           "count": {"type": "integer"}}}}}
        self.search = {"timed_out": False, "_shards": {"failed": 0},
            "hits": {"total": {"value": 3, "relation": "eq"},
                     "hits": [{"_index": INDEX, "_id": str(i), "_source": dict(doc)}
                              for i, doc in enumerate(_SAMPLE)]}}

    def test_inspection_read_only_and_exact(self):
        factory, conns = responses([(200, self.mapping), (200, self.search)])
        self.assertEqual(inspect_retained_index(self.env, factory),
                         "synthetic-contents-confirmed")
        self.assertEqual([c.request.call_args.args[:2] for c in conns],
            [("GET", "/" + INDEX + "/_mapping"),
             ("GET", "/" + INDEX + "/_search?size=4&track_total_hits=true")])
        for c in conns:
            c.close.assert_called_once()

    def test_active_pilot_and_bad_id_never_connect(self):
        factory = Mock()
        self.assertEqual(inspect_retained_index(ENV, factory), "disabled")
        self.assertEqual(inspect_retained_index(
            {**self.env, "BOB_OPENSEARCH_SYNTHETIC_PILOT_ID": "*"}, factory),
            "invalid-pilot-id")
        factory.assert_not_called()

    def test_wrong_owner_never_reads_documents(self):
        self.mapping[INDEX]["mappings"]["_meta"]["bob_synthetic_pilot"] = "b"*32
        factory, _ = responses([(200, self.mapping)])
        self.assertEqual(inspect_retained_index(self.env, factory),
                         "ownership-not-confirmed")
        self.assertEqual(factory.call_count, 1)

    def test_modified_or_extra_contents_not_confirmed(self):
        self.search["hits"]["hits"][0]["_source"]["count"] = 99
        factory, _ = responses([(200, self.mapping), (200, self.search)])
        self.assertEqual(inspect_retained_index(self.env, factory),
                         "contents-not-confirmed")
        self.search["hits"]["total"]["value"] = 4
        factory, _ = responses([(200, self.mapping), (200, self.search)])
        self.assertEqual(inspect_retained_index(self.env, factory),
                         "contents-not-confirmed")
