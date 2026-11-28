"""Synthetic PostgreSQL sizing test for lossless metric templates.

CI only, disposable localhost database, temporary relations, no production
schema or data. Measures relation sizes (heap/index/TOAST), not provider disk
reclaim or production performance. No activation or migration.
"""
import hashlib
import os
import unittest

from storage_metric_payload_benchmark import encoded

CI_DSN = "postgresql://postgres:ci-test-only@localhost:5432/bob_auth_test"


@unittest.skipUnless(
    os.getenv("GITHUB_ACTIONS") == "true"
    and os.getenv("BOB_TEST_DATABASE_URL") == CI_DSN,
    "isolated CI PostgreSQL only",
)
class TemplatePhysicalSizingTests(unittest.TestCase):
    def test_roundtrip_constraints_and_allocated_sizes(self):
        import psycopg
        from psycopg.types.json import Jsonb

        for repeated in (True, False):
            with self.subTest(repeated=repeated):
                with psycopg.connect(CI_DSN, connect_timeout=3) as conn:
                    conn.execute("SET LOCAL statement_timeout = '10s'")
                    conn.execute("SET LOCAL lock_timeout = '500ms'")
                    self._measure(conn, Jsonb, repeated)

    def _measure(self, conn, Jsonb, repeated):
        conn.execute("""CREATE TEMP TABLE metric_original (
            version text NOT NULL, scope text NOT NULL,
            bar_at bigint NOT NULL, checked_at bigint NOT NULL,
            payload jsonb NOT NULL, PRIMARY KEY(version,scope,bar_at)
        ) ON COMMIT DROP""")
        conn.execute("CREATE INDEX ON metric_original(checked_at)")
        conn.execute("""CREATE TEMP TABLE metric_template (
            template_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            version text NOT NULL, scope text NOT NULL,
            digest text NOT NULL, body jsonb NOT NULL,
            UNIQUE(version,scope,digest),
            UNIQUE(template_id,version,scope)
        ) ON COMMIT DROP""")
        conn.execute("""CREATE TEMP TABLE metric_event (
            version text NOT NULL, scope text NOT NULL,
            bar_at bigint NOT NULL, checked_at bigint NOT NULL,
            template_id bigint NOT NULL, payload_checked jsonb NOT NULL,
            payload_at jsonb, PRIMARY KEY(version,scope,bar_at),
            FOREIGN KEY(template_id,version,scope)
                REFERENCES metric_template(template_id,version,scope)
        ) ON COMMIT DROP""")
        conn.execute("CREATE INDEX ON metric_event(checked_at)")
        rows = []
        for i in range(256):
            version = "synthetic-v" + str(i % 2)
            scope = ("product:example", "trade:example", "display:5m")[i % 3]
            group = i % 12 if repeated else i
            payload = {
                "checkedAt": 1800000000000 + i + 0.25,
                "status": "unavailable",
                "metrics": {"example": {"status": "unavailable", "value": None}},
                "note": "synthetic-only-" + hashlib.sha256(str(group).encode()).hexdigest(),
                "group": group,
            }
            # Preserve missing, explicit null, text, zero and numeric at.
            if i % 5 != 0:
                payload["at"] = (None, None, "unknown", 0, 1800000000000 + i)[i % 5]
            rows.append((version, scope, 1800000000000+i, 1800000000010+i, payload))
        for version, scope, bar, checked, payload in rows:
            conn.execute("INSERT INTO metric_original VALUES (%s,%s,%s,%s,%s)",
                         (version, scope, bar, checked, Jsonb(payload)))
            body = dict(payload)
            payload_checked = body.pop("checkedAt")
            has_numeric_at = type(body.get("at")) in (int, float)
            at = body.pop("at") if has_numeric_at else None
            digest = hashlib.sha256(encoded(body)).hexdigest()
            conn.execute("""INSERT INTO metric_template(version,scope,digest,body)
                VALUES (%s,%s,%s,%s) ON CONFLICT(version,scope,digest) DO NOTHING""",
                (version, scope, digest, Jsonb(body)))
            template_id, stored_body = conn.execute("""SELECT template_id,body
                FROM metric_template WHERE version=%s AND scope=%s AND digest=%s""",
                (version, scope, digest)).fetchone()
            self.assertEqual(encoded(stored_body), encoded(body))
            conn.execute("""INSERT INTO metric_event VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                         (version, scope, bar, checked, template_id, Jsonb(payload_checked),
                          Jsonb(at) if has_numeric_at else None))

        conn.execute("""CREATE TEMP VIEW metric_restored AS
            SELECT e.version,e.scope,e.bar_at,e.checked_at,
                t.body || jsonb_build_object('checkedAt',e.payload_checked)
                || CASE WHEN e.payload_at IS NULL THEN '{}'::jsonb
                   ELSE jsonb_build_object('at',e.payload_at) END AS payload
            FROM metric_event e JOIN metric_template t
                USING(template_id,version,scope)""")
        original = conn.execute("SELECT * FROM metric_original ORDER BY version,scope,bar_at").fetchall()
        restored = conn.execute("SELECT * FROM metric_restored ORDER BY version,scope,bar_at").fetchall()
        self.assertEqual(len(restored), 256)
        self.assertEqual(encoded(restored), encoded(original))
        # Compare the actual bounded reader ordering/filtering as well.
        for table in ("metric_original", "metric_restored"):
            if table == "metric_original":
                expected = conn.execute("""SELECT version,scope,bar_at,checked_at,payload
                    FROM metric_original WHERE version=%s AND checked_at>=%s
                    ORDER BY checked_at DESC LIMIT 10000""",
                    ("synthetic-v0", 1800000000100)).fetchall()
            else:
                actual = conn.execute("""SELECT version,scope,bar_at,checked_at,payload
                    FROM metric_restored WHERE version=%s AND checked_at>=%s
                    ORDER BY checked_at DESC LIMIT 10000""",
                    ("synthetic-v0", 1800000000100)).fetchall()
                self.assertEqual(encoded(actual), encoded(expected))

        # Include heap, indexes, and TOAST of BOTH candidate relations.
        sizes = conn.execute("""SELECT pg_total_relation_size('metric_original'::regclass),
            pg_total_relation_size('metric_template'::regclass),
            pg_total_relation_size('metric_event'::regclass)""").fetchone()
        self.assertTrue(all(n > 0 for n in sizes))
        templates = conn.execute("SELECT count(*) FROM metric_template").fetchone()[0]
        if not repeated:
            self.assertEqual(templates, 256)
        else:
            self.assertLess(templates, 256)
        # A negative difference is valid: small or unique workloads may cost
        # more after normalization. Do not assert a predetermined saving.
        print("BOB_METRIC_PG_SIZING synthetic_only=true rows=256 "
              "repeated=%s templates=%d original_bytes=%d candidate_bytes=%d "
              "difference_bytes=%d roundtrip=verified" %
              (str(repeated).lower(), templates, sizes[0], sizes[1]+sizes[2],
               sizes[0]-sizes[1]-sizes[2]), flush=True)
