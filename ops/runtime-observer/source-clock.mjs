// One five-minute provider invocation owns ten non-overlapping source slots.
export async function sourceWindow(start, token, get = fetch, now = Date.now,
    sleep = ms => new Promise(resolve => setTimeout(resolve, ms))) {
  if (!token) throw new Error('Source clock credential missing');
  const first = Math.floor(start / 30000) * 30000;
  let missed = 0;
  for (let i = 0; i < 10; i++) {
    const slot = first + i * 30000;
    // Use the phase of the provider clock, leaving room for network jitter.
    const due = slot + 2000;
    if (now() < due) await sleep(due - now());
    if (now() - slot >= 28000) { missed++; continue; }
    try {
      const res = await get('https://bob-private-scanner.onrender.com/internal/source-cycle', {
        method:'POST', redirect:'error', signal:AbortSignal.timeout(8000),
        headers:{Authorization:'Bearer ' + token, 'X-Bob-Source-Slot':String(slot / 1000)}
      });
      if (res.status !== 204) missed++;
    } catch { missed++; }
  }
  if (missed) throw new Error('Incomplete source observation window');
}
