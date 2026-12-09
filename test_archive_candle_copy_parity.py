import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import archive_candle_copy_parity as parity
import external_archive_assembler as assembly
from cloudflare_candle_history_bundle import pack
from cloudflare_candle_snapshot_receipt import SnapshotReceipt
from test_cloudflare_candle_history_receipt import sample
from test_cloudflare_candle_delta import NOW


def escaped(value):
    return (value.replace('\\', '\\\\').replace('\t', '\\t')
                 .replace('\n', '\\n').replace('\r', '\\r')).encode()


class SavedCandleCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.rows = sample()
        receipt = SnapshotReceipt('independent-source', now=NOW)
        receipt.add(self.rows)
        self.expected = receipt.result()
        self.pages = [pack(self.rows, now=NOW)]

    def make_zip(self, rows, *, columns=None, encode_payload=json.dumps):
        stage = self.root / 'stage'
        stage.mkdir(exist_ok=True)
        raw = b''.join(b'\t'.join(map(escaped, (
            row['source_key'], str(row['open_time']), row['fingerprint'],
            encode_payload(row['payload']),
            row['recorded_at'].replace('T', ' ').replace('Z', '+00')))) + b'\n'
            for row in rows)
        (stage / '0.copy').write_bytes(raw)
        item = dict(name=parity.TABLE, segment=0, file='0.copy',
                    columns=columns or parity.COLUMNS, bytes=len(raw),
                    rows=len(rows), sha256=hashlib.sha256(raw).hexdigest())
        manifest = dict(version=assembly.VERSION, scope=assembly.SCOPE,
                        evidenceDeleted=False, deletionPermitted=False, restoreVerified=False,
                        sourceDatabase='bob_push_db', sourceSchema='public', postgresVersion=180001,
                        createdAt='2026-12-05T00:00:00+00:00', tables=[item])
        manifest_raw = json.dumps(manifest).encode()
        (stage / 'manifest.json').write_bytes(manifest_raw)
        zip_path = self.root / ('archive-' + hashlib.sha256(raw + manifest_raw).hexdigest() + '.zip')
        result = assembly.assemble(stage, zip_path, hashlib.sha256(manifest_raw).hexdigest())
        return zip_path, result['sha256']

    def compare(self, rows, pages=None, columns=None):
        path, digest = self.make_zip(rows, columns=columns)
        return parity.verify_candle_copy(path, digest, self.expected,
                                         self.pages if pages is None else pages, now=NOW)

    def test_same_original_values_different_copy_order(self):
        result = self.compare(self.rows[::-1])
        self.assertTrue(result['copyValuesMatch'])
        self.assertEqual(result['rows'], len(self.rows))
        self.assertFalse(result['sourceDrainVerified'])
        self.assertFalse(result['restoreVerified'])
        self.assertIsNone(result['sourceCopyAvoidedBytes'])

    def test_late_corrected_timestamp_payload_fingerprint_fail(self):
        for change in ('recorded_at', 'payload', 'fingerprint'):
            rows = copy.deepcopy(self.rows)
            if change == 'recorded_at':
                rows[0][change] = '2026-11-29T20:15:30.123457Z'
            elif change == 'payload':
                rows[0][change]['high'] += 1
            else:
                rows[0][change] = 'a' * 64
            with self.assertRaises(ValueError):
                self.compare(rows)

    def test_duplicate_and_missing_rows_fail(self):
        for rows in (self.rows[:1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                self.compare(rows)

    def test_missing_r2_page_or_wrong_source_schema_fail(self):
        with self.assertRaises(ValueError):
            self.compare(self.rows, pages=[])
        columns = copy.deepcopy(parity.COLUMNS)
        columns[-1][1] = 'text'
        with self.assertRaises(ValueError):
            self.compare(self.rows, columns=columns)

    def test_copy_text_escapes(self):
        for value in ('a\\b', 'a\tb', 'a\nb', 'a\rb'):
            self.assertEqual(parity.copy_field(escaped(value)), value)
        for invalid in (b'\\N', b'\\q', b'\\'):
            with self.assertRaises(ValueError):
                parity.copy_field(invalid)

    def test_distinct_decimal_copy_price_cannot_match_rounded_r2_price(self):
        self.rows[0]['payload']['close'] = 2001.25
        receipt = SnapshotReceipt('independent-source', now=NOW)
        receipt.add(self.rows)
        pages = [pack(self.rows, now=NOW)]

        def verify(literal):
            def encode(payload):
                return json.dumps(payload).replace('2001.25', literal)
            path, sha = self.make_zip(self.rows, encode_payload=encode)
            return parity.verify_candle_copy(path, sha, receipt.result(), pages, now=NOW)

        self.assertTrue(verify('2001.25000')['copyValuesMatch'])
        with self.assertRaises(ValueError):
            verify('2001.250000000000000001')
