package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class WorkflowRepairTest {
    private val id = "ab00f229-8dbc-47aa-a16f-d48e24ec32c2"

    @Test fun openRepairIdRequiresOpenStateAndUuid() {
        assertEquals(id, WorkflowRepair.openId("OPEN", id))
        assertNull(WorkflowRepair.openId("DEVICE_CONFIRMED", id))
        assertNull(WorkflowRepair.openId("OPEN", "not-a-case-id"))
        assertNull(WorkflowRepair.openId(null, id))
        assertNull(WorkflowRepair.openId("OPEN", null))
    }
}
