import os
import unittest
import uuid
from unittest.mock import patch


@unittest.skipUnless(os.environ.get('BOB_TEST_DATABASE_URL'), 'CI PostgreSQL integration')
class OriginalDeliveryTests(unittest.TestCase):
    def test_transaction_retry_and_external_ack(self):
        import psycopg
        from psycopg import sql
        import candle_reliability as candles
        from candle_original_delivery import drain

        url = os.environ['BOB_TEST_DATABASE_URL']
        schema = 'candle_delivery_' + uuid.uuid4().hex
        with psycopg.connect(url, autocommit=True) as control:
            control.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            def connect():
                return psycopg.connect(url, options='-c search_path=' + schema)
            try:
                with connect() as c:
                    candles.init(c)
                row = dict(openTime=1767225600000, open=5, close=6, high=8, low=4,
                           source=candles.SOURCES['xaus'],instrument='XAU/USD',
                           isOpen=False,providerIsOpen=False)
                def write(conn, close):
                    candles.handle(conn, 'write', {'key':'xaus/1h', 'rows':[dict(row, close=close)]})
                with patch.dict(os.environ, BOB_SOURCE_D1_TOKEN='test'):
                    with connect() as c:
                        write(c, 7)
                        c.rollback()
                    with connect() as c:
                        write(c, 6)
                    with connect() as c:
                        write(c, 7)
                    with connect() as c:
                        write(c, 7)
                def pending():
                    with connect() as c:
                        return c.execute('SELECT count(*) FROM bob_xaus_h1_pending_originals').fetchone()[0]
                self.assertEqual(pending(), 2)
                def unavailable(_):
                    raise TimeoutError
                with self.assertRaises(TimeoutError):
                    drain(connect, unavailable)
                self.assertEqual(pending(), 2)
                delivered = []
                drain(connect, delivered.extend)
                self.assertEqual(pending(), 0)
                self.assertEqual({r['payload']['close'] for r in delivered}, {6, 7})
                self.assertEqual(len({r['fingerprint'] for r in delivered}), 2)
                with connect() as c:
                    self.assertEqual(c.execute('SELECT count(*) FROM bob_candle_evidence').fetchone()[0], 2)
            finally:
                control.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
