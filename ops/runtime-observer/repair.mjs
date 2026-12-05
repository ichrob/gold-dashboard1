// Only an explicit stopped signal selects an existing idempotent actuator.
const endpoint = 'https://bob-private-scanner.onrender.com/internal/repair-worker';
const auxiliary = ['cfd-worker-stopped', 'spot-change-worker-stopped', 'comparison-worker-stopped'];

export function stoppedWorkers(scanner) {
  const codes = [];
  if (scanner?.automaticCollection?.enabled === true) {
    for (const code of auxiliary) {
      if (scanner.auxiliaryWorkers?.[code]?.running === false) codes.push(code);
    }
    if (scanner.automaticCollection.running === false) codes.push('market-worker-stopped');
  }
  if (scanner?.fibonacciMonitor?.configured === true && scanner.fibonacciMonitor.threadRunning === false)
    codes.push('background-worker-stopped');
  if (scanner?.strategyResearch?.enabled === true && scanner.strategyResearch.running === false)
    codes.push('research-worker-stopped');
  return codes;
}

export async function requestRepairs(scanner, token, get) {
  const mode = scanner?.repairSupervision;
  const result = {};
  if (mode?.state !== 'external' || mode.executor !== 'external' || mode.running !== false ||
      mode.configurationValid !== true || mode.renderAnalysisEnabled !== false) return result;
  for (const code of stoppedWorkers(scanner)) {
    result[code] = 'unconfirmed';
    if (!token) continue;
    try {
      const reply = await get(endpoint, {method:'POST', redirect:'error', signal:AbortSignal.timeout(4000),
        headers:{Authorization:'Bearer ' + token, 'X-Bob-Worker':code}});
      if (reply.ok) {
        const body = await reply.json();
        if (body.attempted === true) result[code] = 'attempted';
        if (body.attempted === false) result[code] = 'skipped';
      }
    } catch { /* Preserve the missing acknowledgement, without transport details. */ }
  }
  return result;
}

const workers = [...auxiliary, 'market-worker-stopped', 'background-worker-stopped', 'research-worker-stopped'];

function successTime(scanner, code) {
  let value;
  if (auxiliary.includes(code)) {
    const w = scanner?.auxiliaryWorkers?.[code];
    if (w?.running !== true || !w.state || ['starting','stale','error','unavailable'].includes(w.state) ||
        (code === 'comparison-worker-stopped' && w.archiveStatus !== 'loaded')) return null;
    value = w.successfulAt;
  } else if (code === 'market-worker-stopped') {
    const w = scanner?.automaticCollection;
    if (w?.running !== true || w.enabled !== true || !['ready','estimating','collecting'].includes(w.state) ||
        scanner.reasons?.includes('market-feed-not-current')) return null;
    value = w.lastCycleAt;
  } else if (code === 'background-worker-stopped') {
    const w = scanner?.fibonacciMonitor;
    if (w?.configured !== true || w.threadRunning !== true || !['active','idle'].includes(w.status) ||
        scanner.reasons?.includes('background-not-current')) return null;
    value = w.lastSuccessAt;
  } else {
    const w = scanner?.strategyResearch;
    if (w?.running !== true || w.enabled !== true || !w.phase || ['retry','unconfigured','starting'].includes(w.phase)) return null;
    value = w.lastSuccessAt;
  }
  if (typeof value === 'string' && /(?:Z|[+-]\d\d:\d\d)$/.test(value)) return Date.parse(value);
  return Number.isFinite(value) ? (value < 1e11 ? value*1000 : value) : null;
}

export function confirmRepairs(prior, scanner, attempts, checkedAt, requestedAt) {
  const receipts = {};
  for (const code of workers) {
    if (attempts[code] === 'attempted') {
      receipts[code] = {state:'awaiting-progress', attemptedAt:requestedAt};
      continue;
    }
    const prev = prior?.[code];
    if (!prev || checkedAt - prev.attemptedAt > 86400000) continue;
    if (prev.state === 'verified') {
      receipts[code] = prev;
      continue;
    }
    const sourceAt = successTime(scanner, code);
    const row = {state:'awaiting-progress', attemptedAt:prev.attemptedAt};
    if (sourceAt > prev.attemptedAt && sourceAt <= checkedAt && checkedAt-sourceAt <= 650000) {
      if (prev.firstAt && sourceAt > prev.sourceAt && checkedAt-prev.firstAt >= 20000) {
        row.state = 'verified';
        row.verifiedAt = checkedAt;
      } else {
        row.firstAt = prev.firstAt || checkedAt;
      }
      // Keep the highest observed original clock: an older revision must not
      // make a previously seen timestamp count as fresh progress on a later poll.
      row.sourceAt = prev.firstAt && Number.isFinite(prev.sourceAt)
        ? Math.max(prev.sourceAt, sourceAt) : sourceAt;
    }
    receipts[code] = row;
  }
  return receipts;
}
