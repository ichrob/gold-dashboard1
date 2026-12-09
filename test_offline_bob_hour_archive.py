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

    def test_gap_plan_and_detached_recovery(self):
        from offline_bob_hour_archive import gap_plan, candidate_from_readback
        full = [bar(START+i*HOUR) for i in range(34)]
        native = full[:15]+full[18:]
        now = START+34*HOUR
        plan = gap_plan(native, now_ms=now)
        self.assertEqual(plan[1], [START+i*HOUR for i in range(15,18)])
        conn = ArchiveConn({b["openTime"]: [(b["openTime"],b,HASH,HASH)]
                            for b in full[15:18]})
        reply = recover_original_hours(conn,plan[0],plan[1],now_ms=now)
        candidate = candidate_from_readback(native,reply,now_ms=now)
        self.assertEqual(candidate,full)
        self.assertEqual(len(native),31)
        self.assertEqual(candidate_from_readback(native,reply,now_ms=now+3*HOUR),[])
        self.assertEqual(candidate_from_readback(native,dict(reply,complete=False),now_ms=now),[])
        self.assertEqual(candidate_from_readback(native,dict(reply,sourceKey="xaus/1h"),now_ms=now),[])

    def test_worker_throttle_and_no_native_mutation(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        import candle_reliability as c
        full = [bar(START+i*HOUR) for i in range(34)]
        native = full[:15]+full[18:]
        now = START+34*HOUR
        server = SimpleNamespace(_live_cache={"history":{"bars_by_tf":{"1h":native}}})
        conn = ArchiveConn({b["openTime"]: [(b["openTime"],b,HASH,HASH)]
                            for b in full[15:18]})
        def read(action,payload):
            self.assertEqual(action,"read")
            return recover_original_hours(conn,payload["key"],payload["missingClocks"],now_ms=now)
        with patch.object(c,"_DMI_ARCHIVE_ATTEMPT",None), patch.object(c,"_DMI_ARCHIVE_READBACK",None), patch.object(c,"request",side_effect=read) as req, patch("builtins.print") as log:
            c.refresh_dmi_archive(server,now=now/1000)
            c.refresh_dmi_archive(server,now=now/1000+30)
            self.assertEqual(req.call_count,1)
            context = " source=biquote/1h requestedOpenMs=" + ",".join(str(b["openTime"]) for b in full[15:18])
            self.assertTrue(log.call_args.args[0].endswith(context))
            self.assertEqual(c.dmi_archive_candidate(native,now=now/1000),full)
            self.assertEqual(len(native),31)
            req.side_effect=OSError("unavailable")
            c.refresh_dmi_archive(server,now=now/1000+300)
            log.assert_called_with("BOB_DMI_ARCHIVE_READ unavailable" + context, flush=True)
            self.assertEqual(c.dmi_archive_candidate(native,now=now/1000+300),[])

    def test_thanksgiving_gap_reports_exact_missing_and_ambiguous_clocks(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from unittest.mock import patch
        import candle_reliability as c
        from offline_bob_hour_archive import gap_plan
        first = int(datetime(2026,11,26,5,tzinfo=timezone.utc).timestamp()*1000)
        missing = [int(datetime(2026,11,26,h,tzinfo=timezone.utc).timestamp()*1000)
                   for h in (20,21,22)]
        full = [bar(first+i*HOUR) for i in range(34)]
        native = [b for b in full if b["openTime"] not in missing]
        now = first+34*HOUR
        self.assertEqual(gap_plan(native,now_ms=now)[1],missing)
        fake = SimpleNamespace(_live_cache={"history":{"bars_by_tf":{"1h":native}}})
        a,b,d = missing
        conn = ArchiveConn({a:[(a,bar(a),HASH,HASH)],
                            b:[(b,bar(b),HASH,HASH),(b,bar(b,close=2006),OTHER_HASH,OTHER_HASH)]})
        def read(action,payload):
            self.assertEqual(payload["missingClocks"],missing)
            return recover_original_hours(conn,payload["key"],payload["missingClocks"],now_ms=now)
        with patch.object(c,"_DMI_ARCHIVE_ATTEMPT",None), patch.object(c,"_DMI_ARCHIVE_READBACK",None), patch.object(c,"_DMI_ARCHIVE_STATUS",{}), patch.object(c,"request",side_effect=read):
            c.refresh_dmi_archive(fake,now=now/1000)
            status = c.snapshot()["dmiArchiveRecovery"]
            self.assertEqual(status["status"],"partial")
            self.assertEqual((status["recovered"],status["ambiguous"],status["missing"],status["invalid"]),(1,1,1,0))
            self.assertEqual(status["requestedClocks"],missing)
            self.assertEqual(c.dmi_archive_candidate(native,now=now/1000),[])
            self.assertEqual(len(native),31)

    def test_preparation_runs_bounded_h1_paths_without_new_scheduler(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import candle_reliability as c
        fake = SimpleNamespace()
        with patch.object(c, "refresh_dmi_preflight") as preflight, \
             patch.object(c, "refresh_dmi_archive") as archive, \
             patch.object(c, "refresh_hour_count") as count:
            c.refresh_scheduled_recovery(fake, "preparation", now=123)
            preflight.assert_called_once_with(fake, now=123)
            archive.assert_called_once_with(fake, now=123)
            count.assert_not_called()
            preflight.reset_mock(); archive.reset_mock(); count.reset_mock()
            c.refresh_scheduled_recovery(fake, "trading", now=456)
            preflight.assert_not_called()
            archive.assert_called_once_with(fake, now=456)
            count.assert_called_once_with(fake, now=456)
            preflight.reset_mock(); archive.reset_mock(); count.reset_mock()
            c.refresh_scheduled_recovery(fake, "night", now=789)
            preflight.assert_not_called()
            archive.assert_not_called()
            count.assert_not_called()

    def test_preflight_uses_existing_h1_refresh_and_never_approves_trading(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        import candle_reliability as c
        native = [bar(START+i*HOUR) for i in range(31)]
        fake = SimpleNamespace(
            _live_cache={"history":{"bars_by_tf":{"1h":native}}},
            _dmi_hourly_ready=Mock(return_value=False),
            dmi_hourly_alternative=Mock(return_value=[]),
            _refresh_dmi_hourly_if_needed=Mock())
        with patch.object(c, "_DMI_PREFLIGHT_STATE", None):
            result = c.refresh_dmi_preflight(fake, now=NOW/1000)
        fake._refresh_dmi_hourly_if_needed.assert_called_once_with(native)
        self.assertEqual(result, {"state":"warming", "researchOnly":True,
                                  "tradeApproved":False})

    def test_no_mixed_sources(self):
        conn=ArchiveConn({START:[(START,bar(START,source=SOURCES["xaus"]),HASH,HASH)]})
        result=recover_original_hours(conn,"biquote/1h",[START],now_ms=NOW)
        self.assertEqual(result["invalidClocks"],[START])

    def test_external_exact_hour_coverage_rejects_unknown_and_preserves_ambiguity(self):
        import io
        import json
        from datetime import datetime, timezone
        from urllib.parse import parse_qs, urlsplit
        from offline_bob_hour_archive import recover_external_original_hours
        from cloudflare_candle_history_receipt import receipt
        clocks=[START,START+HOUR,START+2*HOUR,START+3*HOUR]
        a,b,c,d=clocks
        stamp=datetime.fromtimestamp(NOW/1000,timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        key="biquote/1h"
        def row(clock,fp,**patch):
            return dict(source_key=key,open_time=clock,fingerprint=fp,
                        recorded_at=stamp,payload=bar(clock,**patch))
        originals=[row(a,HASH),row(b,HASH),row(b,OTHER_HASH,close=2006),row(d,HASH)]
        expected={}
        for clock in clocks:
            expected[str(clock)]=receipt([r for r in originals if r["open_time"]==clock],now=NOW/1000)
            expected[str(clock)]["fingerprintValid"]=clock!=d
        cov=dict(version="original-hour-coverage-v1",sourceKey=key,manifest="c"*64,
                 sourceReceiptSha256="d"*64,asOfMs=NOW,deltas=[],clocks=expected)
        class Opener:
            def __init__(self,rows):
                self.rows=rows
                self.calls=0
            def open(self,request,timeout):
                self.calls+=1
                assert timeout==3
                u=urlsplit(request.full_url)
                assert u.path.endswith("/biquote/1h/page")
                before=int(parse_qs(u.query)["beforeOpenTime"][0])
                first=int(parse_qs(u.query)["firstOpenTime"][0])
                assert first==min(clocks) and before==max(clocks)+HOUR
                return io.BytesIO(json.dumps(dict(key=key,manifest=cov["manifest"],asOf=stamp,
                    firstOpenTime=first,lastOpenTime=before-HOUR,nextBeforeOpenTime=first,
                    archiveRevisions=self.rows,d1Revisions=[{"payload":bar(c)}])).encode())
        op=Opener(originals)
        result=recover_external_original_hours(op,"token",key,clocks,now_ms=NOW,coverage=cov)
        self.assertEqual(op.calls,1)
        self.assertEqual([r["originalOpenAt"] for r in result["recovered"]],[a])
        self.assertEqual(result["ambiguousClocks"],[b])
        self.assertEqual(result["missingClocks"],[c])
        self.assertEqual(result["invalidClocks"],[d])
        self.assertFalse(result["tradeApproved"])
        self.assertFalse(result["complete"])
        with self.assertRaisesRegex(ValueError,"coverage mismatch"):
            recover_external_original_hours(Opener(originals[:-1]),"token",key,clocks,now_ms=NOW,coverage=cov)
        op=Opener(originals)
        with self.assertRaisesRegex(ValueError,"coverage unavailable"):
            recover_external_original_hours(op,"token",key,clocks,now_ms=NOW,coverage=None)
        self.assertEqual(op.calls,0)

    def test_post_drain_hours_use_only_dated_native_evidence(self):
        import hashlib
        import json
        import os
        from unittest.mock import patch
        import offline_bob_hour_archive as hours
        clocks = [START+i*HOUR for i in range(4)]
        def native(clock, **fields):
            raw = json.dumps(bar(clock, **fields))
            return dict(open_time=clock, payload=raw, digest=hashlib.sha256(raw.encode()).hexdigest(),
                        d1_first_seen_ms=clock+HOUR)
        rows = [native(clocks[0]), native(clocks[2]), native(clocks[2], close=2010),
                native(clocks[3], providerIsOpen=True)]
        page = dict(archiveRevisions=[], d1Revisions=rows)
        key = 'biquote/1h'
        cfg = dict(legacyWriterDrainVerified=True, nativeHoursAfterDrainMs=START,
                   series={key:dict(manifest=HASH, asOfMs=START)})
        raw = json.dumps(cfg)
        env = dict(BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE=raw, BOB_SOURCE_D1_TOKEN='test',
                   BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE_SHA256=hashlib.sha256(raw.encode()).hexdigest())
        with patch.dict(os.environ, env), patch.object(hours, '_hour_page',
                return_value=(page, None, None, clocks[0], clocks[-1]+HOUR)) as query:
            value = hours.configured_external_hours(key, clocks, now_ms=NOW)
            self.assertEqual(query.call_count, 1)
            self.assertEqual(value['storage'], 'cloudflare-d1')
            self.assertEqual(value['recovered'][0]['kind'], 'd1-native-original')
            self.assertEqual(value['missingClocks'], [clocks[1]])
            self.assertEqual(value['ambiguousClocks'], [clocks[2]])
            self.assertEqual(value['invalidClocks'], [clocks[3]])
            self.assertFalse(value['tradeApproved'])
            self.assertFalse(value['complete'])
            with self.assertRaisesRegex(ValueError, 'expired'):
                hours.configured_external_hours(key, [START-HOUR], now_ms=NOW)
            with self.assertRaisesRegex(ValueError, 'expired'):
                hours.configured_external_hours(key, [START-HOUR, START], now_ms=NOW)
            page['archiveRevisions'] = [{}]
            with self.assertRaisesRegex(ValueError, 'legacy'):
                hours.configured_external_hours(key, clocks, now_ms=NOW)
            page['archiveRevisions'] = []
            rows[0]['digest'] = OTHER_HASH
            with self.assertRaisesRegex(ValueError, 'receipt'):
                hours.configured_external_hours(key, clocks, now_ms=NOW)

    def test_mid_hour_writer_drain_routes_by_close_not_open(self):
        import hashlib
        import json
        from unittest.mock import patch
        import offline_bob_hour_archive as hours
        prior, straddles, following = START-HOUR, START, START+HOUR
        drain = START + 39*60000 + 55000
        key = "biquote/1h"
        cfg = dict(legacyWriterDrainVerified=True,nativeHoursAfterDrainMs=drain,
                   finalHourCatalogSha256="b"*64,series={key:dict(manifest=HASH)})
        def row(clock):
            raw = json.dumps(bar(clock))
            return dict(open_time=clock,payload=raw,
                        digest=hashlib.sha256(raw.encode()).hexdigest(),
                        d1_first_seen_ms=clock+HOUR+8152)
        page = dict(archiveRevisions=[],d1Revisions=[row(straddles),row(following)])
        legacy = dict(recovered=[],missingClocks=[prior],ambiguousClocks=[],invalidClocks=[],complete=False)
        with patch.object(hours, "pinned_hour_config", return_value=cfg), \
             patch.object(hours, "_hour_page", return_value=(page,None,None,straddles,following+HOUR)) as native, \
             patch("final_hour_inventory.final_coverage",return_value={
                 "clocks":{str(prior):{"count":0}},"manifest":HASH,"asOfMs":NOW}) as coverage, \
             patch.object(hours,"recover_external_original_hours",return_value=legacy) as recover:
            with patch.dict("os.environ",{"BOB_SOURCE_D1_TOKEN":"test"}):
                result=hours.configured_external_hours(key,[prior,straddles,following],now_ms=NOW)
                self.assertEqual(coverage.call_args.args[2],[prior])
                self.assertEqual(recover.call_args.args[3],[prior])
                self.assertEqual(native.call_args.args[3],[straddles,following])
                self.assertEqual(result["missingClocks"],[prior])
                self.assertEqual([r["originalOpenAt"] for r in result["recovered"]],[straddles,following])
                self.assertFalse(result["complete"])
                coverage.reset_mock()
                native.reset_mock()
                result=hours.configured_external_hours(key,[straddles,following],now_ms=NOW)
                coverage.assert_not_called()
                self.assertTrue(result["complete"])
                self.assertFalse(result["tradeApproved"])
                self.assertEqual(native.call_count,1)

    def test_configured_external_hour_route_fails_closed_without_sql(self):
        import hashlib
        import json
        import os
        from unittest.mock import patch
        import push_server
        key="biquote/1h"
        handler=object.__new__(push_server.Handler)
        handler.path="/market-candles/read"
        handler.headers={"X-Bob-Push-Token":"test-token"}
        payload=dict(key=key,purpose="hourly-gap-research",missingClocks=[START])
        with patch.dict(os.environ,{"BOB_EXTERNAL_HOUR_ARCHIVE_ENABLE":"1",
                                     "BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE":"",
                                     "BOB_EXTERNAL_HOUR_ARCHIVE_COVERAGE_SHA256":""}), \
                patch.object(push_server,"PUSH_SERVICE_TOKEN","test-token"), \
                patch.object(push_server,"json_body",return_value=payload), \
                patch.object(push_server,"db") as db, \
                patch.object(push_server,"send_json") as send:
            push_server.Handler.do_POST(handler)
            db.assert_not_called()
            self.assertEqual(send.call_args.args[1],503)
            with patch("offline_bob_hour_archive.configured_external_hours",
                       return_value={"storage":"cloudflare-r2","researchOnly":True}) as read:
                push_server.Handler.do_POST(handler)
                read.assert_called_once()
                db.assert_not_called()
                self.assertEqual(send.call_args.args[1],200)


if __name__ == "__main__":
    unittest.main()
