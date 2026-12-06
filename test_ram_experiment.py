import unittest
from ram_experiment import CONTEXT, EVIDENCE, PHASES, evaluate


def trial(start):
    result = dict(job="historical-repair", **dict.fromkeys(EVIDENCE, True))
    for i, phase in enumerate(PHASES):
        rows = [[start + (30*i + j)*60, (80, 59, 83)[i], 100] for j in range(30)]
        result[phase] = dict(minutes=rows, **dict.fromkeys(CONTEXT, "verified"))
    return result


class ExperimentTests(unittest.TestCase):
    def test_low_band_uses_interpolated_tenth_percentile(self):
        from ram_experiment import window_summary
        rows = [[i * 60, i, 100] for i in range(30)]
        self.assertAlmostEqual(window_summary(rows)["p10"], 2.9)

    def test_independent_reversals(self):
        r = evaluate([trial(0), trial(5400)])
        self.assertTrue(r["verdict"].startswith("repeatable-association"))
        self.assertEqual(r["accepted"][0]["windows"]["paused"]["in_target"], 30)

    def test_overlap_gap_context_and_missing_evidence(self):
        for change in (lambda t: t.update(job_stopped=False),
                       lambda t: t["returned"].update(instance="unknown"),
                       lambda t: t["paused"]["minutes"].pop(2),
                       lambda t: t["paused"].update(cpu_band="different")):
            t = trial(5400)
            change(t)
            self.assertEqual(evaluate([trial(0), t])["verdict"], "insufficient-evidence")
        self.assertEqual(evaluate([trial(0), trial(0)])["verdict"], "insufficient-evidence")

    def test_failed_reversal_and_singleton(self):
        t = trial(5400)
        for row in t["returned"]["minutes"]:
            row[1] = 59
        self.assertTrue(evaluate([trial(0), t])["verdict"].startswith("consistent-reversible"))
        self.assertEqual(evaluate([t])["verdict"], "insufficient-evidence")


class RenderJoinTests(unittest.TestCase):
    def test_exact_join_preserves_zero_reports_gap(self):
        from ram_experiment import render_minutes
        def series(name, value):
            return {"type": name, "data": [{"values": [
                {"timestamp": "1970-01-01T00:00:00Z", "value": value}]}]}
        metrics = [series(k, v) for k, v in
                   (("memory_usage", 2), ("memory_limit", 1), ("cpu_usage", 0),
                    ("active_connections", 0))]
        result = render_minutes({"metrics": metrics}, 0, 120)
        self.assertEqual(result["minutes"], [[0, 2, 1, 0, 0]])
        self.assertEqual(result["missing_minutes"], [60])
        for bad in (metrics + metrics[:1], [series("active_connections", 1.5)],
                    [series("memory_limit", 0)], [series("cpu_usage", None)]):
            with self.assertRaises(ValueError):
                render_minutes({"metrics": bad}, 0, 60)


class ForecastTests(unittest.TestCase):
    def run_forecast(self, values, now=1800):
        from ram_experiment import forecast
        return forecast([[i * 60, v, 100] for i, v in enumerate(values)], now)

    def test_rising_and_flat(self):
        rising = self.run_forecast([50 + i for i in range(30)])
        self.assertEqual(rising["status"], "trend-warning")
        self.assertEqual(rising["estimatedMinutesTo80"], 1.0)
        self.assertFalse(rising["automaticProductionChange"])
        self.assertEqual(self.run_forecast([55] * 30)["status"], "no-trend-warning")

    def test_observed_breach_not_hidden_by_falling_trend(self):
        r = self.run_forecast([110 - i for i in range(30)])
        self.assertEqual(r["status"], "at-or-above-80")
        self.assertEqual(r["latestPct"], 81)
        self.assertEqual(r["minutesAbove80"], 30)
        self.assertIsNone(r["estimatedMinutesTo80"])

    def test_stale_incomplete_gap_and_changed_limit(self):
        from ram_experiment import forecast
        rows = [[i * 60, 50, 100] for i in range(30)]
        for now in (1799, 1921, 1700):
            self.assertEqual(forecast(rows, now)["status"], "unknown")
        self.assertEqual(forecast(rows[:-1], 1800)["status"], "unknown")
        rows[3][0] += 60
        self.assertEqual(forecast(rows, 1800)["status"], "unknown")
        rows[3][0] -= 60
        rows[3][2] = 200
        self.assertEqual(forecast(rows, 1800)["status"], "unknown")

    def test_exact_threshold_and_real_zero(self):
        self.assertEqual(self.run_forecast([80] * 30)["status"], "at-or-above-80")
        self.assertEqual(self.run_forecast([0] * 30)["latestPct"], 0)
        self.assertEqual(self.run_forecast([0] * 29 + [None])["status"], "unknown")


class BacktestTests(unittest.TestCase):
    def test_near_limit_candidate_and_real_future_breach(self):
        from ram_experiment import backtest
        rows = [[i*60, 76 if i < 30 else 85, 100] for i in range(45)]
        r = backtest(rows)
        self.assertEqual(r["horizons"][15]["trend"]["fn"], 1)
        self.assertEqual(r["horizons"][15]["trend_or_near_limit"]["tp"], 1)
        self.assertEqual(r["horizons"][30]["trend"]["fn"], 0)
        self.assertFalse(r["automaticProductionChange"])

    def test_future_gap_and_changed_limit_excluded(self):
        from ram_experiment import backtest
        rows = [[i*60, 76, 100] for i in range(45)]
        rows[32][2] = 200
        r = backtest(rows)
        self.assertEqual(sum(r["horizons"][15]["trend"].values()), 0)
        self.assertGreater(r["incompleteFuture"][15], 0)
        rows = [[i*60, 76, 100] for i in range(46) if i != 32]
        self.assertEqual(sum(backtest(rows)["horizons"][15]["trend"].values()), 0)

    def test_already_high_is_not_forecast_success(self):
        from ram_experiment import backtest
        r = backtest([[i*60, 85, 100] for i in range(45)])
        self.assertEqual(r["alreadyHigh"], 16)
        self.assertEqual(sum(r["horizons"][15]["trend"].values()), 0)

    def test_invalid_and_flat_data(self):
        from ram_experiment import backtest
        rows = [[i*60, 55, 100] for i in range(45)]
        self.assertEqual(backtest(rows)["horizons"][15]["trend"]["tn"], 1)
        rows[2][0] = rows[1][0]
        with self.assertRaises(ValueError):
            backtest(rows)


class CacheEpisodeTests(unittest.TestCase):
    def episode(self):
        return dict(source="render-provider", definition="cgroup-v2-memory.current",
                    instance="db", **{phase: dict(instance="db", timestamp=i*30,
                    limit_bytes=256, usage_bytes=usage, file=file, shmem=20,
                    anon=40, inactive_file=10)
                    for i, (phase, usage, file) in enumerate(
                        (("high", 220, 150), ("low", 130, 60), ("rebound", 200, 130)))})

    def test_file_change_without_reclaim_claim(self):
        from ram_experiment import cache_episode
        r = cache_episode(self.episode())
        self.assertEqual(r["status"], "file-component-co-movement")
        self.assertEqual(r["dropDeltaBytes"]["file_minus_shmem"], -90)
        self.assertEqual(r["reboundDeltaBytes"]["file_minus_shmem"], 70)
        self.assertIsNone(r["reclaimableBytes"])
        self.assertFalse(r["fullPhysicalPartitionProven"])
        self.assertFalse(r["automaticProductionChange"])

    def test_missing_or_unspecified_components(self):
        from ram_experiment import cache_episode
        p = self.episode()
        p["low"].pop("shmem")
        r = cache_episode(p)
        self.assertEqual(r["status"], "physical-components-unknown")
        self.assertIsNone(r["dropDeltaBytes"]["file_minus_shmem"])
        p["definition"] = "provider-total-unspecified"
        self.assertEqual(cache_episode(p)["dropDeltaBytes"], {"usage_bytes": -90})

    def test_unmatched_or_inconsistent_observations(self):
        from ram_experiment import cache_episode
        for change in (dict(instance="other"), dict(timestamp=0), dict(limit_bytes=512),
                       dict(shmem=61), dict(file=-1), dict(usage_bytes=True)):
            p = self.episode()
            p["low"].update(change)
            self.assertEqual(cache_episode(p)["status"], "unknown")

    def test_non_file_drop_and_lab_scope(self):
        from ram_experiment import cache_episode
        p = self.episode()
        p["source"] = "isolated-cgroup"
        p["low"]["file"] = 150
        r = cache_episode(p)
        self.assertEqual(r["status"], "file-component-not-demonstrated")
        self.assertEqual(r["scope"], "isolated-cgroup")
        self.assertFalse(r["fullPhysicalPartitionProven"])


class CachePolicyTests(unittest.TestCase):
    def policy(self, values, now=1800):
        from ram_experiment import cache_policy
        return cache_policy([[i*60, v, 100] for i, v in enumerate(values)], now)

    def test_immediate_critical_and_no_automatic_mutation(self):
        r = self.policy([55]*29+[80])
        self.assertEqual(r["status"], "critical")
        self.assertEqual(r["minutesAtOrAbove80"], 1)
        self.assertEqual(r["minutesInTarget"], 29)
        for key in ("automaticProductionChange", "cacheEvictionAllowed",
                    "databaseRestartAllowed"):
            self.assertFalse(r[key])
        self.assertEqual(r["physicalCause"], "unknown")

    def test_recovery_hold_requires_fifteen_complete_minutes(self):
        self.assertEqual(self.policy([55]*15+[90]+[55]*14)["status"], "recovery-hold")
        r = self.policy([55]*14+[90]+[55]*15)
        self.assertEqual(r["status"], "target")
        self.assertTrue(r["recoveryConfirmed"])
        self.assertEqual(self.policy([55]*14+[90]+[75]+[55]*14)["status"], "recovery-hold")

    def test_only_a_new_breach_reopens_a_completed_recovery(self):
        recovered = [85] + [55] * 15
        r = self.policy(recovered + [76] * 14)
        self.assertTrue(r["recoveryConfirmed"])
        self.assertEqual(r["status"], "elevated")
        r = self.policy(recovered + [85] + [55] * 13)
        self.assertFalse(r["recoveryConfirmed"])
        self.assertEqual(r["status"], "recovery-hold")

    def test_sustained_load_and_boundary(self):
        for values, status in (([55]*25+[70]*5, "elevated"),
                               ([55]*25+[61]*5, "investigate"),
                               ([55]*29+[70], "watch"),
                               ([60]*30, "target"),
                               ([0]*30, "below-target")):
            self.assertEqual(self.policy(values)["status"], status)
        self.assertEqual(self.policy([70]*30)["p95Pct"], 70)

    def test_stale_or_incomplete_data_withholds_actions(self):
        for r in (self.policy([85]*30, 1921), self.policy([85]*29),
                  self.policy([55]*29+[None])):
            self.assertEqual(r["status"], "unknown")
            self.assertEqual(r["action"], "withhold-changes-check-observation")
            self.assertFalse(r["automaticProductionChange"])



class MatchedEvidenceTests(unittest.TestCase):
    def pair(self, offset=0, event_after=70, control_after=60):
        def block(start, after):
            return dict(instance="db-1", revision="rev1", market_band="closed",
                        time_band="night", cpu_band="low", connection_band="low",
                        concurrent_jobs="none", metric_definition="provider-total",
                        source="saved-observations",
                        before=[[start+i*60, 60, 100] for i in range(30)],
                        after=[[start+(30+i)*60, after, 100] for i in range(30)])
        return dict(event=block(offset, event_after), control=block(offset+3600, control_after),
                    event_observed=True, control_event_absent=True)

    def run_pairs(self, pairs, direction="increase"):
        from ram_experiment import matched_evidence
        return matched_evidence(dict(hypothesis="archive activity", direction=direction, pairs=pairs))

    def test_repeated_association_not_causal(self):
        r = self.run_pairs([self.pair(), self.pair(7200)])
        self.assertEqual(r["status"], "repeatable-adjusted-association")
        self.assertEqual(r["accepted"][0]["adjustedChangePp"], 10)
        self.assertEqual(r["supportingPairs"], 2)
        self.assertFalse(r["causalProof"])
        self.assertFalse(r["automaticProductionChange"])

    def test_common_change_and_contrary_direction(self):
        r = self.run_pairs([self.pair(control_after=70), self.pair(7200, control_after=70)])
        self.assertEqual(r["status"], "mixed-or-no-clear-adjusted-association")
        self.assertEqual(r["accepted"][0]["adjustedChangePp"], 0)
        r = self.run_pairs([self.pair(event_after=50), self.pair(7200, event_after=50)])
        self.assertEqual(r["contraryPairs"], 2)
        self.assertEqual(r["status"], "expected-direction-contradicted-in-observed-windows")

    def test_overlap_and_reused_samples_rejected(self):
        r = self.run_pairs([self.pair(), self.pair(3600)])
        self.assertEqual(r["status"], "insufficient-evidence")
        self.assertIn("overlapping", r["rejected"][0]["reason"])

    def test_missing_context_event_gap_and_preload(self):
        for change in ("context", "event", "gap", "preload", "limit"):
            p = self.pair()
            if change == "context":
                p["control"]["instance"] = "unknown"
            elif change == "event":
                p["control_event_absent"] = False
            elif change == "gap":
                p["event"]["after"].pop(0)
            elif change == "preload":
                for row in p["control"]["before"]:
                    row[1] = 75
            else:
                for row in p["control"]["after"]:
                    row[2] = 200
            with self.subTest(change=change):
                r = self.run_pairs([p])
                self.assertEqual(r["accepted"], [])
                self.assertEqual(r["status"], "insufficient-evidence")

    def test_missing_repetition_is_not_proof(self):
        self.assertEqual(self.run_pairs([self.pair()])["status"], "insufficient-evidence")
        self.assertEqual(self.run_pairs([self.pair(), self.pair(7200)], "decrease")["contraryPairs"], 2)


class EpisodeBacktestTests(unittest.TestCase):
    def test_one_long_warning_not_counted_every_minute(self):
        from ram_experiment import episode_backtest
        rows = [[i*60, 76 if i < 100 else 82 if i < 103 else 55, 100] for i in range(200)]
        rows += [[i*60, 55, 100] for i in range(200,400)]
        r = episode_backtest(dict(minutes=rows, split=200*60))
        a = r["earlier"]
        self.assertEqual(a["scorableBreaches"], 1)
        self.assertEqual(a["rules"]["trend_or_near_limit"]["warnings"], 1)
        # Warning began 71 minutes before the breach: not a timely warning.
        self.assertEqual(a["rules"]["trend_or_near_limit"]["falseWarnings"], 1)
        self.assertEqual(a["rules"]["trend_or_near_limit"]["missedBreaches"], 1)
        self.assertEqual(r["later"]["rules"]["trend"]["warnings"], 0)
        self.assertFalse(r["automaticProductionChange"])

    def test_timely_start_and_single_breach(self):
        from ram_experiment import episode_backtest
        rows = [[i*60, 55 if i < 60 else 76 if i < 100 else 82 if i < 105 else 55, 100]
                for i in range(400)]
        a = episode_backtest(dict(minutes=rows, split=200*60))["earlier"]
        self.assertEqual(a["scorableBreaches"], 1)
        self.assertEqual(a["rules"]["trend_or_near_limit"]["detectedBreaches"], 1)
        self.assertEqual(a["rules"]["trend_or_near_limit"]["breachRecall"], 1)

    def test_gap_limit_split_censor_and_unknown(self):
        from ram_experiment import episode_backtest
        rows = [[i*60, 82 if i == 100 else 55, 100] for i in range(400) if i != 90]
        r = episode_backtest(dict(minutes=rows, split=200*60))
        self.assertEqual(r["earlier"]["scorableBreaches"], 0)
        self.assertEqual(r["earlier"]["censoredBreaches"], 1)
        self.assertEqual(r["earlier"]["segments"], 2)
        self.assertIsNone(r["earlier"]["rules"]["trend"]["breachRecall"])
        with self.assertRaises(ValueError):
            episode_backtest(dict(minutes=rows, split=1))


class PressureEvidenceV21Tests(CacheEpisodeTests):
    def with_pressure(self):
        p = self.episode()
        for i, phase in enumerate(("high", "low", "rebound")):
            p[phase].update(pressure_epoch="verified-epoch", psi_some_total_us=i*300000,
                            psi_full_total_us=i*30000, events_high=i, events_max=0,
                            events_oom=0, events_oom_kill=0, pgscan=i*10, pgsteal=i*4,
                            workingset_refault_file=i*3, file_dirty=20-i, file_writeback=i,
                            kernel=10+i)
        return p

    def test_pressure_and_reclaim_are_separate_observations(self):
        from ram_experiment import cache_episode
        r = cache_episode(self.with_pressure())["pressureEvidence"]
        self.assertEqual(r["drop"]["status"], "observed-stall-or-memory-event")
        self.assertEqual(r["drop"]["psiStallPct"]["psi_some_total_us"], 1.0)
        self.assertEqual(r["rebound"]["counterDelta"]["pgsteal"], 4)
        self.assertEqual(r["rebound"]["gaugeDeltaBytes"]["file_dirty"], -1)
        self.assertFalse(r["causalProof"])
        self.assertFalse(r["automaticProductionChange"])

    def test_missing_epoch_and_reset_never_become_zero(self):
        from ram_experiment import cache_episode
        p = self.with_pressure()
        p["low"]["pressure_epoch"] = "different"
        r = cache_episode(p)["pressureEvidence"]
        self.assertTrue(all(v is None for v in r["drop"]["counterDelta"].values()))
        self.assertEqual(r["rebound"]["status"], "unknown")
        p = self.with_pressure()
        p["low"]["pgscan"] = 100
        self.assertIsNone(cache_episode(p)["pressureEvidence"]["rebound"]["counterDelta"]["pgscan"])

    def test_unknown_and_invalid_psi(self):
        from ram_experiment import cache_episode
        self.assertEqual(cache_episode(self.episode())["pressureEvidence"]["status"], "unknown")
        p = self.with_pressure()
        p["low"]["psi_full_total_us"] = 900000
        r = cache_episode(p)["pressureEvidence"]["drop"]
        self.assertIsNone(r["counterDelta"]["psi_some_total_us"])
        self.assertIsNone(r["counterDelta"]["psi_full_total_us"])
        p["definition"] = "provider-total-unspecified"
        self.assertEqual(cache_episode(p)["pressureEvidence"]["status"], "unknown")

    def test_zero_pressure_counters_do_not_prove_no_pressure(self):
        from ram_experiment import cache_episode
        p = self.with_pressure()
        for phase in ("high", "low", "rebound"):
            for key in ("psi_some_total_us", "psi_full_total_us", "events_high",
                        "events_max", "events_oom", "events_oom_kill"):
                p[phase][key] = 0
        r = cache_episode(p)["pressureEvidence"]
        self.assertEqual(r["drop"]["status"], "no-increase-in-observed-pressure-counters")
        self.assertEqual(r["drop"]["counterDelta"]["pgscan"], 10)
        self.assertFalse(r["causalProof"])


class StabilityReportTests(unittest.TestCase):
    @staticmethod
    def rows(values):
        return [[i*60, p, 100, "instance-a", "epoch-a", "revision-a"]
                for i, p in enumerate(values)]

    def test_thresholds_and_excess(self):
        from ram_experiment import stability_report
        r = stability_report(self.rows([40, 60, 80, 81, 110, 30, 55]))
        self.assertEqual(r["above80"], 2)
        self.assertEqual(r["inTarget"], 3)
        self.assertEqual(r["longestUnder80"], 2)
        self.assertEqual(r["longestInTarget"], 2)
        self.assertEqual(r["currentInTarget"], 1)
        self.assertAlmostEqual(r["excessPpMinutes"], 31)
        self.assertFalse(r["automaticProductionChange"])

    def test_sustained_and_rebound(self):
        from ram_experiment import stability_report
        r = stability_report(self.rows([55]*60))
        self.assertTrue(r["targetObservedMinutes"]["60"])
        r = stability_report(self.rows([55]*30 + [85]))
        self.assertEqual(r["longestInTarget"], 30)
        self.assertFalse(r["under80ObservedMinutes"]["15"])

    def test_invalid_context_and_samples_fail_closed(self):
        from ram_experiment import stability_report
        for index, value in ((0, 0), (0, 120), (1, float("nan")),
                             (1, True), (2, 200), (2, 0),
                             (3, "other"), (4, "unknown"), (5, "other")):
            rows = self.rows([50, 55])
            rows[1][index] = value
            self.assertEqual(stability_report(rows)["status"], "unknown")
        self.assertEqual(stability_report([])["status"], "unknown")


class HostMemoryEvidenceTests(unittest.TestCase):
    @staticmethod
    def payload():
        resource = "dpg-datjno1srm7s738vv500-a"
        def sample(t, file, private):
            return dict(timestamp=t, usage_bytes=100+file+10, limit_bytes=256,
                        anon=100, file=file, shmem=10, kernel=10, instance="db",
                        epoch="boot1", coTimed=True,
                        postgres=dict(definition="smaps_rollup", complete=True, coTimed=True,
                            receipt="process-fixture", timestamp=t, timestampUnit="unix-seconds", resource=resource,
                            instance="db", epoch="boot1", expectedProcesses=4,
                            observedProcesses=4, privateCleanBytes=10,
                            privateDirtyBytes=private-10, pssBytes=private+5))
        return dict(source="render-provider", resource=resource, authorized=True,
                    receipt="synthetic-fixture", definition="cgroup-v2-memory.current",
                    timestampUnit="unix-seconds",
                    samples=[sample(1,100,60),sample(2,40,50),sample(3,100,70)])

    def test_independent_host_and_private_deltas(self):
        from ram_experiment import host_memory_evidence
        r = host_memory_evidence(self.payload())
        self.assertEqual(r["status"], "host-and-private-observed")
        self.assertEqual(r["timestampUnit"], "unix-seconds")
        self.assertEqual(r["drop"]["hostDeltaBytes"]["fileExcludingShmem"], -60)
        self.assertEqual(r["drop"]["postgresPrivateDeltaBytes"], -10)
        self.assertEqual(r["rebound"]["postgresPrivateDeltaBytes"], 20)
        self.assertFalse(r["causalProof"])
        self.assertFalse(r["automaticProductionChange"])

    def test_missing_process_data_is_not_zero(self):
        from ram_experiment import host_memory_evidence
        p = self.payload()
        for k, v in (("observedProcesses",3),("timestamp",99),("epoch","boot2"),
                     ("resource","scanner"),("coTimed",False),("pssBytes",1)):
            p = self.payload()
            p["samples"][1]["postgres"][k] = v
            r = host_memory_evidence(p)
            self.assertEqual(r["status"], "host-only")
            self.assertIsNone(r["drop"]["postgresPrivateDeltaBytes"])

    def test_reject_unverified_host_receipt(self):
        from ram_experiment import host_memory_evidence
        for k, v in (("source","isolated-cgroup"),("authorized",False),
                     ("resource","scanner"),("definition","provider-total-unspecified")):
            p = self.payload()
            p[k] = v
            self.assertEqual(host_memory_evidence(p)["status"],"unknown")
        for k, v in (("shmem",999),("epoch","boot2"),("coTimed",False),
                     ("anon",None),("timestamp",1),("limit_bytes",512)):
            p = self.payload()
            p["samples"][1][k] = v
            self.assertEqual(host_memory_evidence(p)["status"],"unknown")

    def test_timestamp_units_required_and_match_independently(self):
        from ram_experiment import host_memory_evidence
        for unit in (None, "unix-milliseconds", ""):
            p = self.payload()
            p["timestampUnit"] = unit
            self.assertEqual(host_memory_evidence(p)["status"], "unknown")
        for unit in (None, "unix-milliseconds", ""):
            p = self.payload()
            p["samples"][1]["postgres"]["timestampUnit"] = unit
            r = host_memory_evidence(p)
            self.assertEqual(r["status"], "host-only")
            self.assertIsNone(r["snapshots"][1]["postgresPrivateBytes"])
        p = self.payload()
        for s in p["samples"]:
            s["timestamp"] += 1796210000000
            s["postgres"]["timestamp"] = s["timestamp"]
        self.assertEqual(host_memory_evidence(p)["status"], "unknown")
        p = self.payload()
        p["samples"][0]["postgres"]["timestamp"] = True
        self.assertEqual(host_memory_evidence(p)["status"], "host-only")
