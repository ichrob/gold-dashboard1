package ch.bob.degirocompanion

/** Fixed artificial traces only; no actual broker account, outside UI, or submission path. */
internal object OfflineOrderTraceLab {
    const val KEY = "offline_trace_proof"
    const val TOTAL = 18
    private const val ID = "FIXTURE-A"
    private const val QTY = 3
    private enum class State { PREPARED, SUBMITTED, OPEN, PARTIAL, FILLED, REJECTED, CANCELLED, UNKNOWN }
    private class Trace {
        var state = State.PREPARED; var filled = 0; var seq = 0; var submissions = 0; var accepted = 0; var refused = 0
        fun terminal() = state in setOf(State.FILLED, State.REJECTED, State.CANCELLED, State.UNKNOWN)
        fun clickReceipt(verifiedLocalClick: Boolean): Boolean {
            if (!verifiedLocalClick || state != State.PREPARED || submissions != 0) { refused++; return false }
            submissions++; state = State.SUBMITTED; accepted++; return true
        }
        fun observe(id: String, next: Int, target: State, count: Int): Boolean {
            if (id != ID || next != seq+1 || terminal() || state == State.PREPARED || count !in filled..QTY) { refused++; return false }
            val allowed = when (target) {
                State.OPEN -> count == 0 && state in setOf(State.SUBMITTED, State.OPEN)
                State.PARTIAL -> count in 1 until QTY && state in setOf(State.SUBMITTED, State.OPEN, State.PARTIAL)
                State.FILLED -> count == QTY
                State.REJECTED -> count == 0 && state == State.SUBMITTED
                State.CANCELLED, State.UNKNOWN -> count == filled
                else -> false
            }
            if (!allowed) { refused++; return false }
            state = target; filled = count; seq = next; accepted++; return true
        }
        fun matches(expected: State, count: Int, observed: Int, bad: Int) =
            state == expected && filled == count && accepted == observed && refused == bad && submissions == 1
        fun ok(s: Int, target: State, count: Int) = observe(ID, s, target, count)
    }
    private fun start() = Trace().apply { check(clickReceipt(true)) }
    private fun scenario(n: Int): Boolean {
        val t = if (n == 8) Trace() else start()
        return with(t) { when (n) {
            0 -> matches(State.SUBMITTED,0,1,0)
            1 -> ok(1,State.OPEN,0) && matches(State.OPEN,0,2,0)
            2 -> ok(1,State.FILLED,3) && matches(State.FILLED,3,2,0)
            3 -> ok(1,State.OPEN,0) && ok(2,State.PARTIAL,1) && ok(3,State.FILLED,3) && matches(State.FILLED,3,4,0)
            4 -> ok(1,State.REJECTED,0) && matches(State.REJECTED,0,2,0)
            5 -> ok(1,State.PARTIAL,1) && ok(2,State.CANCELLED,1) && matches(State.CANCELLED,1,3,0)
            6 -> ok(1,State.UNKNOWN,0) && !clickReceipt(true) && matches(State.UNKNOWN,0,2,1)
            7 -> !clickReceipt(true) && matches(State.SUBMITTED,0,1,1)
            8 -> !clickReceipt(false) && state == State.PREPARED && submissions == 0 && accepted == 0 && refused == 1
            9 -> !observe("FIXTURE-B",1,State.FILLED,3) && matches(State.SUBMITTED,0,1,1)
            10 -> ok(1,State.OPEN,0) && !ok(1,State.FILLED,3) && matches(State.OPEN,0,2,1)
            11 -> !ok(2,State.FILLED,3) && matches(State.SUBMITTED,0,1,1)
            12 -> !ok(1,State.FILLED,4) && matches(State.SUBMITTED,0,1,1)
            13 -> ok(1,State.PARTIAL,2) && !ok(2,State.PARTIAL,1) && matches(State.PARTIAL,2,2,1)
            14 -> ok(1,State.FILLED,3) && !ok(2,State.CANCELLED,3) && matches(State.FILLED,3,2,1)
            15 -> !ok(1,State.FILLED,1) && matches(State.SUBMITTED,0,1,1)
            16 -> ok(1,State.PARTIAL,1) && !ok(2,State.OPEN,0) && matches(State.PARTIAL,1,2,1)
            17 -> ok(1,State.PARTIAL,1) && ok(2,State.UNKNOWN,1) && !clickReceipt(true) && matches(State.UNKNOWN,1,3,1)
            else -> false
        } }
    }
    @JvmStatic fun run() = (0 until TOTAL).count(::scenario)
    @JvmStatic fun proof() = "FIXED_SYNTHETIC_TRACE_V1:${run()}/$TOTAL"
    @JvmStatic fun verified(receipt: String?) = run() == TOTAL && receipt == "FIXED_SYNTHETIC_TRACE_V1:$TOTAL/$TOTAL"
}
