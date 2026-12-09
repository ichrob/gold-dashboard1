"""Offline regressions for the existing local product handoff; no real list or ledger."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
import fcntl
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import paper_classic_prepare as prepare

NOW=datetime(2026,12,7,12,tzinfo=timezone.utc)
ISINS=('DE000FG7K275','DE000FB1KP91','DE000FB1AVX7')


def feed(stamp,isin,**extra):
    return dict(listOrigin='degiro-screenshot',listUploadedAt=stamp,products=[
        dict(isin=isin,productDirection='SHORT',currency='EUR',quote={'quoteAt':stamp},isinConfirmed=True)],**extra)


class ClassicProductHandoffTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.seed=feed('2026-12-06T09:00:00+00:00',ISINS[0])
        self.dest=self.root/'products.json'
        self.dest.write_text(prepare.encoded(dict(products=self.seed['products'])))
        (self.root/'writer.lock').touch()
        (self.root/'owner').write_text('synthetic-owner')
        with sqlite3.connect(self.root/'ledger.sqlite3') as db:
            db.execute('CREATE TABLE writer_identity(cohort,owner)')
            db.execute('INSERT INTO writer_identity VALUES(?,?)',(prepare.COHORT,'synthetic-owner'))
        self.ledger_before=(self.root/'ledger.sqlite3').read_bytes()
        self.patch=patch.object(prepare,'ROOT',self.root);self.patch.start();self.addCleanup(self.patch.stop)
        self.seedpatch=patch.object(prepare,'read_verified_export',return_value=({'synthetic':True},self.seed))
        self.seedpatch.start();self.addCleanup(self.seedpatch.stop)

    def import_feed(self,row,**overrides):
        source=self.root/'verified-local.json'
        raw=prepare.encoded(row).encode();source.write_bytes(raw)
        args=dict(expected_sha=hashlib.sha256(raw).hexdigest(),expected_revision=prepare.product_revision(row),now=NOW)
        args.update(overrides)
        return prepare.refresh_products(source,**args)

    def test_verified_update_and_duplicate_keep_exact_product_fields(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        row['products'][0]['providerStatus']='terminated'
        self.assertEqual(self.import_feed(row)['status'],'updated')
        actual=json.loads(self.dest.read_text())
        self.assertEqual(actual['products'],row['products'])
        self.assertEqual(actual['provenance']['sourceAt'],row['listUploadedAt'])
        old=self.dest.read_bytes()
        self.assertEqual(self.import_feed(row)['status'],'duplicate')
        self.assertEqual(self.dest.read_bytes(),old)
        self.assertEqual((self.root/'ledger.sqlite3').read_bytes(),self.ledger_before)

    def test_older_conflicting_hash_revision_or_invalid_list_preserve(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        self.import_feed(row); before=self.dest.read_bytes()
        cases=[(self.seed,{}),(row,{'expected_sha':'0'*64}),(row,{'expected_revision':'0'*64}),
               (feed('2026-12-07T08:30:00+00:00',ISINS[2]),{}),
               (dict(row,products=[dict(row['products'][0],currency='CHF')]),{}),
               (dict(row,products=[row['products'][0],row['products'][0]]),{}),
               (dict(row,listOrigin='unverified'),{}),
               (dict(row,listUploadedAt='2026-12-08T08:30:00+00:00'),{})]
        for entry,options in cases:
            with self.subTest(options=options),self.assertRaises(ValueError):self.import_feed(entry,**options)
            self.assertEqual(self.dest.read_bytes(),before)

    def test_original_correction_chain_and_busy_writer(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        self.import_feed(row)
        correction=feed(row['listUploadedAt'],ISINS[2],listCorrection=dict(at='2026-12-07T08:45:00+00:00',
            previousVersion=prepare.product_revision(row),previousProducts=row['products']))
        before=self.dest.read_bytes()
        with (self.root/'writer.lock').open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.import_feed(correction)
        self.assertEqual(self.dest.read_bytes(),before)
        self.assertEqual(self.import_feed(correction)['status'],'updated')
        self.assertEqual(json.loads(self.dest.read_text())['products'],correction['products'])

    def test_legacy_not_matching_original_is_not_overwritten(self):
        self.dest.write_text(prepare.encoded({'products':[{'isin':ISINS[2]}]}))
        old=self.dest.read_bytes()
        with self.assertRaises(ValueError):self.import_feed(feed('2026-12-07T08:30:00+00:00',ISINS[1]))
        self.assertEqual(self.dest.read_bytes(),old)

    def test_wrong_owner_does_not_replace_existing_list(self):
        (self.root/'owner').write_text('different-synthetic-owner')
        old=self.dest.read_bytes()
        with self.assertRaises(ValueError):self.import_feed(feed('2026-12-07T08:30:00+00:00',ISINS[1]))
        self.assertEqual(self.dest.read_bytes(),old)
        self.assertEqual((self.root/'ledger.sqlite3').read_bytes(),self.ledger_before)

    def test_atomic_replace_failure_and_prepare_rerun_preserve_list(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        self.import_feed(row); old=self.dest.read_bytes()
        with patch.object(prepare.os,'replace',side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):
                self.import_feed(feed('2026-12-07T09:30:00+00:00',ISINS[2]))
        self.assertEqual(self.dest.read_bytes(),old)
        self.assertFalse(list(self.root.glob('.products-*')))
        with patch('builtins.print'):
            prepare.prepare()
        self.assertEqual(self.dest.read_bytes(),old)
        self.assertEqual((self.root/'ledger.sqlite3').read_bytes(),self.ledger_before)

    def test_same_identity_payload_refresh_requires_authenticated_clock_and_predecessor(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        self.import_feed(row)
        older_digest=prepare.digest_bytes(prepare.encoded(row['products']).encode())
        new=dict(row,products=[dict(row['products'][0],quote={'quoteAt':'2026-12-07T08:40:00+00:00'})])
        self.assertEqual(prepare.product_revision(row),prepare.product_revision(new))
        unchanged=self.dest.read_bytes()
        with self.assertRaises(ValueError):
            self.import_feed(new,source_updated_at='2026-12-07T08:41:00+00:00',previous_products_sha=older_digest)
        self.assertEqual(self.dest.read_bytes(),unchanged)
        self.assertEqual(self.import_feed(row,source_updated_at='2026-12-07T08:31:00+00:00')['status'],'updated')
        self.assertEqual(self.import_feed(new,source_updated_at='2026-12-07T08:41:00+00:00',previous_products_sha=older_digest)['status'],'updated')
        stored=self.dest.read_bytes()
        self.assertEqual(json.loads(stored)['products'],new['products'])
        self.assertEqual(self.import_feed(new,source_updated_at='2026-12-07T08:41:00+00:00',previous_products_sha=older_digest)['status'],'duplicate')
        new_digest=prepare.digest_bytes(prepare.encoded(new['products']).encode())
        conflict=dict(row,products=[dict(row['products'][0],currency='CHF')])
        for candidate,clock,pred in [(row,'2026-12-07T08:31:00+00:00',new_digest),
            (conflict,'2026-12-07T08:41:00+00:00',new_digest),
            (conflict,'2026-12-07T08:42:00+00:00',older_digest),
            (conflict,'2026-12-07T08:42:00+00:00',None)]:
            with self.assertRaises(ValueError):
                self.import_feed(candidate,source_updated_at=clock,previous_products_sha=pred)
            self.assertEqual(self.dest.read_bytes(),stored)
        self.assertEqual((self.root/'ledger.sqlite3').read_bytes(),self.ledger_before)

    def test_same_payload_clock_advance_prevents_delayed_conflict(self):
        row=feed('2026-12-07T08:30:00+00:00',ISINS[1])
        self.import_feed(row,source_updated_at='2026-12-07T08:31:00+00:00')
        self.import_feed(row,source_updated_at='2026-12-07T08:45:00+00:00')
        saved=self.dest.read_bytes()
        changed=dict(row,products=[dict(row['products'][0],currency='CHF')])
        digest=prepare.digest_bytes(prepare.encoded(row['products']).encode())
        with self.assertRaises(ValueError):
            self.import_feed(changed,source_updated_at='2026-12-07T08:40:00+00:00',previous_products_sha=digest)
        self.assertEqual(self.dest.read_bytes(),saved)
