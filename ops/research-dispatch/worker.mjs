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

// Read-only native research view; no lease, order, provider or Render calls.
async function backwardAnalystView(env, now) {
  const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'};
  const fail=(status)=>Response.json({status},{status:503,headers});
  try {
    const row=await env.DB.prepare("SELECT at,payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key='latest'").first();
    if(!row||typeof row.payload!=='string'||row.payload.length>100000)return fail('report-unavailable');
    const r=JSON.parse(row.payload), at=Date.parse(r.observedAt), end=Date.parse(r.end);
    if(r.version!=='backward-analyst-v1.0.0'||r.realOrders!==false||r.booking!==false||r.renderCalls!==0||
       !Number.isFinite(at)||at>now||Math.abs(row.at*1000-at)>1||
       !Number.isFinite(end)||end>at||!r.summary||!['evaluated','source-gap','candle-gap','product-gap','before-session'].includes(r.status))
       return fail('report-invalid');
    const int=(n,max)=>Number.isSafeInteger(n)&&n>=0&&n<=max?n:null;
    const num=n=>typeof n==='number'&&Number.isFinite(n)?n:null;
    const codes=['evaluated','candle-gap','product-gap','before-session','source-gap'];
    const items=r.windows?.find(w=>w.label==='60m')?.items;
    const windows=Array.isArray(r.windows)?r.windows.slice(0,6).filter(w=>['15m','30m','60m','120m','300m','session'].includes(w.label)&&codes.includes(w.status)).map(w=>({label:w.label,status:w.status,expected:int(w.expected,1000),available:int(w.available,1000),underlyingMovePct:num(w.underlyingMovePct)})):[];
    const products=Array.isArray(items)?items.slice(0,12).filter(i=>/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(i.isin)&&['LONG','SHORT'].includes(i.direction)).map(i=>({isin:i.isin,direction:i.direction,bestScenarioNetEur:num(i.hindsight?.best?.net),worstScenarioNetEur:num(i.hindsight?.worst?.net),causalCount:int(i.causal?.count,1000),causalLosses:int(i.causal?.losses,1000),koDuringWindow:i.hindsight?.koDuringWindow===true})): [];
    return Response.json({schema:'backward-analyst-handset-v1',status:r.status,observedAt:r.observedAt,end:r.end,stale:now-at>2*3600000,
      modelOnly:true,realOrders:false,booking:false,listed:int(r.productEvidence?.listed,12),eligible:int(r.summary.eligibleProducts,12),
      causalCount:int(r.summary.causalObservations,12000),windows,products},{headers});
  }catch{return fail('report-unavailable')}
}

const pilotHash = /^[0-9a-f]{64}$/;
const reportLimit = 65536;
let cachedSeed;

async function readPilotSeed(env, prefix) {
  if (cachedSeed?.digest === env.PILOT_REFERENCE_SHA) return cachedSeed.value;
  const ref = await env.PILOT_REPORTS.get(prefix + 'reference.json');
  if (!ref || ref.size > reportLimit) return null;
  const bytes = await ref.arrayBuffer();
  if (await sha256(bytes) !== env.PILOT_REFERENCE_SHA) return null;
  const value = JSON.parse(new TextDecoder().decode(bytes));
  cachedSeed = {digest:env.PILOT_REFERENCE_SHA, value};
  return value;
}

async function sha256(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(digest, value => value.toString(16).padStart(2, '0')).join('');
}

async function pilotRequest(request, env, path, now) {
  const day = dueDay(now);
  const available = day && env.RESEARCH_PAUSED === '1' &&
    env.SAMSUNG_PILOT_DAY === day && env.PILOT_REPORTS &&
    pilotHash.test(env.PILOT_REFERENCE_SHA || '') &&
    pilotHash.test(env.NATIVE_ARCHIVE_MANIFEST || '') && env.ARCHIVE_READ_TOKEN;
  if (path === '/mode') {
    return Response.json({mode:available ? 'pilot' : env.RESEARCH_PAUSED === '0' ? 'normal' : 'paused'});
  }
  if (!available) return new Response(null, {status:409});
  const prefix = 'research/samsung-pilot/' + day + '/';
  const seed = await readPilotSeed(env, prefix);
  if (!seed) return new Response(null, {status:409});
  const manifest = env.NATIVE_ARCHIVE_MANIFEST;
  if (seed.day !== day || seed.manifest !== manifest || !Number.isSafeInteger(seed.cutoff) ||
      seed.cutoff <= 0 || seed.cutoff > now / 1000 || !Object.hasOwn(seed, 'previous') ||
      (seed.previous !== null && (typeof seed.previous !== 'object' || Array.isArray(seed.previous) ||
       !seed.previous.forwardReview || typeof seed.previous.forwardReview !== 'object')) ||
      !pilotHash.test(seed.referenceReportSha || ''))
    return new Response(null, {status:409});

  if (path === '/pilot/claim') {
    if (dueDay(now + 600000) !== day) return new Response(null, {status:204});
    const lease = crypto.randomUUID();
    // Even an interrupted or expired pilot must never start a second calculation.
    const row = await env.DB.prepare('UPDATE bob_intraday_dispatch_v1 SET lease=?, lease_until=? WHERE report_day=? AND completed=0 AND lease_until=0 RETURNING report_day')
      .bind(lease, now + 600000, day).first();
    return row ? Response.json({day, lease, cutoff:seed.cutoff, manifest, previous:seed.previous}) :
      new Response(null, {status:204});
  }
  const lease = request.headers.get('X-Report-Lease');
  if (!lease || request.headers.get('X-Report-Day') !== day) return new Response(null, {status:409});
  const row = await env.DB.prepare('SELECT lease_until FROM bob_intraday_dispatch_v1 WHERE report_day=? AND lease=? AND completed=0 AND lease_until>?')
    .bind(day, lease, now).first();
  if (!row) return new Response(null, {status:409});
  const url = new URL(request.url);
  if (path === '/pilot/page') return archivePage(env, Number(url.searchParams.get('before')), seed.cutoff * 1000);
  if (path !== '/pilot/report') return new Response(null, {status:404});
  const length = Number(request.headers.get('Content-Length'));
  const digest = url.searchParams.get('sha');
  if (!Number.isSafeInteger(length) || length <= 0 || length > reportLimit || !pilotHash.test(digest || ''))
    return new Response(null, {status:400});
  const reportBytes = await request.arrayBuffer();
  if (reportBytes.byteLength !== length || await sha256(reportBytes) !== digest)
    return new Response(null, {status:400});
  const report = JSON.parse(new TextDecoder().decode(reportBytes));
  if (report.operatingSample?.executor !== 'samsung' || report.operatingSample?.runtime !== 'bob-handy' ||
      Date.parse(report.archiveEvidence?.archiveAsOf) !== seed.cutoff * 1000 || report.automaticOrder !== false ||
      !pilotHash.test(report.evidence?.sha256 || '') || typeof report.version !== 'string' ||
      !['descriptive_only','insufficient_data'].includes(report.status))
    return new Response(null, {status:400});
  const key = prefix + 'report.json.gz';
  const compressed = new Blob([reportBytes]).stream().pipeThrough(new CompressionStream('gzip'));
  const metadata = {sha256:digest, reference:env.PILOT_REFERENCE_SHA, manifest, cutoff:String(seed.cutoff),
    day, lease, stamp:request.headers.get('X-Device-Time'), signature:request.headers.get('X-Device-Signature')};
  // Immutable result. Recover an interrupted D1 acknowledgement only for the same signed bytes.
  const zipped = await new Response(compressed).arrayBuffer();
  const stored = await env.PILOT_REPORTS.put(key, zipped, {onlyIf:{etagDoesNotMatch:'*'},customMetadata:metadata});
  if (!stored && (await env.PILOT_REPORTS.head(key))?.customMetadata?.sha256 !== digest)
    return new Response(null, {status:409});
  const done = await env.DB.prepare('UPDATE bob_intraday_dispatch_v1 SET completed=1, lease=NULL WHERE report_day=? AND lease=? AND completed=0 RETURNING report_day')
    .bind(day, lease).first();
  return new Response(null, {status:done ? 204 : 409});
}

function archivePage(env, before, cutoff) {
  if (!Number.isSafeInteger(before) || before % 60000 || before > cutoff || cutoff - before > 21*86400000)
    return new Response(null, {status:400});
  const query = new URLSearchParams({manifest:env.NATIVE_ARCHIVE_MANIFEST,
    asOf:new Date(cutoff).toISOString().replace('Z','000Z'),beforeOpenTime:String(before)});
  return fetch('https://bob-source-state.robsimon.workers.dev/v1/candle-history/biquote/1m/page?'+query,
    {redirect:'error',headers:{Authorization:'Bearer '+env.ARCHIVE_READ_TOKEN}});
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
    if (native && path === '/backward-analyst') {
      if(url.search||request.headers.get('X-Report-Day')||request.headers.get('X-Report-Lease'))return new Response(null,{status:400});
      return backwardAnalystView(env,now);
    }
    if (native && (path === '/mode' || path.startsWith('/pilot/')))
      return pilotRequest(request, env, path, now);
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
      return archivePage(env, before, cutoff);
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
