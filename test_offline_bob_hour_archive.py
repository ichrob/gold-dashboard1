import unittest

from offline_bob_hour_archive import HOUR, recover_original_hours
from candle_reliability import SOURCES

START = 500000 * HOUR
NOW = START + 8 * HOUR
HASH = "a" * 64
OTHER_HASH = "b" * 64


def bar(clock, **patch):
    return dict(dict(openTime=clock, open=2000, high=2010, low=1990,
                     close=2005, instrument="XAU/USD", isOpen=False,
                     providerIsOpen=False, source=SOURCES["biquote"]), **patch)


class ArchiveConn:
    def __init__(self, by_clock):
        self.by_clock = by_clock
        self.calls = []

    def execute(self, sql, params):
        self.calls.append((sql, params))
        self.assert_read_only(sql)
        return self

    def assert_read_only(self, sql):
        assert sql.strip().startswith("SELECT")
        assert "source_key=%s AND open_time=%s" in sql
        assert "LIMIT 2" in sql
        assert "encode(sha256(convert_to(payload::text,'UTF8')),'hex')" in sql

    def fetchall(self):
        return self.by_clock.get(self.calls[-1][1][1], [])


class ExactArchiveTests(unittest.TestCase):
    def test_original_and_provenance(self):
        c = ArchiveConn({START: [(START, bar(START), HASH, HASH)]})
        result = recover_original_hours(c, "biquote/1h", [START], now_ms=NOW)
        self.assertTrue(result["complete"])
        self.assertFalse(result["tradeApproved"])
        self.assertEqual(result["recovered"][0]["bar"], bar(START))
        self.assertEqual(result["recovered"][0]["fingerprint"], HASH)
        self.assertEqual(len(c.calls), 1)

    def test_missing_ambiguous_and_invalid_are_distinct(self):
        a, b, c = START, START+HOUR, START+2*HOUR
        conn = ArchiveConn({b: [(b, bar(b), HASH, HASH), (b, bar(b, close=2006), OTHER_HASH, OTHER_HASH)],
                            c: [(c, bar(c, providerIsOpen=True), HASH, HASH)]})
        result = recover_original_hours(conn, "biquote/1h", [a,b,c], now_ms=NOW)
        self.assertEqual(result["missingClocks"], [a])
        self.assertEqual(result["ambiguousClocks"], [b])
        self.assertEqual(result["invalidClocks"], [c])
        self.assertFalse(result["complete"])
        self.assertFalse(result["recovered"])

    def test_no_query_for_invalid_requests(self):
        conn = ArchiveConn({})
        for key, clocks in (("biquote/5m",[START]), ("biquote/1h",[START,START]),
                            ("biquote/1h",[START+1]), ("biquote/1h",[NOW]),
                            ("biquote/1h",[]), ("biquote/1h",[START-i*HOUR for i in range(13)])):
            with self.subTest(key=key, clocks=clocks), self.assertRaises(ValueError):
                recover_original_hours(conn,key,clocks,now_ms=NOW)
        self.assertFalse(conn.calls)

    def test_fingerprint_mismatch_or_malformed(self):
        for stored, calculated in ((HASH, OTHER_HASH), ("invalid", "invalid")):
            conn = ArchiveConn({START: [(START, bar(START), stored, calculated)]})
            result = recover_original_hours(conn, "biquote/1h", [START], now_ms=NOW)
            self.assertEqual(result["invalidClocks"], [START])
            self.assertFalse(result["recovered"])

    def test_existing_read_handler_routes_exact_request(self):
        from unittest.mock import patch
        import candle_reliability
        conn = ArchiveConn({START: [(START, bar(START), HASH, HASH)]})
        with patch.object(candle_reliability.time, "time", return_value=NOW/1000):
            result = candle_reliability.handle(conn, "read", {
                "key": "biquote/1h", "purpose": "hourly-gap-research",
                "missingClocks": [START]})
        self.assertTrue(result["complete"])
        self.assertEqual(len(conn.calls), 1)

    def test_no_mixed_sources(self):
        conn=ArchiveConn({START:[(START,bar(START,source=SOURCES["xaus"]),HASH,HASH)]})
        result=recover_original_hours(conn,"biquote/1h",[START],now_ms=NOW)
        self.assertEqual(result["invalidClocks"],[START])


if __name__ == "__main__":
    unittest.main()
