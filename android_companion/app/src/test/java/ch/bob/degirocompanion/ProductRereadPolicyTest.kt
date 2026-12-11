package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ProductRereadPolicyTest {
    private val batch = "a".repeat(32)
    private val first = "DE000FB0CVV9"
    private val second = "DE000SQ02JQ6"
    private val now = 100000L
    private val plan = ProductRereadPolicy.State(batch, now, listOf(
        SelectiveDetailPlan.Entry(first, listOf("Geld","Brief","Anzeigezeit")),
        SelectiveDetailPlan.Entry(second, listOf("KO-Schwelle"))))

    @Test fun onlyActuallyObservedRequestedFieldsClear() {
        val partial = ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld","Brief"),setOf("Brief"),true)
        assertEquals(setOf("Brief","Anzeigezeit"), partial.entries!![0].missingFields.toSet())
        assertEquals(plan.entries!![1],partial.entries[1])
        val done = ProductRereadPolicy.afterRead(partial,batch,first,setOf("Brief","Anzeigezeit"),emptySet(),true)
        assertEquals(listOf(second),done.entries!!.map { it.isin })
    }

    @Test fun failedReadAndForeignBatchNeverClear() {
        val failed = ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld"),emptySet(),false)
        assertEquals(plan.entries!![0].missingFields.toSet(),failed.entries!![0].missingFields.toSet())
        assertEquals(plan,ProductRereadPolicy.afterRead(plan,"b".repeat(32),first,setOf("Geld"),emptySet(),true))
        assertEquals(plan,ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld"),setOf("Brief"),true))
    }

    @Test fun newListAndUnknownPlanReplaceOldMarksButOldReceiptCannotRollBack() {
        val unknown = ProductRereadPolicy.State("b".repeat(32),now+1,null)
        assertEquals(unknown,ProductRereadPolicy.accept(plan,unknown))
        assertEquals(unknown,ProductRereadPolicy.accept(unknown,plan))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(unknown,unknown.batch,listOf(first),now+1))
        val invalid = plan.copy(entries = plan.entries!! + plan.entries[0])
        assertEquals(plan,ProductRereadPolicy.accept(plan,invalid))
    }

    @Test fun onlyCurrentMatchingListIsPreselected() {
        assertEquals(listOf(first),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now+86400001L))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,"b".repeat(32),listOf(first),now))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now-1))
    }
}
