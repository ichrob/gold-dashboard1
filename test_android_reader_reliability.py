"""Integration contracts for bounded streaming and targeted device navigation."""
from pathlib import Path
import unittest
BASE=Path(__file__).parent/'android_companion/app/src/main/java/ch/bob/degirocompanion'
class ReaderReliability(unittest.TestCase):
    def test_streaming_preserves_active_outbox_and_runs_only_after_persistence(self):
        transfer=(BASE/'ProductDetailDelivery.kt').read_text()
        stream=transfer.split('fun streamCurrent(',1)[1].split('private fun finish(',1)[0]
        self.assertNotIn('acknowledge(',stream)
        self.assertIn('PhoneDiagnostics.paired(c)',stream)
        self.assertIn('MorningReadRun.streamSnapshot(c)',stream)
        self.assertIn('commitStreamReceipt(app,session,snapshot,response)',stream)
        self.assertIn('streamAgain=true;return',stream)
        run=(BASE/'MorningReadRun.kt').read_text().split('fun outcome(',1)[1]
        self.assertLess(run.index('event(c,finalCode)'),run.index('ProductDetailDelivery.streamCurrent(c)'))
        self.assertIn('if(MorningReadRun.running || !PhoneDiagnostics.paired(c) || session==null)',transfer)
    def test_both_delivery_paths_require_the_exact_receipt_policy(self):
        transfer=(BASE/'ProductDetailDelivery.kt').read_text()
        gate='DetailUploadReceiptPolicy.confirms(response,batch,revision)'
        commit=transfer.split('internal fun commitOriginalReceipt(',1)[1].split('private fun appVersion(',1)[0]
        stream=transfer.split('fun streamCurrent(',1)[1].split('private fun finish(',1)[0]
        final=transfer.split('private fun next(',1)[1]
        self.assertEqual(2,commit.count(gate))
        self.assertEqual(2,commit.count('PhoneDiagnostics.commitDetailReceipt(c,session)'))
        self.assertIn('MorningReadRun.acknowledgeOriginal(c,original.first,original.second,syncedBatch)',commit)
        self.assertIn('MorningReadRun.streamSnapshotCurrent(c,snapshot)',commit)
        self.assertIn('commitStreamReceipt(app,session,snapshot,response)',stream)
        self.assertIn('commitOriginalReceipt(c,p.session,entry,response,syncedBatch)',final)
        self.assertIn('PhoneDiagnostics.detailSessionCurrent(c,p.session)',final)
        self.assertNotIn('response.optBoolean("saved")',transfer)
        self.assertNotIn('response.optInt("revision")',transfer)
        self.assertNotIn('MorningReadRun.acknowledge(',transfer)
        runner=(Path(__file__).parent/'ops/ci/run-workflow-device-tests.sh').read_text()
        self.assertIn('DetailUploadReceiptDeviceTest',runner.split('classes=(',1)[1].split(')',1)[0])
        transport=(BASE/'PhoneDiagnostics.kt').read_text()
        device=transport.split('private fun sendDevice(',1)[1].split('fun disable(',1)[0]
        self.assertIn('check(it.opt("ok")==true)',device)
        workflow=transport.split('fun deliverWorkflowReport(',1)[1].split('private fun workflowReportStatus(',1)[0]
        self.assertIn('response.opt("reportId") as? String, response.opt("saved")==true',workflow)
    def test_refresh_is_explicit_cancellable_bounded_and_reuses_login(self):
        activity=(BASE/'ProductReadActivity.kt').read_text()
        self.assertIn('selected.size in 1..3',activity)
        self.assertIn('ordered.all { it in selected }',activity)
        self.assertIn('refreshPreparing=false;statusHandler',activity)
        self.assertIn('if(!refreshTickets.accepts(refreshTicket) || !refreshPreparing || isFinishing || isDestroyed)',activity)
        self.assertIn('val refreshTicket=refreshTickets.issue()',activity)
        self.assertIn('refreshTickets.cancel();refreshPreparing=false',activity)
        self.assertIn('detailRefresh=intent',activity)
        self.assertIn('PhoneDiagnostics.keypadTestVerified(this)',activity)
        service=(BASE/'ProductReadService.kt').read_text()
        self.assertIn('detailRefresh.entries.associate { it.isin to it.missingFields },detailRefresh.listAt',service)
        self.assertRegex(service,
            r'sessionOnly,freshGold,\s*detailRefresh,entryReadOnly,resumeAfterOwnerUnlock\)')
        # Exact 1..3 targeted refresh still routes into the unchanged shared
        # MorningReadRun reader; the new entry-only mode cannot widen it.
        self.assertIn('if(detailRefresh!=null) MorningReadRun.beginDiscovered(',service)
