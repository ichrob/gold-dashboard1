const zurichDate = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Europe/Zurich', year: 'numeric', month: '2-digit', day: '2-digit'
});

// A control is dated evidence about the account. It cannot prove a simulation cycle.
export function summarizeClassicControls(entries, asOf) {
  const sourceTimes = entries.filter(entry => entry.key.startsWith('classic-control/'))
    .map(entry => entry.at).sort();
  const day = zurichDate.format(asOf);
  let sameZurichDay = 0;
  let futureDated = 0;
  for (const timestamp of sourceTimes) {
    const source = new Date(timestamp);
    if (source > asOf) futureDated++;
    else if (zurichDate.format(source) === day) sameZurichDay++;
  }
  return {
    observed: sourceTimes.length, expected: 8, asOf: asOf.toISOString(),
    sameZurichDay, older: sourceTimes.length - sameZurichDay - futureDated,
    missing: 8 - sourceTimes.length, futureDated,
    oldestSourceAt: sourceTimes[0] ?? null, latestSourceAt: sourceTimes.at(-1) ?? null
  };
}
