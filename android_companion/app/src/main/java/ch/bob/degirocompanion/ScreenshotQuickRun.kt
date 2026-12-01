package ch.bob.degirocompanion

/** A screenshot supplies labels, not authority. Only known read/navigation
 * instructions can skip the extra plan dialog. Live checks still apply. */
internal object ScreenshotQuickRun {
    fun direct(app: String, steps: List<WorkflowStep>): Boolean =
        app == WorkflowAppRoute.DEGIRO && steps.size == 1 && steps.all {
            when (it.action) {
                WorkflowAction.WAIT -> LocalWorkflow.safeText(it.target)
                WorkflowAction.CLICK -> it.selectsTab && WorkflowNavigation.isTab(it.target)
                WorkflowAction.WRITE -> false
            }
        }

    fun matchingResult(app: String, request: String, startedAt: Long,
        resultApp: String, resultRequest: String, resultAt: Long): Boolean =
        startedAt > 0 && resultAt >= startedAt && app == resultApp && request == resultRequest
}
