// Private ledger for the eight new paper accounts in one SQLite Durable Object.
const classicCampaign = 'classic-cloudflare-20261209';
const openingCapital = Object.freeze({
  trend800nov: 800, normal1000nov: 1000, ema3000nov: 3000, noema5000nov: 5000,
  trend1000dec: 1000, normal1000dec: 1000, early1000dec: 1000, early5m1000nov: 1000,
});
export const classicProfiles = Object.freeze(Object.keys(openingCapital));

// Use a dedicated object named for classicCampaign. Call on the first admitted
// market slot, with the study deadlines supplied by the original profile policies.
export function openClassicCampaign(storage, campaign, startAt, endsAt) {
  if (campaign !== classicCampaign || !Number.isSafeInteger(startAt) || startAt <= 0) {
    throw Error('invalid new campaign');
  }
  return storage.transactionSync(() => {
    const sql = storage.sql;
    const tables = sql.exec("SELECT name FROM sqlite_schema WHERE type='table'").toArray();
    if (tables.some(t => t.name === 'classic_campaign')) {
      const opened = sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
      if (opened.campaign !== campaign) throw Error('different campaign');
      return {status: 'already-open', startAt: opened.start_at};
    }
    if (tables.some(t => !t.name.startsWith('_cf_') && !t.name.startsWith('sqlite_'))) {
      throw Error('new campaign requires an empty ledger');
    }
    sql.exec('CREATE TABLE classic_campaign(id INTEGER PRIMARY KEY CHECK(id=1), campaign TEXT NOT NULL, start_at INTEGER NOT NULL)');
    sql.exec('CREATE TABLE receipts(slot INTEGER PRIMARY KEY, input_sha TEXT NOT NULL, result TEXT NOT NULL)');
    for (const profile of classicProfiles) {
      const endAt = endsAt?.[profile];
      if (!Number.isSafeInteger(endAt) || endAt <= startAt) throw Error('invalid study deadline');
      const table = 'bob_paper_' + profile;
      sql.exec('CREATE TABLE ' + table + '_control(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)');
      sql.exec('CREATE TABLE ' + table + '_cases(id TEXT PRIMARY KEY, day TEXT, started_at REAL, closed_at REAL, payload TEXT NOT NULL)');
      sql.exec('CREATE TABLE ' + table + '_days(day TEXT PRIMARY KEY, payload TEXT NOT NULL)');
      const capital = openingCapital[profile];
      const control = {
        version: 'paper-four-v1', portfolio: profile, campaign, startAt, endAt,
        enabled: true, status: 'scheduled', currency: 'EUR', initialCapital: capital,
        cash: capital, equity: capital, dayOpeningEquity: capital, dayProfit: 0,
        totalProfit: 0, realizedProfit: 0, costsDebitedEur: 0, activeCase: null,
      };
      sql.exec('INSERT INTO ' + table + '_control VALUES(1,?)', JSON.stringify(control));
    }
    sql.exec('INSERT INTO classic_campaign VALUES(1,?,?)', campaign, startAt);
    return {status: 'opened', startAt};
  });
}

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
    const opening = sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
    if (event.campaign !== classicCampaign || opening.campaign !== event.campaign ||
        slot < Math.floor(opening.start_at / 30000)) throw Error('wrong campaign or pre-opening slot');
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
