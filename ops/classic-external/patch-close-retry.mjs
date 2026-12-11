// Apply only to the matching deployed ledger. Do not replace the complete
// Worker, change any binding, reschedule the minute or add a third attempt.
export function patchCloseRetry(source) {
  function once(before, after) {
    if (source.split(before).length !== 2) throw Error('unexpected retry source');
    source = source.replace(before, () => after);
  }
  once('export function retryDelay(minute, now) {\n  const target=Math.max(now+6000,minute+36000);',
       'export function retryDelay(minute, now, staleClose=false) {\n' +
       '  const offset=staleClose && minute%1800000===0 ? 42000 : 36000;\n' +
       '  const target=Math.max(now+6000,minute+offset);');
  once('let aligned=false,parallelRetry=false;', 'let aligned=false,parallelRetry=false,staleClose=false;');
  once('const delay=retryDelay(scheduledTime,clock());', 'const delay=retryDelay(scheduledTime,clock(),staleClose);');
  once("parallelRetry=['market-code-spot-timeout'", "staleClose=e?.message==='market-code-classic-history-stale';\n        parallelRetry=['market-code-spot-timeout'");
  return source;
}
