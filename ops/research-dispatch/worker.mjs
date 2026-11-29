// Private scheduling metadata only. Original candles and reports stay off Workers.
const zoneClock = new Intl.DateTimeFormat('en-CA', {timeZone:'Europe/Zurich',
  year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', hourCycle:'h23', weekday:'short'});

export function dueDay(now) {
  const p = Object.fromEntries(zoneClock.formatToParts(now).map(part => [part.type, part.value]));
  return p.hour === '20' && !['Sat','Sun'].includes(p.weekday) ? [p.year,p.month,p.day].join('-') : null;
}

async function deviceAuthorized(request, env) {
  if (env.DEVICE_TOKEN && request.headers.get('Authorization') === 'Bearer ' + env.DEVICE_TOKEN) return true;
  const stamp = request.headers.get('X-Device-Time');
  const sig = request.headers.get('X-Device-Signature');
  if (!env.DEVICE_PUBLIC_KEY || !/^\d{10}$/.test(stamp || '') || !sig || sig.length > 512 ||
      Math.abs(Date.now()/1000 - Number(stamp)) > 60) return false;
  const payload = [stamp, request.method, new URL(request.url).pathname,
    request.headers.get('X-Report-Day') || '', request.headers.get('X-Report-Lease') || ''].join('\n');
  const bytes = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  try {
    const key = await crypto.subtle.importKey('spki', bytes(env.DEVICE_PUBLIC_KEY),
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
    if (!await deviceAuthorized(request, env))
      return new Response(null, {status:403});
    if (request.method !== 'POST') return new Response(null, {status:405});
    const path = new URL(request.url).pathname;
    const now = Date.now();
    if (path === '/claim') {
      const day = dueDay(now);
      if (!day) return new Response(null, {status:204});
      const lease = crypto.randomUUID();
      const row = await env.DB.prepare('UPDATE bob_intraday_dispatch_v1 SET lease=?, lease_until=? WHERE report_day=? AND completed=0 AND lease_until<=? RETURNING report_day')
        .bind(lease, now+600000, day, now).first();
      return row ? Response.json({day,lease}) : new Response(null, {status:204});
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
