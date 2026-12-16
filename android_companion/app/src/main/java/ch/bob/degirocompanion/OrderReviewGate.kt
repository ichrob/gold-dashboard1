package ch.bob.degirocompanion

import java.math.BigDecimal
import java.security.MessageDigest
import java.util.UUID

/** Structured, independently observed values only. Never populate observed fields from the draft. */
internal data class OrderReviewValues(
    val isin: String,
    val side: String,
    val quantity: Long,
    val type: String,
    val limitMinor: Long,
    val quoteMinor: Long,
    val currency: String,
    val validity: String,
    val venue: String,
    val feeMinor: Long,
    val totalMinor: Long,
    val availableMinor: Long,
    val dayUsedMinor: Long
)

internal data class OrderReviewRequest(
    val orderId: String,
    val expected: OrderReviewValues,
    val maxSlippageBps: Long,
    val maxFeeMinor: Long,
    val maxOrderMinor: Long,
    val maxDayMinor: Long
)

internal data class OrderReviewObservation(
    val values: OrderReviewValues?,
    val windowIdentity: String,
    val complete: Boolean,
    val unexpectedDialog: Boolean,
    val readAtElapsedMs: Long
)

/** Implementations must atomically reserve an order ID durably, never retry an uncertain outcome. */
internal interface OrderReviewLedger {
    fun reserveOnce(orderId: String): Boolean
    fun audit(event: OrderReviewAudit)
}

internal data class OrderReviewAudit(
    val atEpochMs: Long,
    val orderId: String,
    val snapshotId: String?,
    val result: String,
    val reason: String,
    val expected: OrderReviewValues,
    val observed: OrderReviewValues?
)

/** This class authorizes only a handoff to the owner. No broker/UI click API is present. */
internal class OrderReviewGate(
    private val ledger: OrderReviewLedger,
    private val elapsed: () -> Long,
    private val epoch: () -> Long,
    private val ttlMs: Long = 45_000L
) {
    init { require(ttlMs in 30_000L..60_000L) }

    data class Snapshot internal constructor(
        val id: String, val hash: String, val expiresAtElapsedMs: Long,
        val request: OrderReviewRequest, val observation: OrderReviewObservation,
        val dryRun: Boolean
    )
    data class Result(val code: String, val snapshot: Snapshot? = null)
    private var pending: Snapshot? = null
    private var approvedAt: Long? = null

    private val excludedVenue = Regex("""(?i)OTC|over[ ._-]*the[ ._-]*counter|swiss[ ._-]*dots""")

    private fun valid(v: OrderReviewValues): Boolean =
        SeriesEvidence.validIsin(v.isin) &&
        v.side in setOf("BUY", "SELL") && v.type == "LIMIT" &&
        v.quantity > 0 && v.limitMinor > 0 && v.quoteMinor > 0 &&
        Regex("[A-Z]{3}").matches(v.currency) &&
        v.validity.isNotBlank() && v.venue.isNotBlank() &&
        !excludedVenue.containsMatchIn(v.venue) &&
        v.feeMinor >= 0 && v.totalMinor > 0 && v.availableMinor >= 0 && v.dayUsedMinor >= 0

    private fun check(r: OrderReviewRequest, o: OrderReviewObservation, now: Long): String? {
        val v = o.values ?: return "MISSING_FIELDS"
        val e = r.expected
        if (!o.complete || o.unexpectedDialog || o.windowIdentity.isBlank()) return "UNSAFE_SCREEN"
        if (o.readAtElapsedMs < 0 || now < o.readAtElapsedMs || now - o.readAtElapsedMs > 2_000L) return "STALE_SCREEN"
        if (r.orderId.isBlank() || !valid(e) || !valid(v) ||
            r.maxSlippageBps !in 0..1000 || r.maxFeeMinor < 0 ||
            r.maxOrderMinor <= 0 || r.maxDayMinor <= 0) return "INVALID_FIELDS_OR_LIMITS"
        if (v.isin != e.isin || v.side != e.side || v.quantity != e.quantity || v.type != e.type ||
            v.currency != e.currency || v.validity != e.validity || v.venue != e.venue ||
            v.limitMinor != e.limitMinor) return "ORDER_MISMATCH"
        val expectedQuote = BigDecimal.valueOf(e.quoteMinor)
        val delta = BigDecimal.valueOf(v.quoteMinor).subtract(expectedQuote).abs()
        if (delta.multiply(BigDecimal.valueOf(10_000L)) >
            expectedQuote.multiply(BigDecimal.valueOf(r.maxSlippageBps))) return "QUOTE_SLIPPAGE"
        if (v.feeMinor != e.feeMinor || v.feeMinor > r.maxFeeMinor) return "FEE_MISMATCH"
        // Conservative gross exposure plus fees for both sides. All amounts are in the same currency/minor unit.
        val exposure = try { Math.addExact(Math.multiplyExact(v.quantity, v.limitMinor), v.feeMinor) }
            catch (_: ArithmeticException) { return "AMOUNT_OVERFLOW" }
        val daily = try { Math.addExact(v.dayUsedMinor, exposure) }
            catch (_: ArithmeticException) { return "AMOUNT_OVERFLOW" }
        if (v.totalMinor != exposure || v.totalMinor != e.totalMinor ||
            v.availableMinor != e.availableMinor || v.dayUsedMinor != e.dayUsedMinor) return "ACCOUNT_OR_TOTAL_MISMATCH"
        if (exposure > r.maxOrderMinor || daily > r.maxDayMinor ||
            (v.side == "BUY" && exposure > v.availableMinor)) return "BUDGET_EXCEEDED"
        return null
    }

    private fun hash(s: Snapshot): String {
        fun fields(v: OrderReviewValues) = listOf(v.isin,v.side,v.quantity,v.type,v.limitMinor,
            v.quoteMinor,v.currency,v.validity,v.venue,v.feeMinor,v.totalMinor,v.availableMinor,v.dayUsedMinor)
        val r = s.request
        val parts = listOf(s.id, s.expiresAtElapsedMs, s.dryRun, r.orderId,
            r.maxSlippageBps,r.maxFeeMinor,r.maxOrderMinor,r.maxDayMinor,
            s.observation.windowIdentity) + fields(r.expected) + fields(requireNotNull(s.observation.values))
        val canonical = parts.joinToString("") { val str=it.toString(); "${str.length}:$str" }
        return MessageDigest.getInstance("SHA-256").digest(canonical.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 255) }
    }

    private fun log(r: OrderReviewRequest, o: OrderReviewObservation, id: String?, result: String, reason: String): Boolean =
        try { ledger.audit(OrderReviewAudit(epoch(),r.orderId,id,result,reason,r.expected,o.values)); true }
        catch (_: Exception) { false }

    @Synchronized fun prepare(r: OrderReviewRequest, o: OrderReviewObservation, dryRun: Boolean = true): Result {
        cancel()
        val now=try { elapsed() } catch (_: Exception) { log(r,o,null,"BLOCKED","CLOCK_ERROR"); return Result("CLOCK_ERROR") }
        val error=check(r,o,now)
        if(error!=null) {
            log(r,o,null,"BLOCKED",error)
            return Result(error)
        }
        val expires=try { Math.addExact(now,ttlMs) } catch (_: ArithmeticException) { return Result("CLOCK_ERROR") }
        val raw=Snapshot(UUID.randomUUID().toString(),"",expires,r,o,dryRun)
        val s=raw.copy(hash=hash(raw))
        if(!log(r,o,s.id,"PASSED","SNAPSHOT_CREATED")) return Result("AUDIT_FAILED")
        pending=s
        return Result("AWAITING_OWNER_GO",s)
    }

    /** Invoke only from the owner's explicit local Go control, never from a remote intent or draft. */
    @Synchronized fun approve(snapshotId: String, snapshotHash: String): Boolean {
        val s=pending ?: return false
        val now=try { elapsed() } catch (_: Exception) { cancel(); log(s.request,s.observation,s.id,"BLOCKED","CLOCK_ERROR"); return false }
        if(approvedAt!=null || now !in s.observation.readAtElapsedMs until s.expiresAtElapsedMs ||
            s.id!=snapshotId || s.hash!=snapshotHash) {
            log(s.request,s.observation,s.id,"BLOCKED","INVALID_GO"); cancel(); return false
        }
        if(!log(s.request,s.observation,s.id,"PASSED","OWNER_GO")) { cancel(); return false }
        approvedAt=now
        return true
    }

    /** A fresh identical screen is mandatory. Consume even on failure; never automatically retry. */
    @Synchronized fun consume(fresh: OrderReviewObservation): Result {
        val s=pending ?: return Result("NO_SNAPSHOT")
        val go=approvedAt
        cancel()
        val now=try { elapsed() } catch (_: Exception) { log(s.request,fresh,s.id,"BLOCKED","CLOCK_ERROR"); return Result("CLOCK_ERROR") }
        val error=when {
            go==null -> "NO_OWNER_GO"
            now !in s.observation.readAtElapsedMs until s.expiresAtElapsedMs -> "SNAPSHOT_EXPIRED"
            check(s.request,fresh,now)!=null -> check(s.request,fresh,now)
            fresh.windowIdentity!=s.observation.windowIdentity || fresh.values!=s.observation.values -> "SNAPSHOT_CHANGED"
            fresh.readAtElapsedMs<=go -> "STALE_SCREEN"
            else -> null
        }
        if(error!=null) { log(s.request,fresh,s.id,"BLOCKED",error); return Result(error) }
        if(s.dryRun) return Result(if(log(s.request,fresh,s.id,"SIMULATED","DRY_RUN_NO_CLICK")) "DRY_RUN_NO_CLICK" else "AUDIT_FAILED")
        // Live mode only hands off to the owner; this is NOT proof of an executed order.
        val reserved=try { ledger.reserveOnce(s.request.orderId) } catch (_: Exception) { false }
        if(!reserved) { log(s.request,fresh,s.id,"BLOCKED","DUPLICATE_OR_LEDGER_ERROR"); return Result("DUPLICATE_OR_LEDGER_ERROR") }
        return Result(if(log(s.request,fresh,s.id,"PASSED","OWNER_HANDOFF_ONLY")) "OWNER_HANDOFF_ONLY" else "AUDIT_FAILED")
    }

    @Synchronized fun cancel() { pending=null; approvedAt=null }
}
