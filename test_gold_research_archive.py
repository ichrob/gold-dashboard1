import unittest
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from psycopg.pq import TransactionStatus
import gold_research_archive as reader
from test_gold_intraday_research import bars


class FakeConnection:
    def __init__(self, records, status=TransactionStatus.IDLE):
        self.info=SimpleNamespace(transaction_status=status)
        self.records=records
        self.calls=[]

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=None):
        self.calls.append((sql,params))
        return SimpleNamespace(fetchall=lambda:self.records)


class ArchiveTest(unittest.TestCase):
    def test_read_only_and_ambiguity(self):
        raw=bars(5)
        records=[(b["openTime"],b) for b in reversed(raw)]
        records.insert(2,records[1])
        conn=FakeConnection(records)
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        import candle_reliability
        with patch.object(candle_reliability,"validated",side_effect=lambda key,rows,now:rows):
            result,evidence=reader.read_rows(conn,as_of=now,limit=5)
        self.assertTrue(evidence["clipped"])
        self.assertEqual(evidence["ambiguousClocks"],1)
        self.assertEqual([b["openTime"] for b in result],[60000,120000,240000])
        self.assertEqual(conn.calls[0][0],"SET TRANSACTION READ ONLY")
        self.assertEqual(conn.calls[-1][1][-1],6)
        self.assertFalse(evidence["historicalAvailabilityVerified"])
        self.assertEqual(conn.calls[-1][1][0],"biquote/1m")
        self.assertEqual(evidence["referenceKind"],"broker_XAU_USD_not_verified_spot")

    def test_active_transaction_rejected(self):
        conn=FakeConnection([],TransactionStatus.INTRANS)
        with self.assertRaises(ValueError):
            reader.read_rows(conn,as_of=datetime(2026,1,1,tzinfo=timezone.utc))
        self.assertEqual(conn.calls,[])

    def test_limit_and_naive_cutoff(self):
        conn=FakeConnection([])
        with self.assertRaises(ValueError):
            reader.read_rows(conn,as_of=datetime(2026,1,1))
        with self.assertRaises(ValueError):
            reader.read_rows(conn,as_of=datetime(2026,1,1,tzinfo=timezone.utc),limit=8401)


if __name__=="__main__":
    unittest.main()
