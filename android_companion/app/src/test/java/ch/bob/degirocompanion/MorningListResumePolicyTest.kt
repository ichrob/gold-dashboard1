package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class MorningListResumePolicyTest {
    @Test fun missingPairsOverlapPartialRowsAndCountOnlyOnce() {
        val rows=org.json.JSONArray()
        fun add(code:String,vararg fields:String) {
            rows.put(org.json.JSONObject().put("code",code)
                .put("missingFields",org.json.JSONArray(fields.toList())))
        }
        repeat(2) { add("COMPLETE") }
        repeat(7) { add("PARTIAL","Geld","Brief","Anzeigezeit","Hebel") }
        assertEquals(7,MorningReadRun.missingPairCount(rows))
        add("PARTIAL","Hebel")
        add("PARTIAL","Brief")
        add("QUOTES_UNAVAILABLE","Geld","Brief")
        add("NO_QUOTES")
        assertEquals(10,MorningReadRun.missingPairCount(rows))
    }
    private val policy=MorningListResumePolicy
    @Test fun previousZurichDayRequiresSameForegroundSessionAfterLateReceipt() {
        fun checkDay(from:String,to:String,review:Boolean=false,active:Boolean=true) =
            policy.needsTodayCapture(java.time.Instant.parse(from).toEpochMilli(),
                java.time.Instant.parse(to).toEpochMilli(),review,active)
        val before="2026-01-05T22:59:00Z"
        val after="2026-01-05T23:30:00Z"
        assertTrue(checkDay(before,after))
        assertTrue(checkDay("2026-07-05T21:59:00Z","2026-07-05T22:30:00Z"))
        assertFalse(checkDay(before,after,review=true))
        assertFalse(checkDay(before,after,active=false))
        assertFalse(checkDay(after,"2026-01-06T01:00:00Z"))
        assertFalse(checkDay(after,before))
        assertFalse(checkDay(before,"2026-01-06T23:00:00Z"))
    }
    private val minute=60_000L

    @Test fun phoneOnlyRecaptureIsTerminalForTheFailedListReceipt() {
        val reason="PHONE_LIST_RECAPTURE_REQUIRED"
        assertTrue(policy.terminalVerificationFailed("read-failed","ListVerificationError",false,reason))
        assertFalse(policy.terminalVerificationFailed("processing","ListVerificationError",false,reason))
        assertFalse(policy.terminalVerificationFailed("read-failed","ListVerificationError",false,"other"))
    }

    @Test fun rejectedListDoesNotMonopolizeAnotherExplicitStart() {
        assertTrue(policy.verificationFailed("read-failed","ListVerificationError"))
        for(age in listOf(0L, 3*minute, 60*minute))
            for(resumes in 0..3)
                assertEquals(MorningListResumePolicy.Mode.NEW_LIST,
                    policy.mode(age,resumes,verificationFailed=true))
    }

    @Test fun missingSavedReceiptCannotHoldFreshOwnerStartIndefinitely() {
        assertFalse(policy.receiptUnavailableForFreshCapture(2,true,false,null))
        assertTrue(policy.receiptUnavailableForFreshCapture(3,true,false,null))
        assertTrue(policy.receiptUnavailableForFreshCapture(3,true,true,""))
        assertTrue(policy.receiptUnavailableForFreshCapture(3,true,true,"missing"))
        assertTrue(policy.receiptUnavailableForFreshCapture(4,true,true,"not-found"))
        assertFalse(policy.receiptUnavailableForFreshCapture(100,false,false,null))
        for(stage in listOf("reading","waiting-memory","read-failed",
            "synced","superseded"))
            assertFalse(policy.receiptUnavailableForFreshCapture(100,true,true,stage))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,
            policy.mode(15*minute,1,receiptUnconfirmed=true))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,
            policy.mode(120*minute,0,receiptUnconfirmed=true))
        // Valid previous receipts are never treated as missing, regardless
        // of how many HTTP status checks have elapsed.
        assertFalse(policy.receiptUnavailableForFreshCapture(100,true,true,"reading"))
    }

    @Test fun unknownTransportAndMemoryStatesAreNotRejectedLists() {
        for(stage in listOf(null,"reading","waiting-memory","synced","superseded"))
            assertFalse(policy.verificationFailed(stage,"ListVerificationError"))
        for(error in listOf(null,"MemoryError","InterruptedWorker","ConnectionError"))
            assertFalse(policy.verificationFailed("read-failed",error))
        assertEquals(MorningListResumePolicy.Mode.RETRY_TRANSFER,
            policy.mode(0,0,verificationFailed=false))
    }

    @Test fun onlyTerminalEnhancedFailureMayStartFreshCaptureInSameSession() {
        assertTrue(policy.terminalVerificationFailed("read-failed","ListVerificationError",true))
        assertFalse(policy.terminalVerificationFailed("read-failed","ListVerificationError",false))
        for(stage in listOf(null,"reading","waiting-memory","synced","superseded"))
            assertFalse(policy.terminalVerificationFailed(stage,"ListVerificationError",true))
        for(error in listOf(null,"MemoryError","InterruptedWorker","ConnectionError"))
            assertFalse(policy.terminalVerificationFailed("read-failed",error,true))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,
            policy.mode(96*minute,0,verificationFailed=true))
    }

    @Test fun recentUnfinishedBatchCanRetryOriginalUploadOnlyWithinBoundedAttempts() {
        assertEquals(MorningListResumePolicy.Mode.RETRY_TRANSFER,policy.mode(0,0))
        assertEquals(MorningListResumePolicy.Mode.RETRY_TRANSFER,policy.mode(14*minute,1))
        assertEquals(MorningListResumePolicy.Mode.RETRY_TRANSFER,policy.mode(15*minute,0))
        assertEquals(MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,policy.mode(15*minute,2))
    }

    @Test fun lateServerConfirmationIsStatusOnlyAndDoesNotReuploadPrivateImages() {
        assertEquals(MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,policy.mode(16*minute,0))
        assertEquals(MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,policy.mode(80*minute,1))
        assertEquals(MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,policy.mode(179*minute,2))
        assertEquals(MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,policy.mode(180*minute,0))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(181*minute,0))
    }

    @Test fun expiredAndOverretriedBatchesNeverHijackNewUserStart() {
        for(age in listOf(-1L,181*minute,24*60*minute,24*60*minute+1))
            assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(age,3))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(-1L,0))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(3*minute,4))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(3*minute,-1))
        assertEquals(MorningListResumePolicy.Mode.NEW_LIST,policy.mode(60*minute,3))
    }

    @Test fun allowOneBoundedReceiptInsteadOfReupload() {
        fun allow(age:Long,received:Boolean=true,failed:Boolean=true,attempted:Boolean=false) =
            policy.mayReconcile(age,received,failed,attempted)
        assertTrue(allow(16*60*minute))
        assertTrue(allow(24*60*minute))
        assertFalse(allow(24*60*minute+1))
        assertFalse(allow(-1))
        assertFalse(allow(14*minute))
        assertFalse(allow(25*minute,received=false))
        assertFalse(allow(25*minute,failed=false))
        assertFalse(allow(25*minute,attempted=true))
    }

    @Test fun requireBothBatchIdsAndTenRows() {
        val id="a".repeat(32)
        fun ok(outer:String?=id,inner:String?=id,accepted:Boolean=true,
               stage:String?="synced",count:Any?=10) =
            policy.confirmed(id,outer,inner,accepted,stage,count)
        assertTrue(ok())
        assertFalse(ok(outer="b".repeat(32)))
        assertFalse(ok(inner="b".repeat(32)))
        assertFalse(ok(inner=null))
        assertFalse(ok(accepted=false))
        assertFalse(ok(stage="superseded"))
        assertFalse(ok(stage="read-failed"))
        assertFalse(ok(count=9))
        assertFalse(ok(count="10"))
        assertFalse(ok(count=null))
    }
    @Test fun localResearchNeverBecomesAnUploadOrAnAcknowledgement() {
        val preview = """{"researchOnly":true,"listSource":"unverified-local-gold-preview"}"""
        val records = mapOf(RunOutbox.CURRENT to preview,RunOutbox.RESUME to preview,
            RunOutbox.PREFIX+"local" to preview,RunOutbox.PREFIX+"unknown" to "{",
            RunOutbox.PREFIX+"normal" to """{"listBatchId":"expected"}""")
        val d = MorningReadRun.deliveryCounts(records)
        assertFalse(d.getBoolean("currentPending"))
        assertFalse(d.getBoolean("currentConfirmed"))
        assertEquals(2,d.getInt("archivedPending"))
        assertEquals(3,RunOutbox.archivedPending(records))
        assertFalse(MorningReadRun.deliveryCounts(records-RunOutbox.CURRENT).getBoolean("currentConfirmed"))
        assertTrue(MorningReadRun.deliveryCounts(mapOf(RunOutbox.CURRENT to "bad")).getBoolean("currentPending"))
        assertTrue(MorningReadRun.deliveryCounts(mapOf(RunOutbox.RESUME to "{}")).getBoolean("currentConfirmed"))
    }
}
