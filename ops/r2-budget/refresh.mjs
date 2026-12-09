// Isolated candidate, NOT a provider-evidence verifier or live writer.
// A trusted private admission owner must independently certify the baseline
// and contiguous account-wide gap (including all clients/in-flight usage).
// This only merges that already-verified evidence into an existing verified
// month. It cannot initialize, re-enable, roll over or release reservations.
export async function refreshR2Budget(db, snapshot) {
  if (!db || !snapshot || snapshot.coverageVerified !== true ||
      snapshot.standardOnlyVerified !== true) return false;
  const {periodStartMs, periodEndMs, observedMs, peakBytesUpper,
    classAUpper, classBUpper} = snapshot;
  if (![periodStartMs,periodEndMs,observedMs,peakBytesUpper,classAUpper,classBUpper]
        .every(n => Number.isSafeInteger(n) && n >= 0) ||
      periodStartMs >= periodEndMs || observedMs < periodStartMs ||
      observedMs >= periodEndMs) return false;
  try {
    // One atomic guarded UPDATE. Never write the reserved_* columns; older
    // reservations may also be represented in the new bound. Double counting
    // remains deliberately conservative until separate reconciliation.
    const result = await db.prepare(`UPDATE bob_r2_budget_state_v1 SET
      observed_ms = ?,
      peak_bytes_upper = MAX(peak_bytes_upper, ?),
      class_a_upper = MAX(class_a_upper, ?),
      class_b_upper = MAX(class_b_upper, ?)
      WHERE singleton = 1 AND coverage_verified = 1 AND standard_only = 1
        AND period_start_ms = ? AND period_end_ms = ?
        AND period_start_ms = CAST(strftime('%s','now','start of month') AS INTEGER)*1000
        AND period_end_ms = CAST(strftime('%s','now','start of month','+1 month') AS INTEGER)*1000
        AND observed_ms < ?
        AND EXISTS (SELECT 1 FROM bob_r2_budget_status_v1
          WHERE singleton=1 AND db_now_ms >= ? AND db_now_ms - ? <= 300000)
      RETURNING observed_ms, period_start_ms, period_end_ms`)
      .bind(observedMs,peakBytesUpper,classAUpper,classBUpper,
        periodStartMs,periodEndMs,observedMs,observedMs,observedMs).all();
    const row = result?.results?.[0];
    return result?.success === true && result?.meta?.changes === 1 &&
      Array.isArray(result.results) && result.results.length === 1 &&
      row?.observed_ms === observedMs && row?.period_start_ms === periodStartMs &&
      row?.period_end_ms === periodEndMs;
  } catch {
    // An ambiguous response never constitutes a fresh verified receipt.
    return false;
  }
}
