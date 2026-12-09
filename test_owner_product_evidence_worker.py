"""Exercise existing worker/importer prefixes offline, with no simulator IO."""
import copy
import unittest
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import handset_list_worker
import owner_product_evidence as evidence
import paper_simulation
from test_owner_product_evidence import NOW, iso, report, source, source_context


class StopWorker(BaseException):
    pass


class WorkerEvidenceTests(unittest.TestCase):
    def worker_case(self, *, fallback=False, commit_error=False, stop_at_quote=False,
                    projection_error=False):
        cache = evidence.EvidenceCache()
        cache.observe(cache.begin_read(), report('ko'), source_context(), NOW)
        events, statements = [], []
        feed = source()
        saved = report('venue', 'quote-time')
        original = copy.deepcopy((feed, saved))
        owner = self

        class Connection:
            active = False
            def transaction(self): return nullcontext()
            def commit(self):
                if commit_error:
                    raise ValueError('Synthetic commit rollback')
                events.append('commit')
            def execute(self, sql, args=()):
                statements.append(sql)
                owner.assertFalse(cache._lock.locked(), 'Cache lock cannot enclose database IO')
                if sql == 'SELECT pg_try_advisory_xact_lock(72610408)':
                    row = (True,)
                elif sql == 'SELECT payload,synced_at FROM bob_paper_products WHERE id=1':
                    row = None if fallback else (feed, iso(NOW - 3600000))
                elif sql.startswith('SELECT selection_evidence FROM'):
                    row = (feed,)
                elif sql == "SELECT to_regclass('bob_handset_planning')":
                    row = (None,)
                elif sql == 'SELECT payload,checked_at FROM bob_degiro_product_audit WHERE id=1':
                    row = (saved | {evidence.audit._FEED_BINDING_KEY: evidence.audit.feed_binding(feed)}, iso(NOW))
                elif sql.startswith(('SAVEPOINT ', 'RELEASE SAVEPOINT ')):
                    row = None
                else:
                    raise AssertionError('Additional worker SQL')
                return SimpleNamespace(fetchone=lambda: row)

        connection = Connection()
        @contextmanager
        def database():
            connection.active = True
            events.append('enter')
            try:
                yield connection
            finally:
                connection.active = False
                events.append('exit')

        def invalidate():
            self.assertFalse(connection.active)
            self.assertIn('commit', events)
            self.assertEqual(events[-1], 'exit')
            events.append('invalidate')
            cache.invalidate(NOW + 1)

        patches = [
            patch.object(evidence, '_cache', cache),
            patch.object(evidence, '_clock', return_value=NOW),
            patch.object(evidence, 'invalidate', side_effect=invalidate),
            patch.dict('os.environ', {'BOB_SIMULATION_PAUSED': '1'}),
            patch.object(paper_simulation, '_latest', {'synthetic': True}),
            patch.object(paper_simulation, '_bundle_ready', MagicMock(
                wait=MagicMock(side_effect=[None, StopWorker()]))),
            patch.object(paper_simulation, 'time', SimpleNamespace(time=lambda: NOW / 1000)),
            patch('background_push.degiro_session', return_value='trading'),
            patch('paper_family_marker.batch', side_effect=lambda: nullcontext()),
            patch('paper_simulation.rule_learning.policy', return_value={}),
            patch('ranking_lifecycle.active_isins', return_value=[]),
            patch('product_audit_external.submit_committed'),
            patch('paper_simulation.sync', return_value={'ok': True, 'products': 10}),
            patch('paper_simulation.newer_queued_paper_bundle', side_effect=lambda b, *_: b),
            patch('paper_simulation.analyze_latest_bundle', side_effect=lambda b, *_: (b, {'ready': False})),
            patch('degiro_product_audit.store'),
            patch('handset_planning.tick'),
            patch('ranking_learning.policy', return_value={}),
            patch('product_precision.capture'),
            patch('ranking_lifecycle.tick'),
        ]
        with __import__('contextlib').ExitStack() as stack:
            for context in patches:
                stack.enter_context(context)
            install = stack.enter_context(patch('product_repair_learning.install'))
            observe = stack.enter_context(patch.object(evidence, 'observe_loaded', wraps=evidence.observe_loaded))
            quotes = stack.enter_context(patch.object(paper_simulation, 'quote_cache',
                side_effect=StopWorker() if stop_at_quote else None, return_value={}))
            if projection_error:
                stack.enter_context(patch.object(evidence, projection_error, side_effect=RuntimeError('synthetic')))
            with self.assertRaises(StopWorker):
                paper_simulation._worker(database)
        self.assertEqual((feed, saved), original)
        install.assert_called_once_with(saved, NOW)
        self.assertGreaterEqual(quotes.call_count, 1, 'Optional projection cannot interrupt the quote path')
        self.assertEqual(observe.call_count, 0 if fallback else 1)
        return cache.snapshot(NOW + 2)['observation'], events, statements

    def test_optional_projection_error_never_clears_learning_or_prevents_original_quote_path(self):
        for failure in ('_project', 'context_from_feed'):
            with self.subTest(optional_failure=failure):
                result, events, sql = self.worker_case(stop_at_quote=True, projection_error=failure)
                self.assertEqual(result['reason'], 'invalid-evidence')
                self.assertEqual(events, ['enter', 'exit'])
                self.assertEqual(len(sql), 4)
                self.assertEqual(sum('bob_degiro_product_audit' in s for s in sql), 1)
                self.assertEqual(sum('bob_paper_products' in s for s in sql), 1)

    def test_worker_reuses_prior_committed_audit_with_compatibility_not_new_store(self):
        result, events, _ = self.worker_case()
        self.assertEqual(result['codes'], [dict(code='quote-time', count=1)])
        self.assertEqual(result['auditAt'], iso(NOW))
        self.assertEqual(events, ['enter', 'commit', 'exit'])

    def test_fallback_feed_is_never_published_and_only_successful_commit_invalidates(self):
        result, events, _ = self.worker_case(fallback=True)
        self.assertEqual(result['reason'], 'generation-changed')
        self.assertEqual(events, ['enter', 'commit', 'exit', 'invalidate'])
        result, events, _ = self.worker_case(fallback=True, commit_error=True)
        self.assertEqual(result['state'], 'observed')
        self.assertEqual(result['codes'], [dict(code='ko', count=1)])
        self.assertEqual(events, ['enter', 'exit'])

    def test_importer_invalidation_is_post_commit_only_for_actually_synced_feed(self):
        parsed = {'items': [{'isin': str(n)} for n in range(10)], 'evidence': {'products': []}}
        for preserved, rollback in ((False, False), (True, False), (False, True)):
            with self.subTest(preserved=preserved, rollback=rollback):
                events = []
                class Connection:
                    def execute(self, sql, args=()):
                        events.append('select' if sql.startswith('SELECT') else 'update')
                        return SimpleNamespace(fetchone=lambda: (None,))
                    def commit(self):
                        if rollback:
                            raise ValueError('Synthetic commit rollback')
                        events.append('commit')
                @contextmanager
                def database():
                    events.append('enter')
                    try:
                        yield Connection()
                    finally:
                        events.append('exit')
                def invalidate():
                    self.assertEqual(events[-1], 'exit')
                    self.assertIn('commit', events)
                with patch('paper_simulation.sync', return_value=dict(ok=True, products=10, preserved=preserved)), \
                        patch.object(evidence, 'invalidate', side_effect=invalidate) as changed:
                    if rollback:
                        with self.assertRaises(ValueError):
                            handset_list_worker.persist_parsed(database, 'a' * 32, parsed)
                    else:
                        self.assertEqual(handset_list_worker.persist_parsed(database, 'a' * 32, parsed),
                                         'superseded' if preserved else 'synced')
                self.assertEqual(changed.call_count, 0 if preserved or rollback else 1)


if __name__ == '__main__':
    unittest.main()
