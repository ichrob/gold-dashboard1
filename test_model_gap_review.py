import json,os,time,unittest
import model_gap_review as model

class ModelTests(unittest.TestCase):
    def test_bracket_only_and_provenance(self):
        at=1700000000000
        result=model.interpolate(at,[(at-60000,2000),(at+60000,2002)])
        self.assertEqual(result['price'],2001)
        self.assertEqual(result['kind'],'interpolated')
        self.assertEqual(result['inputs'][0]['at'],at-60000)
        self.assertIsNone(result['uncertaintyBound'])
        self.assertIsNone(model.interpolate(at,[(at-1000,2000)]))
        self.assertIsNone(model.interpolate(at,[(at-200000,2000),(at+200000,2002)]))
        self.assertIsNone(model.interpolate(at,[(at,2000),(at,2001)]))
    def test_separate_return_not_product_or_training_truth(self):
        at=1700000000000
        start=model.interpolate(at,[(at,2000)])
        end=model.interpolate(at+900000,[(at+900000,2020)])
        record={'direction':'SHORT','marketEvaluable':False}
        result=model.estimate(record,15,start,end,at+1000000)
        self.assertAlmostEqual(result['directionalMovePct'],-1)
        self.assertFalse(result['usedForLearning'])
        self.assertFalse(result['originalEvidenceComplete'])
        self.assertIsNone(result['productReturnPct'])
        self.assertFalse(record['marketEvaluable'])
        self.assertEqual(result['stopOutcome'],'unknown')
        self.assertEqual(result['targetOutcome'],'unknown')
        self.assertEqual(result['koOutcome'],'unknown')
        self.assertFalse(result['pathComplete'])

class QueryBoundTests(unittest.TestCase):
    def test_candidate_page_is_materialized_before_decision_archive_join(self):
        from unittest.mock import Mock
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[]
        model.tick(conn,1700000000000)
        sql,args=conn.execute.call_args_list[0].args
        self.assertIn('WITH candidates AS MATERIALIZED',sql)
        self.assertLess(sql.index('LIMIT 128'),sql.index('LEFT JOIN bob_decision_audit'))
        self.assertIn('picked AS MATERIALIZED',sql)
        self.assertLess(sql.index('LIMIT 24'),sql.index('jsonb_build_object'))
        self.assertLess(sql.index('LIMIT 24'),sql.index('FROM picked p'))
        self.assertIn("c.ref->>'horizon'='60' AND priority.id=",sql)
        self.assertEqual(args,(1699996400000,1699992800000))

    def test_archived_decision_is_marked_unavailable_and_rotates(self):
        class Conn:
            def __init__(self):self.calls=[];self.rows=[]
            def execute(self,sql,args=()):
                self.calls.append((sql,args))
                self.rows=[('orphan',{'horizon':15},None,None)] if sql.startswith('WITH candidates') else []
                return self
            def fetchall(self):return self.rows
        conn=Conn();now=1700000000000
        model.tick(conn,now)
        writes=[args for sql,args in conn.calls if sql.startswith('INSERT INTO bob_gap_models')]
        self.assertEqual(len(writes),1)
        key,checked,payload=writes[0]
        saved=json.loads(payload)
        self.assertEqual((key,checked),('orphan',now))
        self.assertEqual(saved['status'],'unavailable')
        self.assertIn('nicht mehr im Archiv',saved['reason'])


    @unittest.skipUnless(__import__('os').environ.get('BOB_TEST_DATABASE_URL'), 'PostgreSQL integration')
    def test_priority_page_with_missing_and_large_originals(self):
        import os
        import psycopg
        now = 1700000000000
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE TEMP TABLE bob_test_repairs(id text PRIMARY KEY,kind text,status text,ref jsonb)')
            conn.execute('CREATE TEMP TABLE bob_gap_models(id text PRIMARY KEY,checked_at bigint,payload jsonb)')
            conn.execute('CREATE TEMP TABLE bob_decision_audit(id text PRIMARY KEY,payload jsonb)')
            conn.execute('CREATE TEMP TABLE bob_spot_observations(stream text,quote_at timestamptz,price numeric)')
            conn.execute("""INSERT INTO bob_test_repairs
                SELECT lpad(i::text,2,'0'),'signal','escalated',
                       jsonb_build_object('decision',i::text,'horizon',CASE WHEN i=30 THEN 60 ELSE 15 END)
                FROM generate_series(1,30) i""")
            conn.execute("""INSERT INTO bob_decision_audit VALUES
                ('30',jsonb_build_object('recordedAt',%s::bigint,'direction','LONG','extra',repeat('x',20000)))""",
                         (now-4000000,))
            model.tick(conn,now)
            ids=[r[0] for r in conn.execute('SELECT id FROM bob_gap_models ORDER BY id')]
            self.assertEqual(ids,[f'{i:02d}' for i in range(1,24)]+['30'])
            self.assertEqual(conn.execute("SELECT payload->>'status' FROM bob_gap_models WHERE id='30'").fetchone()[0],
                             'unavailable')


class EvidenceSummaryTests(unittest.TestCase):
    def test_disjoint_states_and_later_original_precedence(self):
        from unittest.mock import Mock
        conn=Mock()
        conn.execute.return_value.fetchall.return_value=[
            ('recovered','modelled',3),('recovered',None,2),
            ('escalated','modelled',4),('escalated','unavailable',5),
            ('trying',None,6)]
        summary=model.evidence_summary(conn)
        self.assertEqual(summary['counts'],dict(original=5,estimated=4,unavailable=5,pending=6))
        self.assertEqual(summary['total'],20)
        self.assertIn("r.kind='signal'",conn.execute.call_args.args[0])
        self.assertTrue(conn.execute.call_args.args[0].startswith('SELECT'))
    def test_long_or_one_sided_gap_stays_unavailable(self):
        at=1700000000000
        start=model.interpolate(at,[(at,2000)])
        end=model.interpolate(at+900000,[(at+600000,2010)])
        result=model.estimate({'direction':'LONG'},15,start,end,at+1000000)
        self.assertEqual(result['status'],'unavailable')
        self.assertNotIn('goldMovePct',result)

@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),'PostgreSQL CI')
class StorageTests(unittest.TestCase):
    def test_model_frozen_later_original_compared_without_repair(self):
        import psycopg
        schema='gap_test_'+str(time.time_ns());dsn=os.environ['BOB_TEST_DATABASE_URL']
        with psycopg.connect(dsn) as c:
            c.execute('CREATE SCHEMA '+schema)
            try:
                c.execute('SET search_path TO '+schema)
                c.execute('CREATE TABLE bob_test_repairs(id text,ref jsonb,kind text,status text)')
                c.execute('CREATE TABLE bob_decision_audit(id text,payload jsonb)')
                c.execute('CREATE TABLE bob_spot_observations(stream text,quote_at timestamptz,price double precision)')
                model.init(c)
                at=1700000000000;target=at+900000;now=at+1000000
                record={'recordedAt':at,'direction':'LONG','marketEvaluable':False}
                c.execute("INSERT INTO bob_decision_audit VALUES('d',%s::jsonb)",(json.dumps(record),))
                c.execute("INSERT INTO bob_test_repairs VALUES('r',%s::jsonb,'signal','escalated')",(json.dumps({'decision':'d','horizon':15}),))
                for t,p in [(at-60000,2000),(at+60000,2002),(target-60000,2010),(target+60000,2012)]:
                    c.execute('INSERT INTO bob_spot_observations VALUES(%s,to_timestamp(%s/1000.0),%s)',(model.STREAM,t,p))
                model.tick(c,now)
                first=model.report(c)['items'][0]
                self.assertEqual(first['start']['price'],2001)
                c.execute('INSERT INTO bob_spot_observations VALUES(%s,to_timestamp(%s/1000.0),2003)',(model.STREAM,at))
                model.tick(c,now+3600001)
                later=model.report(c)['items'][0]
                self.assertEqual(later['start'],first['start'])
                self.assertEqual(later['validation']['start']['error'],-2)
                self.assertEqual(c.execute('SELECT payload FROM bob_decision_audit').fetchone()[0],record)
                self.assertEqual(c.execute('SELECT status FROM bob_test_repairs').fetchone()[0],'escalated')
            finally:c.execute('DROP SCHEMA '+schema+' CASCADE')

