import json
import os
import sqlite3
import unittest
from pathlib import Path

import paper_classic_repeat_rehearsal as run
import paper_simulation


class RepeatRehearsalTest(unittest.TestCase):
    def test_four_accounts_and_replay(self):
        seed=run.packet(0)
        opened=run.packet(1,seed)
        closed=run.packet(2,opened)
        self.assertEqual(run.packet(2,json.loads(json.dumps(opened))),closed)
        self.assertEqual(len(closed['summary']),4)
        with self.assertRaises(ValueError):
            run.packet(2,dict(opened,digest='0'*64))
        sql=Path(__file__).with_name('ops')/'classic-repeat'/'rehearsal.sql'
        with sqlite3.connect(':memory:') as conn:
            conn.executescript(sql.read_text())
            query='INSERT INTO bob_classic_rehearsal_v1 VALUES(?,?,?,?,?) ON CONFLICT(run,step) DO NOTHING'
            def record(row):
                conn.execute(query,('synthetic-test',row['step'],row['parent'],row['digest'],row['gz_base64']))
            record(seed)
            with self.assertRaises(sqlite3.IntegrityError):
                record(closed)
            for row in (opened,opened,closed,closed): record(row)
            with self.assertRaises(sqlite3.IntegrityError):
                record(dict(closed,digest='1'*64))
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM bob_classic_rehearsal_v1').fetchone()[0],3)

    @unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'),'requires disposable CI PostgreSQL')
    def test_native_postgres_matches_portable_ledger(self):
        import psycopg
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            # Temporary schema shadows only the isolated test connection's tables.
            conn.execute('CREATE TEMP TABLE bob_paper_control(id INTEGER PRIMARY KEY,payload JSONB NOT NULL)')
            conn.execute('CREATE TEMP TABLE bob_paper_cases(id TEXT PRIMARY KEY,day TEXT,started_at TIMESTAMPTZ,closed_at TIMESTAMPTZ,payload JSONB NOT NULL)')
            conn.execute('CREATE TEMP TABLE bob_paper_days(day TEXT PRIMARY KEY,payload JSONB NOT NULL)')
            for profile in run.CAPITAL:
                for table in ('bob_paper_cases','bob_paper_days','bob_paper_control'):
                    conn.execute('DELETE FROM pg_temp.'+table)
                state=run.seed(profile)
                conn.execute('INSERT INTO bob_paper_control VALUES(1,%s::jsonb)',(json.dumps(state['control']),))
                for stage in ('entry','exit'):
                    paper_simulation.run_once(conn,*run.inputs(profile,stage))
                    state=run.tick(profile,state,stage)
                    self.assertEqual(conn.execute('SELECT payload FROM bob_paper_control').fetchone()[0],state['control'])
                    self.assertEqual(conn.execute('SELECT payload FROM bob_paper_cases').fetchone()[0],state['cases'][0][-1])
                    self.assertEqual(conn.execute('SELECT payload FROM bob_paper_days').fetchone()[0],state['days'][0][-1])

    def test_original_signal_and_ranked_product_enter_all_four(self):
        import subprocess
        from datetime import datetime, timezone
        from test_paper_entry_pipeline import EntryPipelineTests
        from test_paper_end_to_end import SCRIPT

        q,_=EntryPipelineTests().fixture()
        now=run.CLOCK
        at=datetime.fromtimestamp(now/1000,timezone.utc).isoformat()
        for key in ('bidAt','askAt','quoteAt','checkedAt'):
            q[key]=at
        for cond in q['conditions'].values():
            cond.update(at=at,reviewedAt=at,dateText='07.12.2026')
        q['leverageCalculation']['inputs'].update(basisAt=at,fxDataAt=at,fxEffectiveAt=at,basisPriceUsd=4072.)
        q['bid']=9.90
        result=json.loads(subprocess.run(['node','-e',SCRIPT],input=json.dumps(dict(now=now,price=4072.,quote=q)),
            capture_output=True,text=True,check=True,timeout=30).stdout)
        self.assertEqual(result['market']['direction'],'SHORT')
        self.assertTrue(result['selection']['choices'][0]['koGuardRequired'])
        scenario={'entry':dict(result,now=now,quotes={q['isin']:q})}
        for profile in run.CAPITAL:
            state=run.tick(profile,run.seed(profile),'entry',scenario)
            run.reconcile(profile,state,'entry')
