import copy
import json
import os
import unittest
import uuid
import precision_learning as p

START=1800000000000


def step(state,i,bias=.01):return p.transition(state,dict(at=START+i*60000,quoted=10*(1+bias),estimated=10))


class LearningTests(unittest.TestCase):
    def trained(self):
        s=p.initial()
        for i in range(30):s=step(s,i)
        return s
    def test_frozen_holdout_and_later_reversal(self):
        s=self.trained();self.assertEqual(s['phase'],'validation')
        self.assertEqual(s['rows'],[]);self.assertEqual(s['factor'],0)
        for i in range(30,90):s=step(s,i)
        self.assertTrue(p.policy(s,START+89*60000)['usable'])
        self.assertAlmostEqual(s['factor'],.01)
        self.assertEqual(s['evidence']['count'],60)
        for i in range(90,110):s=step(s,i,-.01)
        self.assertEqual(s['phase'],'cooldown');self.assertEqual(s['factor'],0)
        self.assertEqual(s['events'][-1]['event'],'rollback')
    def test_opposite_holdout_never_adopted_or_refit(self):
        s=self.trained();candidate=s['candidate']
        for i in range(30,90):s=step(s,i,-.01)
        self.assertEqual(s['candidate'],candidate);self.assertEqual(s['phase'],'cooldown')
        self.assertFalse(p.policy(s,START+89*60000)['usable'])
    def test_stale_lease_gap_duplicate_and_bounds(self):
        s=p.initial()
        for i in range(90):s=step(s,i)
        self.assertFalse(p.policy(s,START+92*60000)['usable'])
        unchanged=copy.deepcopy(s);self.assertEqual(step(s,89,-.1),unchanged)
        s=step(s,94);self.assertEqual(s['phase'],'training');self.assertEqual(s['factor'],0)
        s=p.initial()
        for i in range(30):s=step(s,i,.04)
        self.assertEqual(s['phase'],'cooldown')
    def test_identity_isolates_terms_source_currency_and_scope(self):
        product=dict(isin='DE000TEST000',currency='EUR',direction='LONG',ratio=.1,strike=4000,ko=4000)
        base=p.identity(product,'one')
        for changed in (dict(currency='CHF'),dict(ko=3999),dict(_precisionScope='trade-1'),dict(ratio=.01)):
            self.assertNotEqual(base,p.identity(dict(product,**changed),'one'))
        self.assertNotEqual(base,p.identity(product,'two'))
    def test_no_claim_from_too_few_independent_blocks(self):
        rows=[dict(at=START+i*100,quoted=10.1,estimated=10) for i in range(100)]
        self.assertIsNone(p.lower_bound(rows,.01))

    def test_policy_preserves_all_evidence_without_chart_payload(self):
        state=p.initial()
        for i in range(90):state=step(state,i)
        state.update(source='original issuer',lastRaw=10.,lastQuoted=10.1,
                     chartHistory=[dict(at=START+i*60000,original=10.1,raw=10.)
                                   for i in range(720)])
        for phase in ('training','validation','monitoring','cooldown','paused'):
            for now in (state['lastAt']-1,state['lastAt'],state['lastAt']+120001):
                with self.subTest(phase=phase,now=now):
                    full=dict(state,phase=phase)
                    projected={key:value for key,value in full.items() if key!='chartHistory'}
                    self.assertEqual(p.policy(projected,now),p.policy(full,now))


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),'PostgreSQL integration runs in CI')
class ReadProjectionTests(unittest.TestCase):
    def test_actual_projection_preserves_candidate_window_identity_and_originals(self):
        import psycopg
        from psycopg import sql
        product=dict(isin='DE000TEST000',currency='EUR',direction='LONG',ratio=.1,strike=4000,ko=4000)
        chart=[dict(at=START+i*60000,raw=10.,original=10.1,corrected=10.1,
                    phase='monitoring',source='original issuer',side='bid') for i in range(720)]
        schema='precision_projection_'+uuid.uuid4().hex

        class Capture:
            def __init__(self,conn):self.conn=conn;self.queries=[];self.rows=[]
            def execute(self,query,args=None):
                self.queries.append(query);self.cursor=self.conn.execute(query,args);return self
            def fetchone(self):return self.cursor.fetchone()
            def fetchall(self):
                self.rows=self.cursor.fetchall();return self.rows

        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            try:
                conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
                p.init(conn)

                def insert(candidate,source,at,phase='monitoring'):
                    state=dict(p.initial(),isin=candidate['isin'],currency=candidate['currency'],
                               source=source,lastAt=at,phase=phase,factor=.01,lastRaw=10.,
                               lastQuoted=10.1,chartHistory=chart,
                               evidence=dict(count=60,correctedMaePct=0.,rawMaePct=1.),
                               lowerBound99Pct=.5,events=[dict(event='adopted',at=at)])
                    conn.execute('INSERT INTO bob_precision_learning VALUES(%s,%s::jsonb) '
                                 'ON CONFLICT(id) DO UPDATE SET state=EXCLUDED.state',
                                 (p.identity(candidate,source),json.dumps(state)))

                def compare(now=START,expected_source=None):
                    before=conn.execute('SELECT id,state FROM bob_precision_learning ORDER BY id').fetchall()
                    old_rows=conn.execute("SELECT id,state FROM bob_precision_learning WHERE state->>'isin'=%s ORDER BY (state->>'lastAt')::bigint DESC LIMIT 48",(product['isin'],)).fetchall()
                    compatible=[state for key,state in old_rows if key==p.identity(product,state.get('source'))]
                    expected=p.policy(max(compatible,key=lambda state:state['lastAt']) if compatible else p.initial(),now)
                    capture=Capture(conn)
                    actual=p.for_product(capture,product,now)
                    self.assertEqual(actual,expected)
                    self.assertEqual(actual['source'],expected_source)
                    self.assertEqual(len(capture.queries),2)
                    self.assertTrue(all(query.startswith('SELECT') for query in capture.queries))
                    self.assertEqual([row[0] for row in capture.rows],[row[0] for row in old_rows])
                    self.assertTrue(all('chartHistory' not in state for _,state in capture.rows))
                    self.assertLess(len(json.dumps(capture.rows)),len(json.dumps(old_rows))//20)
                    self.assertEqual(conn.execute('SELECT id,state FROM bob_precision_learning ORDER BY id').fetchall(),before)
                    return actual

                # More recent incompatible identities still consume the same
                # 48-candidate window; do not silently widen historical scope.
                for i in range(50):
                    insert(dict(product,ko=3000+i),'original issuer',START-1000-i)
                insert(product,'original issuer',START-10000)
                self.assertFalse(compare()['usable'])

                # Same ISIN with different terms, currency or account scope
                # must never supersede the actual compatible source identity.
                insert(dict(product,currency='CHF'),'foreign currency',START+20)
                insert(dict(product,_precisionScope='another-trade'),'foreign scope',START+10)
                insert(product,'original issuer',START-100)
                self.assertTrue(compare(expected_source='original issuer')['usable'])
                insert(product,'later source',START-50,phase='cooldown')
                self.assertFalse(compare(expected_source='later source')['usable'])
                self.assertFalse(compare(now=START+120001,expected_source='later source')['usable'])

                conn.execute('UPDATE bob_precision_control SET paused=TRUE WHERE id=1')
                capture=Capture(conn)
                self.assertEqual(p.for_product(capture,product,START)['phase'],'paused')
                self.assertEqual(len(capture.queries),1)
                self.assertEqual(capture.rows,[])
            finally:
                conn.rollback()
