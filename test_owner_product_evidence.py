"""Offline projection, original-clock, generation and privacy regressions."""
import copy
import json
import unittest
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import degiro_product_audit as audit
import owner_product_evidence as evidence


NOW = 1796817600000


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def source():
    return dict(listOrigin='degiro-screenshot', listUploadedAt=iso(NOW - 3600000),
                products=[dict(isin='DE000FG4JXV7', productDirection='SHORT')])


def report(*codes):
    return dict(status='ok', lastCheckedAt=iso(NOW), listUploadedAt=source()['listUploadedAt'],
                total=1, items=[dict(isin='DE000FG4JXV7', name='PRIVATE_NAME',
                                    state='incomplete' if codes else 'issuer-evidence-complete', missing=list(codes),
                                    token='PRIVATE_TOKEN', quoteSourceAt=iso(NOW - 120000))])


def source_context(feed=None, written_at=None):
    feed = source() if feed is None else feed
    return dict(evidence.context_from_feed(feed,
                iso(NOW - 3600000) if written_at is None else written_at),
                auditFeedBinding=audit.feed_binding(feed))


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.cache = evidence.EvidenceCache()
        self.context = source_context()

    def put(self, value, *, now=NOW, context=None, feed=None):
        self.cache.observe(self.cache.begin_read(), value,
                           self.context if context is None else context, now, feed=feed)
        return self.cache.snapshot(now)['observation']

    def test_cold_cache_and_exact_original_limits(self):
        result = self.cache.snapshot(NOW)
        self.assertEqual(result['observation'], dict(state='unavailable', reason='not-observed',
            auditAt=None, listAt=None, total=None, blocked=None, codes=[]))
        self.assertEqual(result['limits'], dict(quoteMaxAgeMs=audit.QUOTE_MAX_MS,
            barrierMaxAgeMs=audit.BARRIER_MAX_MS, reportMaxAgeMs=audit.REPORT_MAX_MS))
        self.assertTrue(result['readOnly'])
        self.assertFalse(result['tradeApproved'])
        self.assertEqual(result['source'], 'degiro-product-audit')
        self.assertEqual(result['schemaVersion'], 1)

    def test_timezone_offsets_are_validated_without_normalizing_original_times(self):
        for offset in ('Z', '+00:00', '-00:00', '+01:59', '-01:59', '+23:59', '-23:59'):
            original = '2026-12-09T12:00:00.123456789' + offset
            with self.subTest(offset=offset):
                self.assertIsNotNone(evidence._timestamp(original))
                self.assertEqual(evidence._valid_time(original), original)
        for offset in ('+01:60', '-01:60', '+00:99', '-00:99', '+24:00', '-24:00'):
            original = '2026-12-09T12:00:00' + offset
            with self.subTest(offset=offset):
                self.assertIsNone(evidence._timestamp(original))
                self.assertIsNone(evidence._valid_time(original))
                result = self.put(report('quote') | {'lastCheckedAt': original})
                self.assertEqual(result['reason'], 'invalid-evidence')
                self.assertIsNone(result['auditAt'])

    def test_shared_wire_fixture_matches_real_python_emitter_exactly(self):
        fixture = json.loads((Path(__file__).parent / 'testdata/owner_product_evidence_v1.json').read_text())
        self.assertIs(fixture['synthetic'], True)
        positive = [case for case in fixture['cases'] if case['expectedValid'] is True]
        self.assertEqual(len(positive), 3)
        # The server emits this schema; Android consumes the same file and also
        # rejects its negative wire cases. No extra server input parser is added.
        for case in positive:
            with self.subTest(case=case['id']):
                cache = evidence.EvidenceCache()
                expected = case['ownerProductEvidence']
                observation = expected['observation']
                if observation['state'] == 'observed':
                    codes = [entry['code'] for entry in observation['codes']]
                    raw = dict(status='ok', total=observation['total'],
                               lastCheckedAt=observation['auditAt'],
                               listUploadedAt=observation['listAt'],
                               items=[dict(missing=codes, state='incomplete' if codes else
                                           'issuer-evidence-complete') for _ in range(observation['total'])])
                    context = dict(listUploadedAt=observation['listAt'], listCorrectionAt=None,
                                   feedWrittenAt=observation['listAt'],
                                   feedBinding=audit.feed_binding({}), auditFeedBinding=audit.feed_binding({}))
                    cache.observe(cache.begin_read(), raw, context, case['nowMs'])
                actual = cache.snapshot(case['nowMs'])
                encode = lambda value: json.dumps(value, sort_keys=True, separators=(',', ':'))
                self.assertEqual(encode(actual), encode(expected))
                self.assertLessEqual(len(encode(actual).encode('utf-8')), 3072)

    def test_exact_bounded_codes_counts_and_no_private_report_retention(self):
        raw = report()
        raw['total'] = 12
        raw['items'] *= 12
        raw['items'][0]['missing'] = sorted(evidence.V1_CODES)
        raw['items'][0]['state'] = 'incomplete'
        before = copy.deepcopy(raw)
        seen = self.put(raw)
        self.assertEqual((seen['total'], seen['blocked']), (12, 12))
        self.assertEqual(seen['codes'], [dict(code=c, count=12) for c in sorted(audit.CODES)])
        self.assertEqual(seen['auditAt'], before['lastCheckedAt'])
        self.assertEqual(seen['listAt'], before['listUploadedAt'])
        self.assertEqual(raw, before)
        for value in (json.dumps(self.cache.snapshot(NOW)), repr(self.cache.__dict__)):
            for private in ('PRIVATE_NAME', 'PRIVATE_TOKEN', 'DE000FG4JXV7', 'quoteSourceAt'):
                self.assertNotIn(private, value)
        self.assertLessEqual(len(json.dumps(self.cache.snapshot(NOW)).encode()), 3072)
        seen['codes'].clear()
        self.assertEqual(len(self.cache.snapshot(NOW)['observation']['codes']), 21)

    def test_normalized_item_codes_count_items_not_duplicate_occurrences(self):
        raw = report('quote', 'quote', 'ko')
        raw['items'].append(dict(missing=[], state='issuer-evidence-complete'))
        raw['total'] = 2
        self.assertEqual(self.put(raw)['codes'], [dict(code='ko', count=1), dict(code='quote', count=1)])
        self.assertEqual(self.cache.snapshot(NOW)['observation']['blocked'], 1)
        complete = self.put(report())
        self.assertEqual((complete['blocked'], complete['codes']), (0, []))

    def test_original_inclusive_report_age_and_future_clock(self):
        self.put(report('quote-time'))
        for age, state in ((audit.REPORT_MAX_MS - 1, 'observed'),
                           (audit.REPORT_MAX_MS, 'observed'),
                           (audit.REPORT_MAX_MS + 1, 'unavailable')):
            with self.subTest(age=age):
                result = self.cache.snapshot(NOW + age)['observation']
                self.assertEqual(result['state'], state)
                self.assertEqual(result['auditAt'], iso(NOW))
                if state == 'unavailable':
                    self.assertEqual(result['reason'], 'source-stale')
                    self.assertIsNone(result['blocked'])
                    self.assertEqual(result['codes'], [])
        self.assertEqual(self.cache.snapshot(NOW - 1)['observation']['reason'], 'source-stale')
        self.cache = evidence.EvidenceCache()
        self.assertEqual(self.put(report(), now=NOW - 1)['reason'], 'source-future')

    def test_clock_rollback_cannot_revive_the_same_expired_source_or_a_reread(self):
        for wrong_clock, reason in ((NOW + audit.REPORT_MAX_MS + 1, 'source-stale'),
                                    (NOW - 1, 'source-future'), (float('nan'), 'invalid-evidence')):
            with self.subTest(reason=reason):
                self.cache = evidence.EvidenceCache()
                self.put(report('quote'))
                self.assertEqual(self.cache.snapshot(wrong_clock)['observation']['reason'], reason)
                self.assertEqual(self.cache.snapshot(NOW)['observation']['reason'], reason)
                self.assertEqual(self.put(report('quote'))['reason'], reason)
                newer = report('quote') | {'lastCheckedAt': iso(NOW + 1)}
                self.assertEqual(self.put(newer, now=NOW + 1)['state'], 'observed')
                self.assertEqual(self.cache.snapshot(NOW + 1)['observation']['auditAt'], iso(NOW + 1))

    def test_invalid_unknown_or_inconsistent_evidence_is_never_filtered_to_healthy(self):
        cases = [dict(report(), total=True), dict(report(), total=13),
                 dict(report(), total=2), dict(report(), items=[{}]),
                 report('new-unversioned-code'), report(' quote'), report({'quote': True}),
                 dict(report(), lastCheckedAt='2026-12-09T12:00:00'),
                 dict(report(), lastCheckedAt=NOW), dict(report(), lastCheckedAt=True)]
        for raw in cases:
            with self.subTest(raw=raw):
                result = self.put(raw)
                self.assertEqual(result['state'], 'unavailable')
                self.assertEqual(result['reason'], 'invalid-evidence')
                self.assertIsNone(result['total'])
                self.assertEqual(result['codes'], [])

    def test_generation_mismatch_and_same_time_correction_survive_restart(self):
        self.assertEqual(self.put(dict(report(), listUploadedAt=iso(NOW - 7200000)))['reason'],
                         'generation-mismatch')
        changed = source() | {'listCorrection': {'at': iso(NOW + 1), 'private': 'NOT_RETAINED'}}
        context = source_context(changed)
        self.assertEqual(set(context), {'listUploadedAt', 'listCorrectionAt', 'feedWrittenAt',
                                       'feedBinding', 'auditFeedBinding'})
        self.assertNotIn('NOT_RETAINED', repr(context))
        # A brand-new cache has no process epoch/barrier, but uses the persisted
        # original correction clock from the exact same-generation feed read.
        self.cache = evidence.EvidenceCache()
        self.assertEqual(self.put(report(), context=context, now=NOW + 2)['reason'], 'generation-changed')
        new_audit = report() | {'lastCheckedAt': iso(NOW + 2)}
        self.assertEqual(self.put(new_audit, context=context, now=NOW + 2)['state'], 'observed')
        for correction in ({}, {'at': None}, {'at': 'not-a-clock'}, False):
            context = source_context(source() | {'listCorrection': correction})
            self.assertEqual(self.put(report(), context=context)['reason'], 'invalid-evidence')

    def test_persisted_feed_write_clock_blocks_same_generation_sync_after_restart(self):
        # sync can keep the same timestamp/ISINs while changing other list fields.
        # The existing synced_at column is a private bound, never a source clock
        # in the public metadata. No in-process invalidation survives here.
        written_at = iso(NOW + 1)
        context = source_context(written_at=written_at)
        self.cache = evidence.EvidenceCache()
        result = self.put(report(), context=context, now=NOW + 2)
        self.assertEqual(result['reason'], 'generation-changed')
        self.assertNotIn(written_at, json.dumps(self.cache.snapshot(NOW + 2)))
        self.assertNotIn('feedWrittenAt', json.dumps(self.cache.snapshot(NOW + 2)))
        self.assertEqual(result['auditAt'], iso(NOW))
        later = report() | {'lastCheckedAt': iso(NOW + 2)}
        self.assertEqual(self.put(later, context=context, now=NOW + 2)['state'], 'observed')

    def test_post_commit_barrier_blocks_new_reads_of_old_same_generation_audit(self):
        self.put(report('quote'))
        old_ticket = self.cache.begin_read()
        self.cache.invalidate(NOW + 1)
        self.cache.observe(old_ticket, report(), self.context, NOW + 2)
        self.assertEqual(self.cache.snapshot(NOW + 2)['observation']['reason'], 'generation-changed')
        self.assertEqual(self.put(report(), now=NOW + 2)['reason'], 'generation-changed')
        newer = report() | {'lastCheckedAt': iso(NOW + 1)}
        self.assertEqual(self.put(newer, now=NOW + 2)['state'], 'observed')

    def test_reverse_completion_cannot_clobber_later_reader(self):
        first, second = self.cache.begin_read(), self.cache.begin_read()
        self.cache.observe(second, report('ko'), self.context, NOW)
        self.cache.observe(first, report('quote'), self.context, NOW)
        self.assertEqual(self.cache.snapshot(NOW)['observation']['codes'], [dict(code='ko', count=1)])

    def test_optional_projection_exception_becomes_unavailable_and_releases_lock(self):
        self.put(report())
        with patch.object(evidence, '_project', side_effect=RuntimeError('PRIVATE_ERROR')):
            result = self.put(report('quote'))
        self.assertEqual(result['reason'], 'invalid-evidence')
        self.assertNotIn('PRIVATE_ERROR', repr(result))
        self.assertTrue(self.cache._lock.acquire(blocking=False))
        self.cache._lock.release()
        self.assertEqual(self.put(report())['state'], 'observed')

    def test_existing_research_compatibility_preserves_source_and_quote_clocks_without_io(self):
        raw = report('venue', 'quote-time')
        before = copy.deepcopy(raw)
        with patch('public_product_terms.open_public_page', side_effect=AssertionError('network')):
            result = self.put(raw, feed=source())
        self.assertEqual(result['codes'], [dict(code='quote-time', count=1)])
        self.assertEqual(result['auditAt'], raw['lastCheckedAt'])
        self.assertEqual(raw, before)

    def test_incomplete_unknown_or_contradictory_states_never_imply_zero_blockades(self):
        for state, codes in (('incomplete', []), ('new-state', []),
                             ('issuer-evidence-complete', ['quote']), ('terminated', []),
                             ('excluded-factor', [])):
            raw = report(*codes)
            raw['items'][0]['state'] = state
            self.assertEqual(self.put(raw)['reason'], 'invalid-evidence')
        # The existing pure view can remove venue without issuerVerified proof
        # while retaining incomplete. Do not invent a complete audit from that.
        self.assertEqual(self.put(report('venue'), feed=source())['reason'], 'invalid-evidence')

    def test_invalid_local_clock_or_constants_do_not_make_snapshot_healthy(self):
        self.put(report())
        for clock in (float('nan'), float('inf'), True, 'now'):
            self.assertEqual(self.cache.snapshot(clock)['observation']['reason'], 'invalid-evidence')
        with patch.object(audit, 'REPORT_MAX_MS', True), patch.object(evidence, '_cache', self.cache):
            original = {'ok': True}
            self.assertIs(evidence.attach(original), original)
        self.cache.invalidate(float('nan'))
        self.assertEqual(self.put(report())['reason'], 'generation-changed')

    def test_source_context_adds_no_query_or_changed_default_report(self):
        feed = source() | {'listCorrection': {'at': iso(NOW - 1), 'previousProducts': ['PRIVATE']}}
        raw = report('quote') | {audit._FEED_BINDING_KEY: audit.feed_binding(feed)}
        statements = []

        class Connection:
            def transaction(self): return nullcontext()
            def execute(self, sql):
                statements.append(sql)
                if sql == 'SELECT payload,checked_at FROM bob_degiro_product_audit WHERE id=1':
                    return type('Cursor', (), {'fetchone': lambda _: (raw, iso(NOW))})()
                if sql in ('SELECT payload FROM bob_paper_products WHERE id=1',
                           'SELECT payload,synced_at FROM bob_paper_products WHERE id=1'):
                    return type('Cursor', (), {'fetchone': lambda _: (feed, iso(NOW - 2))})()
                raise AssertionError('Additional SQL')

        with patch('android_observations.research_summary', return_value={}), \
                patch('product_list_study.summaries', return_value={}):
            original = audit.read(Connection(), NOW)
            queries = list(statements)
            statements.clear()
            context = {}
            result = audit.read(Connection(), NOW, source_context=context)
        self.assertEqual(result, original)
        self.assertEqual([s.replace(',synced_at', '') for s in statements], queries)
        self.assertEqual(len(queries), 2)
        self.assertEqual(context, dict(listUploadedAt=feed['listUploadedAt'],
                                      listCorrectionAt=iso(NOW - 1), feedWrittenAt=iso(NOW - 2),
                                      feedBinding=audit.feed_binding(feed), auditFeedBinding=audit.feed_binding(feed)))
        with patch('android_observations.research_summary', return_value={}), \
                patch('product_list_study.summaries', return_value={}), \
                patch.object(evidence, 'context_from_feed', side_effect=RuntimeError('optional')):
            failed_context = {}
            self.assertEqual(audit.read(Connection(), NOW, source_context=failed_context), original)
        self.assertEqual(self.put(original, context=failed_context)['reason'], 'invalid-evidence')


class PrivateFeedBindingTests(unittest.TestCase):
    def test_fingerprint_is_streamed_bounded_and_byte_identical_to_canonical_source(self):
        import hashlib
        original = source() | {'references': [{'label': 'ö\\\n' * 1000, 'number': 1.0}]}
        canonical = json.dumps(original, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=False, allow_nan=False).encode('utf-8')
        expected = 'sha256-v1:' + hashlib.sha256(b'bob-product-feed-v1\0' + canonical).hexdigest()
        self.assertEqual(audit.feed_binding(original), expected)
        for oversized in ({'text': 'a' * (audit._FEED_BINDING_MAX_BYTES + 1)},
                          {'text': '\x00' * (audit._FEED_BINDING_MAX_BYTES // 6 + 1)},
                          {'items': [0] * (audit._FEED_BINDING_MAX_NODES + 1)}):
            with self.subTest(kind=next(iter(oversized))), \
                    patch.object(json.JSONEncoder, 'iterencode', side_effect=AssertionError('Large encoding')):
                # Reject before a JSON encoder allocates an oversized token or
                # sorted key list. Only diagnostic binding is unavailable.
                self.assertIsNone(audit.feed_binding(oversized))
        deep = {}
        for _ in range(34):
            deep = {'child': deep}
        self.assertIsNone(audit.feed_binding(deep))

    def test_binding_uses_original_values_and_array_order_but_not_object_key_order(self):
        original = source() | {'references': [{'a': 1, 'b': 'ö'}]}
        reordered = dict(reversed(list(original.items())))
        reordered['references'] = [{'b': 'ö', 'a': 1}]
        binding = audit.feed_binding(original)
        self.assertTrue(audit.valid_feed_binding(binding))
        self.assertEqual(binding, audit.feed_binding(reordered))
        changed = copy.deepcopy(original)
        changed['products'][0]['productDirection'] = 'LONG'
        self.assertNotEqual(binding, audit.feed_binding(changed))
        original['references'] += [{'a': 2}]
        changed = dict(original, references=list(reversed(original['references'])))
        self.assertNotEqual(audit.feed_binding(original), audit.feed_binding(changed))
        for malformed in (None, {'value': float('nan')}, {'value': object()}):
            self.assertIsNone(audit.feed_binding(malformed))

    def test_long_transaction_timestamp_cannot_substitute_for_exact_feed_binding(self):
        old_feed = source()
        # The writer starts before the old audit, then changes another product
        # field and commits afterwards, keeping both the list time and ISIN set.
        # All apparent source times pass; only exact original input identity can
        # distinguish them after a process restart.
        new_feed = copy.deepcopy(old_feed)
        new_feed['products'][0]['productDirection'] = 'LONG'
        context = source_context(new_feed, iso(NOW - 1000))
        context['auditFeedBinding'] = audit.feed_binding(old_feed)
        cache = evidence.EvidenceCache()
        cache.observe(cache.begin_read(), report('quote'), context, NOW + 1)
        self.assertEqual(cache.snapshot(NOW + 1)['observation']['reason'], 'generation-changed')
        context['auditFeedBinding'] = audit.feed_binding(new_feed)
        cache.observe(cache.begin_read(), report('quote'), context, NOW + 1)
        self.assertEqual(cache.snapshot(NOW + 1)['observation']['state'], 'observed')
        context['auditFeedBinding'] = None  # Pre-feature audit is not rebound by a read.
        cache.observe(cache.begin_read(), report('quote'), context, NOW + 1)
        self.assertEqual(cache.snapshot(NOW + 1)['observation']['reason'], 'audit-unavailable')

    def test_legacy_binding_is_written_once_then_original_dedup_and_default_report_are_preserved(self):
        from types import SimpleNamespace
        from test_degiro_product_audit import feed, provider, NOW as audit_now, ISIN
        original_feed = feed()
        original_report = audit.build(original_feed, {ISIN: provider()}, audit_now)

        class Database:
            def __init__(self):
                self.payload = audit.storage_report(original_report)
                self.checked = iso(audit_now)
                self.calls = []
            def execute(self, sql, args=()):
                self.calls.append(sql)
                if sql.startswith('SELECT payload,checked_at FROM bob_degiro_product_audit'):
                    return SimpleNamespace(fetchone=lambda: (copy.deepcopy(self.payload), self.checked))
                if sql.startswith('INSERT INTO bob_degiro_product_audit'):
                    self.payload = json.loads(args[0])
                elif not sql.startswith('UPDATE bob_degiro_product_audit SET checked_at=NOW()'):
                    raise AssertionError('Additional audit query')
                self.checked = iso(audit_now + 1000)

        database = Database()
        def attached(conn, original, now):
            # A synthetic enrichment proves that a changing attach-time value
            # is not hashed. The real input and its original clocks stay intact.
            return dict(original, runtimeOnly=now.isoformat())
        with patch('broker_venue_evidence.attach', side_effect=attached), \
                patch('product_repair_learning.install'):
            first = audit.store(database, original_feed, {ISIN: provider()}, audit_now + 1000)
            self.assertNotIn(audit._FEED_BINDING_KEY, first)
            self.assertEqual(database.payload[audit._FEED_BINDING_KEY], audit.feed_binding(original_feed))
            first_durable = copy.deepcopy(database.payload)
            second = audit.store(database, original_feed, {ISIN: provider()}, audit_now + 2000)
            self.assertEqual(database.payload, first_durable)
            self.assertEqual(sum(s.startswith('INSERT ') for s in database.calls), 1)
            self.assertEqual(sum(s.startswith('UPDATE ') for s in database.calls), 1)
            # The worker already loaded previous; its separate private context
            # must avoid a second query and a per-interval JSONB/TOAST rewrite.
            context = {}
            previous = audit.load(database, audit_now + 2000, source_context=context)
            database.calls.clear()
            third = audit.store(database, original_feed, {ISIN: provider()}, audit_now + 3000,
                                previous=previous, previous_source_context=context)
            self.assertEqual(database.calls, ['UPDATE bob_degiro_product_audit SET checked_at=NOW() WHERE id=1'])
            self.assertEqual(database.payload, first_durable)
            self.assertEqual(audit.storage_identity(first), audit.storage_identity(second))
            self.assertEqual(audit.storage_identity(second), audit.storage_identity(third))
            self.assertEqual(audit.storage_identity(first_durable), audit.storage_identity(first))
            # A changed original reference may leave all audit decisions equal;
            # it still requires a new, correctly bound durable payload.
            changed = dict(original_feed, references=[{'original': 'changed-source'}])
            database.calls.clear()
            audit.store(database, changed, {ISIN: provider()}, audit_now + 4000,
                        previous=previous, previous_source_context=context)
            self.assertEqual(sum(s.startswith('INSERT ') for s in database.calls), 1)
            self.assertEqual(database.payload[audit._FEED_BINDING_KEY], audit.feed_binding(changed))
            with patch.object(audit, 'feed_binding', side_effect=RuntimeError('optional')):
                unbound = audit.store(database, changed, {ISIN: provider()}, audit_now + 5000)
            self.assertNotIn(audit._FEED_BINDING_KEY, database.payload)
            self.assertEqual(unbound['status'], 'ok')
            oversized = dict(changed, references=['x' * (audit._FEED_BINDING_MAX_BYTES + 1)])
            unbound = audit.store(database, oversized, {ISIN: provider()}, audit_now + 6000)
            self.assertNotIn(audit._FEED_BINDING_KEY, database.payload)
            self.assertEqual(unbound['status'], 'ok', 'Diagnostic bounds must never reject original audit policy')
        for value in (first, second, third, previous, audit.load(database, audit_now + 4000),
                      audit.runtime_report(database.payload, database.checked, audit_now + 4000)):
            self.assertNotIn(audit._FEED_BINDING_KEY, value)
            self.assertNotIn('sha256-v1:', json.dumps(value))
        self.assertEqual(original_feed, feed())


class PostgreSQLFeedBindingTests(unittest.TestCase):
    def test_old_writer_transaction_commits_after_audit_and_restart_keeps_binding_closed(self):
        import os
        import time
        import uuid
        from contextlib import contextmanager
        url = os.environ.get('BOB_TEST_DATABASE_URL')
        if not url:
            self.skipTest('CI PostgreSQL not configured')
        import psycopg
        schema = 'product_binding_' + uuid.uuid4().hex
        with psycopg.connect(url) as admin:
            admin.execute('CREATE SCHEMA ' + schema)

        @contextmanager
        def connect():
            with psycopg.connect(url) as conn:
                conn.execute('SET search_path TO ' + schema)
                yield conn

        original = source()
        try:
            with connect() as conn:
                conn.execute('CREATE TABLE bob_paper_products (id integer PRIMARY KEY, payload jsonb NOT NULL, synced_at timestamptz NOT NULL DEFAULT now())')
                conn.execute('CREATE TABLE bob_degiro_product_audit (id integer PRIMARY KEY, payload jsonb NOT NULL, checked_at timestamptz NOT NULL DEFAULT now())')
                conn.execute('INSERT INTO bob_paper_products(id,payload) VALUES (1,%s::jsonb)', (json.dumps(original),))
            with connect() as writer:
                # The write transaction's NOW() really predates a different
                # transaction's completed audit, despite its later commit.
                writer_time = writer.execute('SELECT now()').fetchone()[0]
                with connect() as auditor:
                    original_read = auditor.execute('SELECT payload FROM bob_paper_products WHERE id=1').fetchone()[0]
                    with patch('broker_venue_evidence.attach', return_value=original_read), \
                            patch.object(audit, 'build', return_value=report('quote')), \
                            patch('product_repair_learning.install'):
                        audit.store(auditor, original_read, {}, time.time() * 1000)
                    audit_time = auditor.execute('SELECT checked_at FROM bob_degiro_product_audit WHERE id=1').fetchone()[0]
                self.assertLess(writer_time, audit_time)
                changed = copy.deepcopy(original_read)
                changed['products'][0]['productDirection'] = 'LONG'
                writer.execute('UPDATE bob_paper_products SET payload=%s::jsonb,synced_at=now() WHERE id=1',
                               (json.dumps(changed),))
                writer.commit()
            context = {}
            with connect() as conn, patch('android_observations.research_summary', return_value={}), \
                    patch('product_list_study.summaries', return_value={}):
                saved = audit.read(conn, time.time() * 1000, source_context=context)
            self.assertEqual(context['feedWrittenAt'], writer_time.isoformat())
            self.assertEqual(saved['lastCheckedAt'], audit_time.isoformat())
            self.assertEqual(context['auditFeedBinding'], audit.feed_binding(original_read))
            self.assertEqual(context['feedBinding'], audit.feed_binding(changed))
            self.assertNotIn(audit._FEED_BINDING_KEY, saved)
            restarted = evidence.EvidenceCache()
            restarted.observe(restarted.begin_read(), saved, context)
            result = restarted.snapshot()['observation']
            self.assertEqual(result['reason'], 'generation-changed')
            self.assertIsNone(result['blocked'])
        finally:
            with psycopg.connect(url) as admin:
                admin.execute('DROP SCHEMA ' + schema + ' CASCADE')


if __name__ == '__main__':
    unittest.main()
