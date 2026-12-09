import copy
import json
import os
import unittest
from unittest.mock import patch

import bob_long_history_supplemental_gate as g


def log(obj):
    kind=next(k for k,v in g.JOBS.items() if v[3]==obj["status"])
    return ("2026-12-07T23:00:00Z "+g.JOBS[kind][0]+"\n2026-12-07T23:00:01Z "+json.dumps(obj)+"\n").encode()


def metrics(costs, n):
    return {str(c):dict(trades=n,netPct=-1.0,profitFactor=.5,expectancyBps=-1.,closedDrawdownPct=2.) for c in costs}


def fixtures():
    identity=dict(sourceSha256=g.SOURCE_SHA,upstreamCommit=g.SOURCE_COMMIT)
    common=dict(automaticOrder=False,holdoutScored=False,liveRuleChanged=False,
                productNetValidated=False,productionApproved=False,validationReused=True)
    years={str(y):dict(bars=n) for y,n in zip(range(2021,2027),(353443,353389,351961,354423,353132,265693))}
    tick=dict(**identity,status=g.JOBS["tick"][3],gapInventory=dict(independentCalendarVerified=False,fullHistoryAccepted=False,missingTradingMinutes=None,
        observedBars=g.ARCHIVE_ROWS,byUTCYear=years,gapLengthCounts={"1":1},observedGapTransitions=1),
        report=dict(**common,fullHistoryAccepted=False,realVolumeAvailable=False,trueVWAPValidated=False,
          counts={"development":{"bars":729962},"validation":{"bars":354423}},
          results={stage:{arm:dict(entries=30,closedTrades=30,unfilledAtCohortEnd=False,unresolvedPosition=False,
                      costResults=metrics((0,1,2,4,8,24),30)) for arm in ("equal_weight_control","tick_weighted")}
                   for stage in ("development","validation")}))
    news=dict(**identity,**common,status=g.JOBS["news"][3],actualReleaseArrivalVerified=False,
        calendarCoverageComplete=False,economicSurpriseAvailable=False,trueNewsStrategyValidated=False,
        eventCount=72,costBpsPerSide=[1,2,8,24],results={stage:{kind:{arm:dict(events=n,status={"closed":n},exitReasons={"time":n},
            costResults=metrics((1,2,8,24),n)) for arm in g.NEWS_NAMES} for kind in ("cpi","employment")}
          for stage,n in (("development",24),("reused_2024",12))})
    row=dict(observed=10,paired=5,outside=1,paths=[dict(minutes=h,all=dict(halfBrier=.25,priorBrier=.25,ridgeBrier=.26,
        coverage=.8,width=2.,noChangeMAE=1.,ridgeMAE=1.1),paired=dict(ridgeBrier=.26,analogBrier=.27)) for h in g.HORIZONS])
    aurum=dict(status=g.JOBS["aurum"][3],sourceProof=dict(sha256=g.SOURCE_SHA,sourceCommit=g.SOURCE_COMMIT,archiveRows=g.ARCHIVE_ROWS,
      sampleStart="2022-01-01 00:00:00",sampleEndExclusive="2025-01-01 00:00:00",sampleRows=1059773,
      holdoutScored=False,independentCalendarVerified=False,observedAvailabilityVerified=False),report=dict(action="WAIT",status="development_cfd_bid_regularized_only",
      version="aurum-regularized-path-v2",sourceRowsRead=1059773,trainingDays=126,calibrated=False,holdoutScored=False,independentCalendarVerified=False,
      observedAvailabilityVerified=False,productNetVerified=False,productionEligible=False,development=copy.deepcopy(row),validation=copy.deepcopy(row)))
    return {"tick":tick,"news":news,"aurum":aurum}


class TestSupplementalGate(unittest.TestCase):
    def setUp(self): self.f=fixtures()
    def evaluate(self): return g.evaluate({k:log(v) for k,v in self.f.items()})
    def test_complete_rejection(self):
        r=self.evaluate()
        self.assertEqual(r["exploratoryTradeCandidates"],[])
        self.assertEqual((r["aurumValidationBeatsBothBrier"],r["aurumValidationBeatsZeroMAE"]),(0,0))
        self.assertFalse(r["productionApproved"])
        self.assertFalse(r["holdoutPermitted"])
    def test_duplicate(self):
        logs={k:log(v) for k,v in self.f.items()}
        logs["news"]*=2
        with self.assertRaisesRegex(ValueError,"exactly one"): g.evaluate(logs)
    def test_wrong_checkout(self):
        logs={k:log(v) for k,v in self.f.items()}
        logs["news"]=logs["news"].replace(g.JOBS["news"][0].encode(),b"0"*40)
        with self.assertRaisesRegex(ValueError,"expected checkout"): g.evaluate(logs)
    def test_missing_log(self):
        self.f.pop("news")
        with self.assertRaises(ValueError): self.evaluate()
    def test_source_mismatch(self):
        self.f["news"]["sourceSha256"]="a"*64
        with self.assertRaisesRegex(ValueError,"different source"): self.evaluate()
    def test_incomplete_arm(self):
        self.f["tick"]["report"]["results"]["validation"].pop("tick_weighted")
        with self.assertRaises(ValueError): self.evaluate()
    def test_event_count(self):
        self.f["news"]["results"]["development"]["cpi"]["5min_reversal"]["status"]["closed"]=23
        with self.assertRaisesRegex(ValueError,"event status mismatch"): self.evaluate()
    def test_cost_mismatch(self):
        self.f["news"]["results"]["reused_2024"]["cpi"]["5min_continuation"]["costResults"].pop("2")
        with self.assertRaises(ValueError): self.evaluate()
    def test_boolean_metric(self):
        self.f["tick"]["report"]["results"]["development"]["tick_weighted"]["costResults"]["1"]["netPct"]=True
        with self.assertRaisesRegex(ValueError,"invalid metric"): self.evaluate()
    def test_holdout_excluded(self):
        self.f["aurum"]["sourceProof"]["sampleEndExclusive"]="2026-01-01 00:00:00"
        with self.assertRaisesRegex(ValueError,"sample boundary"): self.evaluate()
    def test_wrong_baseline(self):
        self.f["aurum"]["report"]["validation"]["paths"][0]["all"]["halfBrier"]=.5
        with self.assertRaisesRegex(ValueError,"wrong half baseline"): self.evaluate()
    def test_wrong_horizon(self):
        self.f["aurum"]["report"]["validation"]["paths"].pop()
        with self.assertRaisesRegex(ValueError,"horizon mismatch"): self.evaluate()
    def test_paired_improvement_not_all(self):
        r=self.evaluate()
        self.assertTrue(all(x["paired"]["ridgeBrier"]<x["paired"]["analogBrier"] for x in r["aurum"]["cohorts"]["validation"]["paths"]))
        self.assertEqual(r["aurumValidationBeatsBothBrier"],0)
    def test_render(self):
        with patch.dict(os.environ,{"RENDER":"1"}),self.assertRaisesRegex(ValueError,"external executor"): self.evaluate()
    def test_claimed_production(self):
        self.f["news"]["productionApproved"]=True
        with self.assertRaises(ValueError): self.evaluate()


if __name__=="__main__": unittest.main()
