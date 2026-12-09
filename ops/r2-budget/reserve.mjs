// Isolated D1 candidate. Do not attach to live producers without verified
// account-wide coverage, an independent reconciliation and a rollback plan.
// Reservations are burned on ambiguous responses; never reuse a reservation ID.
export async function reserveR2Budget(db, id, budget) {
  if (!db || typeof id !== 'string' || !/^[A-Za-z0-9_-]{1,96}$/.test(id) || !budget)
    return false;
  const {bytes, classA, classB} = budget;
  if (![bytes,classA,classB].every(Number.isSafeInteger) ||
      bytes < 0 || bytes > 9_000_000_000 || classA < 0 || classA > 900_000 ||
      classB < 0 || classB > 9_000_000 || classA + classB === 0 || (bytes && !classA))
    return false;
  try {
    const result = await db.prepare(`INSERT INTO bob_r2_budget_reservations_v1
      (reservation_id,now_ms,bytes,class_a,class_b) VALUES (?,?,?,?,?) RETURNING reservation_id`)
      .bind(id,Date.now(),bytes,classA,classB).all();
    // Local D1 reports two changes: the reservation INSERT and its AFTER UPDATE.
    // Require the exact returned primary key as well as both mutations; ambiguity burns the reservation.
    return result?.success === true && result?.meta?.changes === 2 &&
      Array.isArray(result.results) && result.results.length === 1 &&
      result.results[0]?.reservation_id === id;
  } catch {
    // Includes duplicate ID, quota denial, stale state, unavailable DB,
    // and a committed reservation whose response was lost. Never upload.
    return false;
  }
}
