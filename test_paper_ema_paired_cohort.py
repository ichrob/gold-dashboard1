"""Offline tests for strict, ongoing EMA paired model evidence. No network or DB."""
import copy
import json
import unittest

import paper_ema_paired_cohort as cohort

T = 1795450000000
START = T - 3600000


def record(now, label="signal-a", net=-4.5, exit_source=None):
    exit_source = now-2000 if exit_source is None else exit_source
    return dict(signalKey=label, direction="LONG",
                signalKind="original-1m-follow-through",
                entryAt=T, entrySourceAt=T-1000,
                exitAt=now, exitSourceAt=exit_source,
                modelNetEur=net, assumedRoundtripCostEur=2.5,
                exitReason="no-progress-observed",
                spotProxyOnly=True, productProfitVerified=False,
                brokerFillVerified=False, secret="NEVER-SHOW-THIS")


def account(exits=0, event=None, *, start=START, epoch=0):
    return dict(exits=exits, archivedExits=0, startedAt=start,
                priorEpochs=epoch, inconclusive=0,
                recent=[copy.deepcopy(event)] if event else [])


def state(now, exits=0, event=None):
    return dict(checkedAt=now, accounts={
        n:account(exits,event) for n in cohort.ARMS})


class PairedForwardTests(unittest.TestCase):
    def test_no_backfill_and_originals_unchanged(self):
        old=state(T,exits=3,event=record(T))
        original=copy.deepcopy(old)
        new=cohort.advance(old,copy.deepcopy(old),T)
        self.assertEqual(old,original)
        self.assertEqual(new["emaPairedForward"]["pairedClosed"],0)
        self.assertEqual(new["emaPairedForward"]["validatedClosures"],
                         {a:0 for a in cohort.ARMS})
        self.assertEqual(cohort.report(new)["status"],"collecting-incomplete")
        self.assertFalse(cohort.report(new)["strategyWinnerConfirmed"])

    def test_same_original_closed_case_pairs_once_and_sums_cost_adjusted_net(self):
        old=cohort.advance(None,state(T),T)
        at=T+60000
        event=record(at)
        after=state(at,1,event)
        out=cohort.advance(old,after,at)
        v=cohort.report(out)
        self.assertEqual(v["pairedClosedCases"],1)
        self.assertEqual(v["pendingUnpairedGroups"],0)
        self.assertEqual(v["pairedModelNetAfterAssumedCostsEur"],
                         {a:-4.5 for a in cohort.ARMS})
        self.assertEqual(v["validatedClosures"],
                         {a:1 for a in cohort.ARMS})
        self.assertFalse(v["strategyWinnerConfirmed"])
        self.assertFalse(v["brokerNetVerified"])
        self.assertFalse(v["historicalCoverageComplete"])
        self.assertNotIn("NEVER-SHOW-THIS",json.dumps(v))
        # Replayed input clock does not append another close.
        again=cohort.advance(out,copy.deepcopy(out),at)
        self.assertEqual(again,out)
        # Next distinct signal adds one case; no source-record replay.
        later=at+60000
        nxt=state(later,2,record(later,"signal-b",net=1.2))
        next_out=cohort.advance(out,nxt,later)
        self.assertEqual(cohort.report(next_out)["pairedClosedCases"],2)
        self.assertEqual(cohort.report(next_out)["pairedModelNetAfterAssumedCostsEur"],
                         {a:-3.3 for a in cohort.ARMS})

    def test_missing_leg_not_mislabeled_as_zero_profit(self):
        before=cohort.advance(None,state(T),T)
        now=T+60000
        after=state(now)
        for n in cohort.ARMS[:2]:
            after["accounts"][n]=account(1,record(now))
        out=cohort.advance(before,after,now)
        v=cohort.report(out)
        self.assertEqual(v["pairedClosedCases"],0)
        self.assertEqual(v["pendingUnpairedGroups"],1)
        self.assertEqual(v["validatedClosures"][cohort.ARMS[2]],0)
        self.assertEqual(v["pairedModelNetAfterAssumedCostsEur"][cohort.ARMS[0]],0)
        self.assertFalse(v["allOriginalEntriesAndExitsPaired"])

    def test_divergent_exit_source_time_never_forms_paired_case(self):
        before=cohort.advance(None,state(T),T)
        now=T+60000
        after=state(now,1,record(now))
        after["accounts"][cohort.ARMS[2]]["recent"]=[
            record(now,exit_source=now-3000)]
        out=cohort.advance(before,after,now)
        v=cohort.report(out)
        self.assertEqual(v["pairedClosedCases"],0)
        self.assertEqual(v["mismatchedCompleteGroups"],1)
        self.assertEqual(v["pendingUnpairedGroups"],0)

    def test_missing_broker_original_or_new_epoch_excluded(self):
        before=cohort.advance(None,state(T),T)
        now=T+60000
        after=state(now,1,record(now))
        after["accounts"][cohort.ARMS[1]]["recent"][0]["brokerFillVerified"]=True
        after["accounts"][cohort.ARMS[2]]["priorEpochs"]=1
        out=cohort.advance(before,after,now)
        v=cohort.report(out)
        self.assertEqual(v["pairedClosedCases"],0)
        self.assertEqual(v["validatedClosures"][cohort.ARMS[0]],1)
        self.assertEqual(v["excludedUnverified"][cohort.ARMS[1]],1)
        self.assertEqual(v["excludedUnverified"][cohort.ARMS[2]],1)
        self.assertFalse(v["noUnknownEpochs"])

    def test_review_threshold_never_promotes_strategy_to_trading(self):
        before=cohort.advance(None,state(T),T)
        for i in range(30):
            now=T+(i+1)*60000
            after=state(now,i+1,record(now,"s-"+str(i),net=2.0))
            before=cohort.advance(before,after,now)
        v=cohort.report(before)
        self.assertEqual(v["status"],"review-required")
        self.assertEqual(v["pairedClosedCases"],30)
        self.assertTrue(v["enoughCasesForManualReview"])
        self.assertEqual(v["retainedRecentPairedCount"],12)
        self.assertEqual(v["pairedModelNetAfterAssumedCostsEur"],
                         {a:60. for a in cohort.ARMS})
        self.assertFalse(v["strategyWinnerConfirmed"])
        self.assertFalse(v["automaticPolicyChanges"])

    def test_inconsistent_stored_summary_is_not_passed_through(self):
        before=cohort.advance(None,state(T),T)
        before["emaPairedForward"]["pairedClosed"]=99
        self.assertEqual(cohort.report(before)["status"],
                         "unavailable-invalid-stored-summary")
        before["emaPairedForward"]["pairedClosed"]=0
        before["emaPairedForward"]["pending"]=[{}]*65
        self.assertEqual(cohort.report(before)["status"],
                         "unavailable-invalid-stored-summary")

    def test_optional_paired_audit_failure_never_blocks_existing_paper_entry(self):
        import independent_intraday_paper as paper
        from test_independent_intraday_paper import fixture, NOW
        from unittest.mock import patch
        bundle,market=fixture("LONG")
        with patch.object(paper.paired_cohort, "advance",
                          side_effect=RuntimeError("BROKEN-OPTIONAL-AUDIT")):
            result=paper.advance(paper.seed(NOW-120000),bundle,market,NOW)
        self.assertEqual(result["accounts"]["early800"]["entries"],1)
        self.assertEqual(result["accounts"]["flex1000"]["entries"],1)
        self.assertEqual(result["emaPairAuditError"],
                         "optional-forward-pairing-unavailable")
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (result,)
        view=paper.report(Conn())
        self.assertEqual(view["emaPairedForwardCohort"]["status"],
                         "unavailable-optional-pairing-error")
        self.assertFalse(view["emaPairedForwardCohort"]["strategyWinnerConfirmed"])
        self.assertNotIn("BROKEN-OPTIONAL-AUDIT",json.dumps(view))

    def test_existing_model_function_runs_and_keeps_same_trades(self):
        import independent_intraday_paper as paper
        from test_independent_intraday_paper import fixture, next_spot, NOW
        bundle,market=fixture("LONG")
        original=paper.advance(paper.seed(NOW-120000),bundle,market,NOW)
        self.assertEqual(original["emaPairedForward"]["pairedClosed"],0)
        next_tick=paper.advance(original,next_spot(bundle,NOW+10000,
                       bundle["spots"]["xaus"]+25),market,NOW+11000)
        for n in cohort.ARMS:
            self.assertEqual(next_tick["accounts"][n]["entries"],
                             original["accounts"][n]["entries"])
        self.assertEqual(next_tick["emaPairedForward"]["pairedClosed"],0)
        class Conn:
            def execute(self,*args):return self
            def fetchone(self):return (next_tick,)
        public=paper.report(Conn())["emaPairedForwardCohort"]
        self.assertEqual(public["pairedClosedCases"],0)
        self.assertFalse(public["strategyWinnerConfirmed"])
        self.assertFalse(public["brokerNetVerified"])


if __name__ == "__main__":
    unittest.main()
