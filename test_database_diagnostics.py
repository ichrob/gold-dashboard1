import json
import os
import time
import unittest
from contextlib import nullcontext
from unittest.mock import MagicMock
import database_diagnostics as d
import storage_brief


class DiagnosticTests(unittest.TestCase):
    def test_write_transaction_is_refused_before_metadata_reads(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = ('off',)
        self.assertEqual(d.report(conn)['status'], 'read-only-required')
        self.assertEqual(conn.execute.call_count, 1)

    def test_error_is_redacted_and_never_marked_observed(self):
        conn = MagicMock()
        conn.execute.side_effect = RuntimeError('private-password-query-content')
        result = d.report(conn)
        self.assertEqual(result['status'], 'unavailable')
        self.assertIsNone(result['observedAt'])
        self.assertNotIn('private-password', json.dumps(result))

    def test_fixed_projection_survives_storage_focus_without_secrets(self):
        raw = {'status': 'observed', 'observedAt': 123.0,
               'tables': [{'table': 'bob_candle_evidence', 'estimatedLiveRows': 25,
                           'privateRow': 'secret'}, {'table': 'private_credentials'}],
               'activity': {'sessions': 4, 'query': 'secret'},
               'capCountPlan': [{'node': 'Seq Scan', 'estimatedRows': 100,
                                 'Filter': 'secret', 'Relation Name': 'secret'}]}
        view = storage_brief.project({'databaseDiagnostics': raw})['databaseDiagnostics']
        self.assertEqual(len(view['tables']), 1)
        self.assertEqual(view['activity']['sessions'], 4)
        self.assertEqual(view['capCountPlan'][0]['node'], 'Seq Scan')
        self.assertNotIn('secret', json.dumps(view))
        self.assertNotIn('private_credentials', json.dumps(view))
        self.assertEqual(d.project({'tables': 3, 'capCountPlan': 'bad'})['tables'], [])

    def test_cache_projection_is_fixed_and_does_not_claim_resident_memory(self):
        raw = {'status': 'observed', 'cache': {'status': 'observed',
            'sharedBuffersConfiguredBytes': 134217728, 'blocksHit': 123,
            'blocksRead': -1, 'tempFiles': True, 'statsResetAt': None,
            'query': 'private', 'actualResidentBytes': 12345}}
        view = storage_brief.project({'databaseDiagnostics': raw})['databaseDiagnostics']['cache']
        self.assertEqual(view['sharedBuffersConfiguredBytes'], 134217728)
        self.assertEqual(view['blocksHit'], 123)
        self.assertIsNone(view['blocksRead'])
        self.assertIsNone(view['tempFiles'])
        self.assertIsNone(view['statsResetAt'])
        self.assertNotIn('private', json.dumps(view))
        self.assertNotIn('actualResidentBytes', view)
        self.assertIsNone(d.project({'cache': {'status': 'unavailable',
            'blocksHit': 42}})['cache']['blocksHit'])

    def test_memory_settings_preserve_inheritance_and_planner_scope(self):
        raw = {'cache': {'status': 'observed',
            'autovacuumWorkMemInherited': 1,
            'autovacuumWorkMemEffectiveBytes': 16777216,
            'maxConnections': 20, 'maxParallelWorkersPerGather': 0,
            'autovacuumMaxWorkers': 3, 'hashMemMultiplier': 2.0,
            'blockSizeBytes': 8192, 'effectiveCacheSizePlannerBytes': 67108864}}
        cache = storage_brief.project({'databaseDiagnostics': raw})['databaseDiagnostics']['cache']
        for key, value in raw['cache'].items():
            self.assertEqual(cache[key], value)
        self.assertIn('not-resident-memory', cache['scope'])
        raw['cache']['autovacuumWorkMemInherited'] = 2
        self.assertIsNone(d.project(raw)['cache']['autovacuumWorkMemInherited'])
        raw['cache']['autovacuumWorkMemInherited'] = 0
        self.assertEqual(d.project(raw)['cache']['autovacuumWorkMemInherited'], 0)
        raw['cache']['status'] = 'unavailable'
        self.assertIsNone(d.project(raw)['cache']['effectiveCacheSizePlannerBytes'])

    def test_extended_metrics_preserve_unknowns_and_reject_invalid_values(self):
        raw = {'status': 'observed', 'tables': [{
            'table': 'bob_diagnostic_history', 'changesSinceAnalyze': 42,
            'indexScans': None, 'sequentialScans': -1,
            'insertsSinceVacuum': float('inf')}], 'activity': {
            'waitingOnIO': 2, 'visibilityUnknown': 1,
            'oldestActiveSeconds': None, 'oldestTransactionSeconds': 12.5,
            'idleInTransactionAborted': True, 'query': 'private'}}
        view = storage_brief.project({'databaseDiagnostics': raw})['databaseDiagnostics']
        self.assertEqual(view['tables'][0]['changesSinceAnalyze'], 42)
        for key in ('indexScans', 'sequentialScans', 'insertsSinceVacuum'):
            self.assertIsNone(view['tables'][0][key])
        self.assertEqual(view['activity']['waitingOnIO'], 2)
        self.assertEqual(view['activity']['visibilityUnknown'], 1)
        self.assertEqual(view['activity']['oldestTransactionSeconds'], 12.5)
        self.assertIsNone(view['activity']['oldestActiveSeconds'])
        self.assertIsNone(view['activity']['idleInTransactionAborted'])
        self.assertNotIn('private', json.dumps(view))

    def test_termux_counters_and_local_flag_are_bounded(self):
        raw = {'status': 'observed', 'termuxScalarHeartbeatEnabled': True,
               'tables': [{'table': name, 'tupleUpdates': 12, 'hotUpdates': 4,
                           'privatePayload': 'never-expose'} for name in d.TABLES]}
        view = storage_brief.project({'databaseDiagnostics': raw})['databaseDiagnostics']
        self.assertEqual(len(view['tables']), 4)
        termux = next(row for row in view['tables'] if row['table'] == 'bob_termux_maintenance')
        self.assertEqual(termux['tupleUpdates'], 12)
        self.assertEqual(termux['hotUpdates'], 4)
        self.assertIs(view['termuxScalarHeartbeatEnabled'], True)
        self.assertEqual(view['termuxScalarHeartbeatScope'], 'report-producer-process-only')
        self.assertNotIn('never-expose', json.dumps(view))
        self.assertIsNone(d.project({'termuxScalarHeartbeatEnabled': '1'})['termuxScalarHeartbeatEnabled'])
        self.assertIsNone(d.project({})['termuxScalarHeartbeatEnabled'])
        self.assertIs(d.project({'termuxScalarHeartbeatEnabled': False})['termuxScalarHeartbeatEnabled'], False)


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'), 'PostgreSQL integration')
class DatabaseTests(unittest.TestCase):
    def test_readonly_probe_preserves_data_timeout_and_outer_transaction(self):
        import psycopg
        schema = 'db_diagnostics_' + str(time.time_ns())
        with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as conn:
            conn.execute('CREATE SCHEMA ' + schema)
            conn.execute('SET search_path TO ' + schema)
            conn.execute('CREATE TABLE bob_diagnostic_history (id integer PRIMARY KEY)')
            conn.execute('CREATE TABLE bob_termux_maintenance (id integer PRIMARY KEY)')
            conn.execute('INSERT INTO bob_diagnostic_history VALUES (1)')
            conn.commit()
            try:
                conn.execute('SET TRANSACTION READ ONLY')
                conn.execute("SET LOCAL statement_timeout='3s'")
                # A separate backend holds a visible idle transaction; the
                # probe itself is excluded from activity and age aggregates.
                with psycopg.connect(os.environ['BOB_TEST_DATABASE_URL']) as other:
                    other.execute('SELECT 1')
                    result = d.report(conn)
                    self.assertGreaterEqual(result['activity']['idleInTransaction'], 1)
                    self.assertGreaterEqual(result['activity']['oldestTransactionSeconds'], 0)
                    self.assertEqual(result['activity']['visibilityUnknown'], 0)

                self.assertEqual(result['status'], 'observed')
                self.assertTrue(result['capCountPlan'])
                self.assertEqual(result['cache']['status'], 'observed')
                self.assertGreater(result['cache']['sharedBuffersConfiguredBytes'], 0)
                self.assertGreater(result['cache']['workMemConfiguredBytes'], 0)
                self.assertGreaterEqual(result['cache']['blocksHit'], 0)
                self.assertGreaterEqual(result['cache']['tempBytes'], 0)
                cache = result['cache']
                self.assertGreater(cache['maxConnections'], 0)
                self.assertGreaterEqual(cache['maxParallelWorkersPerGather'], 0)
                self.assertGreater(cache['autovacuumMaxWorkers'], 0)
                self.assertGreater(cache['blockSizeBytes'], 0)
                self.assertGreater(cache['hashMemMultiplier'], 0)
                self.assertGreater(cache['effectiveCacheSizePlannerBytes'], 0)
                self.assertIn(cache['autovacuumWorkMemInherited'], (0, 1))
                self.assertGreater(cache['autovacuumWorkMemEffectiveBytes'], 0)
                if cache['autovacuumWorkMemInherited']:
                    self.assertEqual(cache['autovacuumWorkMemEffectiveBytes'],
                                     cache['maintenanceWorkMemConfiguredBytes'])
                metrics = result['tables'][0]
                for key in ('changesSinceAnalyze', 'insertsSinceVacuum',
                            'sequentialScans', 'indexScans', 'vacuumCount', 'autovacuumCount'):
                    self.assertIsNotNone(metrics[key])
                    self.assertGreaterEqual(metrics[key], 0)
                self.assertEqual(result['tables'][0]['table'], 'bob_diagnostic_history')
                termux = next(row for row in result['tables'] if row['table'] == 'bob_termux_maintenance')
                self.assertGreaterEqual(termux['tupleUpdates'], 0)
                self.assertGreaterEqual(termux['hotUpdates'], 0)
                self.assertIs(result['termuxScalarHeartbeatEnabled'], os.environ.get('BOB_TERMUX_SCALAR_HEARTBEAT') == '1')
                self.assertEqual(conn.execute('SHOW statement_timeout').fetchone()[0], '3s')
                self.assertEqual(conn.execute('SHOW transaction_read_only').fetchone()[0], 'on')
                self.assertEqual(conn.execute('SELECT count(*) FROM bob_diagnostic_history').fetchone()[0], 1)
                conn.rollback()
                # Missing relation makes EXPLAIN fail. The savepoint must
                # restore the timeout and leave the caller usable.
                conn.execute('DROP TABLE bob_diagnostic_history')
                conn.commit()
                conn.execute('SET TRANSACTION READ ONLY')
                conn.execute("SET LOCAL statement_timeout='3s'")
                self.assertEqual(d.report(conn)['status'], 'unavailable')
                self.assertEqual(conn.execute('SHOW statement_timeout').fetchone()[0], '3s')
                self.assertEqual(conn.execute('SELECT 1').fetchone()[0], 1)
                conn.rollback()
            finally:
                conn.rollback()
                conn.execute('DROP SCHEMA ' + schema + ' CASCADE')
                conn.commit()
