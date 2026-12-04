// One provider invocation owns ten non-overlapping half-minute slots.
export async function sourceWindow(start, token, get = fetch, now = Date.now,
    sleep = ms => new Promise(resolve => setTimeout(resolve, ms)), firstSample = () => {}) {
  const first = Math.ceil((start - 2000) / 30000) * 30000;
  let missed = 0;
  for (let i = 0; i < 10; i++) {
    const slot = first + i * 30000;
    const due = slot + 2000;
    if (now() < due) await sleep(due - now());
    let outcome = 'missed-slot';
    let status = null;
    if (!token) outcome = 'missing-binding';
    else if (now() - slot < 28000) {
      outcome = 'transport-error';
      try {
        const res = await get('https://bob-private-scanner.onrender.com/internal/source-cycle', {
          method:'POST', redirect:'manual', signal:AbortSignal.timeout(8000), body:'',
          headers:{Authorization:'Bearer ' + token, 'X-Bob-Source-Slot':String(slot / 1000),
            'User-Agent':'bob-runtime-observer', Accept:'application/json'}
        });
        status = res.status;
        outcome = status === 204 ? 'accepted' : 'http-error';
      } catch { /* Keep only the allowlisted outcome. */ }
    }
    if (i === 0) firstSample({slot, outcome, status, checkedAt:now()});
    if (outcome !== 'accepted') missed++;
  }
  if (missed) throw new Error('Incomplete source observation window');
}
