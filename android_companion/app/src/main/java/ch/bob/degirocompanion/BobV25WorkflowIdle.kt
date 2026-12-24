package ch.bob.degirocompanion
/** Existing general workflow is left untouched; refuse privacy changes during its active session. */
internal object BobV25WorkflowIdle {
    @JvmStatic fun isIdle(): Boolean = WorkflowService.instance?.hasActiveSession() != true
}
