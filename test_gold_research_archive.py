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
        if "SELECT open_time,fingerprint FROM bob_candle_evidence" in sql:
            result=[(clock,fingerprint) for clock,fingerprint,_ in self.records]
        elif "WITH requested AS" in sql:
            requested=list(zip(params[0],params[1]))
            by_key={(clock,fingerprint):(clock,fingerprint,payload)
                    for clock,fingerprint,payload in self.records}
            result=[by_key[key] for key in requested if key in by_key]
        else:
            result=[]
        return SimpleNamespace(fetchall=lambda:result)


class ArchiveTest(unittest.TestCase):
    def test_read_only_and_ambiguity(self):
        raw=bars(5)
        records=[(b["openTime"],"fp-"+str(i),b)
                 for i,b in enumerate(reversed(raw))]
        duplicate=(records[1][0],"fp-duplicate",records[1][2])
        records.insert(2,duplicate)
        conn=FakeConnection(records)
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        import candle_reliability
        with patch.object(candle_reliability,"validated",side_effect=lambda key,rows,now:rows):
            result,evidence=reader.read_rows(conn,as_of=now,limit=5)
        self.assertTrue(evidence["clipped"])
        self.assertEqual(evidence["ambiguousClocks"],1)
        self.assertEqual([b["openTime"] for b in result],[60000,120000,240000])
        self.assertEqual(conn.calls[0][0],"SET TRANSACTION READ ONLY")
        key_calls=[call for call in conn.calls
                   if "SELECT open_time,fingerprint FROM bob_candle_evidence" in call[0]]
        payload_calls=[call for call in conn.calls if "WITH requested AS" in call[0]]
        self.assertEqual(key_calls[0][1][-1],6)
        self.assertNotIn("payload",key_calls[0][0])
        self.assertEqual(len(payload_calls),1)
        self.assertLessEqual(len(payload_calls[0][1][0]),reader.PAYLOAD_PAGE)
        self.assertFalse(evidence["historicalAvailabilityVerified"])
        self.assertEqual(key_calls[0][1][0],"biquote/1m")
        self.assertEqual(evidence["referenceKind"],"broker_XAU_USD_not_verified_spot")

    def test_payloads_are_read_in_exact_bounded_pages(self):
        raw=bars(reader.PAYLOAD_PAGE+3)
        records=[(b["openTime"],"fp-"+str(i),b)
                 for i,b in enumerate(reversed(raw))]
        conn=FakeConnection(records)
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        import candle_reliability
        with patch.object(candle_reliability,"validated",side_effect=lambda key,rows,now:rows):
            result,evidence=reader.read_rows(conn,as_of=now,limit=len(raw))
        payload_calls=[call for call in conn.calls if "WITH requested AS" in call[0]]
        self.assertEqual(len(payload_calls),2)
        self.assertEqual([len(call[1][0]) for call in payload_calls],
                         [reader.PAYLOAD_PAGE,3])
        self.assertEqual(len(result),len(raw))
        self.assertFalse(evidence["clipped"])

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
