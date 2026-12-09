// Internal adapter for a restored classic ledger in a SQLite Durable Object.
// The caller owns the exclusive writer grant and validates the original inputs
// and trading window. No HTTP/RPC endpoint or account initialization lives here.
export const classicProfiles = Object.freeze([
  'trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov',
]);

// applyProfile executes the local model writes synchronously via sql.exec.
// A model must use this transaction-bound handle for *every* financial write.
export function commitClassicSlot(storage, event, applyProfile, checkFreshness) {
  const {slot,inputSha,previousSlot} = event;
  if (!Number.isSafeInteger(slot) || slot < 0 || typeof inputSha !== 'string' ||
      !/^[a-f0-9]{64}$/.test(inputSha) ||
      !(previousSlot === null || (Number.isSafeInteger(previousSlot) && previousSlot >= 0))) {
    throw Error('invalid classic slot');
  }
  return storage.transactionSync(() => {
    const sql = storage.sql;
    const prior = sql.exec('SELECT input_sha,result FROM receipts WHERE slot=?',slot).toArray()[0];
    if (prior) {
      if (prior.input_sha !== inputSha) throw Error('conflicting slot');
      return {status:'duplicate',accounts:JSON.parse(prior.result)};
    }
    const latest = sql.exec('SELECT MAX(slot) AS slot FROM receipts').one().slot;
    if (latest !== previousSlot || (latest !== null && slot <= latest)) throw Error('stale predecessor');
    // The original caller reads the same controls to calculate inputs and
    // passes the corresponding previousSlot. Never manufacture opening balances.
    let active = true;
    const exec = (statement,...params) => {
      if (!active) throw Error('classic transaction ended');
      return sql.exec(statement,...params);
    };
    try {
      const accounts = {};
      for (const profile of classicProfiles) {
        const query = 'SELECT payload FROM bob_paper_' + profile + '_control WHERE id=1';
        const before = JSON.parse(exec(query).one().payload);
        if (before.portfolio !== profile) throw Error('source profile mismatch');
        // Undefined is the only supported return; in particular an async model
        // cannot commit work past the transaction boundary.
        if (applyProfile(exec,profile,before) !== undefined) throw Error('synchronous model required');
        const after = JSON.parse(exec(query).one().payload);
        if (after.portfolio !== profile || !Number.isFinite(after.cash) ||
            !Number.isFinite(after.equity) || !Number.isFinite(after.costsDebitedEur ?? 0)) {
          throw Error('invalid model control');
        }
        accounts[profile] = {cash:after.cash,equity:after.equity,costs:after.costsDebitedEur ?? 0,
          active:after.activeCase ?? null};
      }
      if (checkFreshness() !== true) throw Error('expired before commit');
      exec('INSERT INTO receipts(slot,input_sha,result) VALUES(?,?,?)',slot,inputSha,JSON.stringify(accounts));
      return {status:'booked',accounts};
    } finally {
      active = false;
    }
  });
}
