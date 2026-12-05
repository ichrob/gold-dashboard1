// Private scheduling metadata only. Original candles and reports stay off Workers.
const zoneClock = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Zurich',
  year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', hourCycle:'h23', weekday:'short'});

export function dueDay(now) {
  const p = Object.fromEntries(zoneClock.formatToParts(now).map(part => [part.type, part.value]));
  return p.hour === '20' && !['Sat','Sun'].includes(p.weekday) ? [p.year,p.month,p.day].join('-') : null;
}

export function researchAdmissionEnabled(env) {
  return env.RESEARCH_PAUSED === '0';
}

async function deviceAuthorized(request, env, native) {
  if (!native && env.DEVICE_TOKEN && request.headers.get('Authorization') === 'Bearer ' + env.DEVICE_TOKEN) return true;
  const stamp = request.headers.get('X-Device-Time');
  const sig = request.headers.get('X-Device-Signature');
  const publicKey = native ? env.NATIVE_PUBLIC_KEY : env.DEVICE_PUBLIC_KEY;
  if (!publicKey || !/^\d{10}$/.test(stamp || '') || !sig || sig.length > 512 ||
      Math.abs(Date.now()/1000 - Number(stamp)) > 60) return false;
  const payload = [stamp, request.method, new URL(request.url).pathname + new URL(request.url).search,
    request.headers.get('X-Report-Day') || '', request.headers.get('X-Report-Lease') || ''].join('\n');
  const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  try {
    const key = await crypto.subtle.importKey('spki', bytes(publicKey),
      {name:'RSASSA-PKCS1-v1_5', hash:'SHA-256'}, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', key, bytes(sig), new TextEncoder().encode(payload));
  } catch { return false; }
}

export default {
  async scheduled(event, env) {
    const day = dueDay(event.scheduledTime);
    if (day) await env.DB.prepare('INSERT OR IGNORE INTO bob_intraday_dispatch_v1(report_day) VALUES (?)').bind(day).run();
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    const native = url.pathname.startsWith('/native/');
    if (native !== (env.RESEARCH_EXECUTOR === 'bob-handy')) return new Response(null,{status:403});
    if (!await deviceAuthorized(request, env, native))
      return new Response(null, {status:403});
    if (request.method !== 'POST') return new Response(null, {status:405});
    const path = native ? url.pathname.slice(7) : url.pathname;
    const now = Date.now();
    // Require explicit owner enablement for all new research assignments.
    if (path === '/claim' && !researchAdmissionEnabled(env))
      return new Response(null, {status:204});
    if (native && (!env.NATIVE_PUBLIC_KEY || env.RESEARCH_PAUSED !== '0' ||
        !/^[a-f0-9]{64}$/.test(env.NATIVE_ARCHIVE_MANIFEST || '') || !env.ARCHIVE_READ_TOKEN))
      return new Response(null,{status:path === '/claim' ? 204 : 409});
    if (path === '/page' && native) {
      const before = Number(url.searchParams.get('before'));
      const lease = request.headers.get('X-Report-Lease'), day = dueDay(now);
      if (!day || request.headers.get('X-Report-Day') !== day || !lease)
        return new Response(null,{status:409});
      const row = await env.DB.prepare('SELECT lease_until FROM bob_intraday_dispatch_v1 WHERE report_day=? AND lease=? AND completed=0 AND lease_until>?').bind(day,lease,now).first();
      if (!row) return new Response(null,{status:409});
      const cutoff = Math.floor((row.lease_until-600000)/1000)*1000;
      if (!Number.isSafeInteger(before) || before%60000 || before>cutoff || cutoff-before>21*86400000)
        return new Response(null,{status:400});
      const query = new URLSearchParams({manifest:env.NATIVE_ARCHIVE_MANIFEST,
        asOf:new Date(cutoff).toISOString().replace('Z','000Z'),beforeOpenTime:String(before)});
      return fetch('https://bob-source-state.robsimon.workers.dev/v1/candle-history/biquote/1m/page?'+query,
        {redirect:'error',headers:{Authorization:'Bearer '+env.ARCHIVE_READ_TOKEN}});
    }
    if (path === '/claim') {
      const day = dueDay(now);
      if (!day) return new Response(null, {status:204});
      const lease = crypto.randomUUID();
      const row = await env.DB.prepare('UPDATE bob_intraday_dispatch_v1 SET lease=?, lease_until=? WHERE report_day=? AND completed=0 AND lease_until<=? RETURNING report_day')
        .bind(lease, now+600000, day, now).first();
      return row ? Response.json(native ? {day,lease,cutoff:Math.floor(now/1000),manifest:env.NATIVE_ARCHIVE_MANIFEST} : {day,lease}) : new Response(null, {status:204});
    }
    if (path === '/complete') {
      const day = request.headers.get('X-Report-Day');
      const lease = request.headers.get('X-Report-Lease');
      if (!day || !lease) return new Response(null, {status:400});
      const row = await env.DB.prepare('UPDATE bob_intraday_dispatch_v1 SET completed=1, lease=NULL WHERE report_day=? AND lease=? AND lease_until>? AND completed=0 RETURNING report_day')
        .bind(day,lease,now).first();
      return new Response(null, {status:row ? 204 : 409});
    }
    return new Response(null, {status:404});
  }
};
