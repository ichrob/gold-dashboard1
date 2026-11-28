package ch.bob.degirocompanion

/** Throttle automatic retries of an unchanged, already-deferred local report.
 * Explicit user retries are never throttled. No product fields are inspected. */
internal object DetailAutoRetryPolicy {
    const val DEFERRED_COOLDOWN_MS = 6L * 60 * 60 * 1000
    /** A fixed rejected payload is retained locally, not automatically resent
     * forever. New outbox content, new app code and explicit manual retry are
     * eligible; transient transport errors use the existing retry path. */
    fun allowedHttp400(rejectedDigests:Set<String>, rejectedVersion:Int,
                       digest:String, version:Int):Boolean =
        rejectedVersion!=version || digest !in rejectedDigests
    fun rememberHttp400(rejectedDigests:Set<String>, digest:String):Set<String> =
        (rejectedDigests - digest).takeLastBounded(239) + digest

    private fun Set<String>.takeLastBounded(limit:Int):Set<String> = toList().takeLast(limit).toSet()
    fun allowed(lastState:String?, lastAt:Long, sameOutbox:Boolean, now:Long):Boolean {
        if(lastState!="DEFERRED" || !sameOutbox) return true
        if(lastAt<=0 || now<lastAt) return true
        return now-lastAt>=DEFERRED_COOLDOWN_MS
    }
}
