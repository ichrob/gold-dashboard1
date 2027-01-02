import {researchInput,liveResearchMarket,observeMembers,morningValuation} from '../classic-external/research-input.mjs';
import {dispatchClassicTick,classicCronMinute,classicTradingMinute} from './classic-dispatch.mjs';

async function tursoQuery(env,sql,args=[]){
 const host='bob-operations-staging-ichrob.aws-eu-central-1.turso.io';
 if(env.TURSO_DATABASE_URL!=='libsql://'+host)throw Error('unexpected database URL');
 const encoded=args.map(v=>typeof v==='number'?{type:'float',value:v}:{type:'text',value:v});
 const r=await fetch('https://'+host+'/v2/pipeline',{method:'POST',redirect:'manual',headers:{'Content-Type':'application/json',Authorization:'Bearer '+env.TURSO_AUTH_TOKEN},body:JSON.stringify({requests:[{type:'execute',stmt:{sql,args:encoded}},{type:'close'}]})});
 if(!r.ok)throw Error('Turso HTTP '+r.status);
 const item=(await r.json()).results[0];if(item.type!=='ok')throw Error('Turso SQL '+item.error.code);
 const {cols,rows}=item.response.result;return rows.map(row=>Object.fromEntries(cols.map((col,i)=>[col.name,row[i].type==='integer'?Number(row[i].value):row[i].value])));
}
function statusOrder(at){
 const buf=new ArrayBuffer(8);new DataView(buf).setFloat64(0,at,false);
 return Array.from(new Uint8Array(buf),n=>n.toString(16).padStart(2,'0')).join('');
}
async function writeExternalStatus(env,name,key,at,payload){
 await tursoQuery(env,'INSERT INTO bob_current_status_v2(name,key,ord,stamp,payload) VALUES(?,?,?,?,?) ON CONFLICT(name,key) DO UPDATE SET ord=excluded.ord,stamp=excluded.stamp,payload=excluded.payload WHERE excluded.ord>bob_current_status_v2.ord',[name,key,statusOrder(at),String(at),payload]);
}
async function readExternalStatus(env,name,key,since){
 const [row]=await tursoQuery(env,'SELECT stamp,payload FROM bob_current_status_v2 WHERE name=? AND key=? AND ord>=?',[name,key,statusOrder(Math.max(0,since))]);return row?{at:Number(row.stamp),payload:row.payload}:null;
}

const headers = {'Cache-Control': 'no-store'};

// The CPU benchmark uses authenticated synthetic fixtures in a separate prefix.
async function measurePaperCpu(env, day, family) {
  const ref = JSON.parse(env.PAPER_CPU_FIXTURES || '{}')[family];
  if (!/^[a-f0-9]{64}$/.test(ref?.fixture || '') || !/^[a-f0-9]{64}$/.test(ref.expected) ||
      !env.PAPER_CPU_MODEL) throw Error('CPU fixture not configured');
  const prefix = 'simulation-shadow/cpu-pilot/'+day+'/';
  const object = await env.CANDLE_ARCHIVE.get(prefix+ref.fixture+'.json.gz');
  if (!object || object.size > 65536) throw Error('CPU fixture missing');
  const compressed = await object.arrayBuffer();
  if (await candleHash(compressed) !== ref.fixture) throw Error('CPU fixture digest');
  const body = await new Response(new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  if (body.length > 524288) throw Error('CPU fixture size');
  const onlyIf = new Headers({'If-None-Match':'*'});
  // A lost reply cannot cause a second model invocation.
  if (!await env.CANDLE_ARCHIVE.put(prefix+family+'.claim',ref.fixture,{onlyIf})) return;
  let status = 'model-unavailable';
  try {
    const res = await env.PAPER_CPU_MODEL.fetch('https://model.internal/transition',
      {method:'POST',body,headers:{'Content-Type':'application/json'}});
    if (res.ok) {
      const result = await res.json();
      status = result.realOrders === false && result.nextStateDigest === ref.expected &&
        typeof result.stateJson === 'string' && await candleHash(result.stateJson) === ref.expected
        ? 'matched' : 'different';
    }
  } finally {
    await env.CANDLE_ARCHIVE.put(prefix+family+'.result.json',
      JSON.stringify({synthetic:true,family,status,expected:ref.expected,at:Date.now()}),{onlyIf});
  }
}

// Two original input samples and one separate fixed-fixture CPU call per model.
export async function capturePaperInput(env, scheduledTime) {
  // The morning Zurich window always falls on the same UTC calendar date.
  const utc = new Date(scheduledTime);
  if (utc.toISOString().slice(0,10) !== env.PAPER_INPUT_PILOT_DAY ||
      ![20,21,22,23].includes(utc.getUTCMinutes())) return;
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit',
    weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'
  }).formatToParts(scheduledTime).map(p=>[p.type,p.value]));
  const day = [parts.year,parts.month,parts.day].join('-');
  if (day !== env.PAPER_INPUT_PILOT_DAY || ['Sat','Sun'].includes(parts.weekday) ||
      parts.hour !== '08' ||
      Math.abs(Date.now()-scheduledTime) >= 60000) return;
  if (parts.minute === '22' || parts.minute === '23') {
    const family = parts.minute === '22' ? 'independent-intraday' : 'confirmed-scenario';
    return measurePaperCpu(env, day, family);
  }
  const key = 'simulation-shadow/input-pilot/'+day+'/08'+parts.minute+'.json.gz';
  if (await env.CANDLE_ARCHIVE.head(key)) return;
  const response = await env.CANDLE_ANALYSIS.fetch('https://analysis.internal/paper-input');
  if (!response.ok) throw Error('External paper input unavailable');
  const raw = await response.arrayBuffer();
  if (raw.byteLength > 1024*1024) throw Error('Oversized paper input');
  const sample = JSON.parse(new TextDecoder().decode(raw));
  if (sample.scope !== 'external-paper-comparison-v1' || !Number.isSafeInteger(sample.now) ||
      sample.now < scheduledTime || sample.now >= scheduledTime+60000)
    throw Error('Paper input outside scheduled minute');
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),
    b=>b.toString(16).padStart(2,'0')).join('');
  const stream = new Blob([raw]).stream().pipeThrough(new CompressionStream('gzip'));
  await env.CANDLE_ARCHIVE.put(key,await new Response(stream).arrayBuffer(),{
    onlyIf:new Headers({'If-None-Match':'*'}),customMetadata:{sha256:digest}
  });
}

export default {
  async scheduled(event, env, ctx) {
    const scheduledTime = event.scheduledTime;
    const sharedTick = event.cron === '* * * * *';
    if (sharedTick && env.PAPER_INPUT_PILOT_DAY)
      ctx.waitUntil(capturePaperInput(env,scheduledTime));
    const marketTick = event.cron === '* * * * 1-5' ||
      (sharedTick && [1,2,3,4,5].includes(new Date(scheduledTime).getUTCDay()));
    if (sharedTick && env.CLASSIC_MORNING_RESEARCH==='1')
      ctx.waitUntil(morningValuation(env,classicCronMinute(scheduledTime),(name,key)=>readExternalStatus(env,name,key,0)));
    if (sharedTick && marketTick && env.CLASSIC_CAMPAIGN_ENABLED==='1') {
      ctx.waitUntil(dispatchClassicTick(env,classicCronMinute(scheduledTime)).then(result=>{
        console.log('BOB_CLASSIC_TICK',{scheduledTime,status:result.status,slot:result.slot});
      },error=>{
        console.error('BOB_CLASSIC_TICK',{scheduledTime,status:'blocked',error:error.name});
        throw error;
      }));
    }
    if ((sharedTick || event.cron === '* * * * 1-5') && env.CANDLE_D1_R2_TAIL === '1' &&
        Math.floor(scheduledTime / 60000) % 10 === 0) {
      ctx.waitUntil(archiveD1ObservationPage(env, scheduledTime).then(result => {
        console.log('BOB_D1_R2_ARCHIVE', {scheduledTime,...result});
      }, error => {
        console.error('BOB_D1_R2_ARCHIVE', {scheduledTime,status:'error'});
        throw error;
      }));
    }
    if (marketTick && env.CANDLE_EXTERNAL_FRAMES === '1') {
      ctx.waitUntil(collectCandleSources(env, scheduledTime));
    } else if (env.CANDLE_EXTERNAL_FRAMES !== '1' && event.cron === '33 * * * 1-5' && env.CANDLE_EXTERNAL_H1 === '1') {
      ctx.waitUntil(collectBiQuoteHour(env, event.scheduledTime));
    }
  },
  async fetch(request, env, ctx) {
    const path = new URL(request.url).pathname;
    if (path === '/v1/classic-research-list') {
      if (new URL(request.url).origin!=='https://research.internal'||request.method!=='GET'||
          typeof env.CLASSIC_RESEARCH_TOKEN!=='string'||env.CLASSIC_RESEARCH_TOKEN.length<32||
          request.headers.get('Authorization')!=='Bearer '+env.CLASSIC_RESEARCH_TOKEN) return new Response(null,{status:404});
      try{
        let result=await researchInput((name,key)=>readExternalStatus(env,name,key,0),liveResearchMarket);
        if(result.state==='missing-committed-list'){
          const row=await env.DB.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
          result=await observeMembers(row,liveResearchMarket,undefined,Date.now(),Date.now,(name,key)=>readExternalStatus(env,name,key,0));
        }
        return Response.json(result,{headers});
      }
      catch{return Response.json({state:'research-source-unavailable',realOrders:false},{status:503,headers});}
    }
    if (path === '/v1/candle-results/fibonacci' && request.method === 'POST' && env.CANDLE_FIB_RESULT_TOKEN &&
        request.headers.get('Authorization') === 'Bearer '+env.CANDLE_FIB_RESULT_TOKEN)
      return fibonacciResults(request,env.DB.withSession('first-primary'));
    if (path === '/v1/candles/biquote/1m' && request.method === 'GET' && env.CANDLE_REPLAY_READ_TOKEN &&
        request.headers.get('Authorization') === 'Bearer '+env.CANDLE_REPLAY_READ_TOKEN)
      return candleCheckpoint('biquote/1m',request,env.DB.withSession('first-primary'),env);
    if (/^\/v1\/candles\/(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/.test(path) &&
        request.method === 'GET' && env.CANDLE_OBSERVATION_TOKEN &&
        request.headers.get('Authorization') === 'Bearer '+env.CANDLE_OBSERVATION_TOKEN)
      return candleCheckpoint(path.slice('/v1/candles/'.length),request,env.DB.withSession('first-primary'),env);
    const proof = /^\/v1\/candle-proof\/(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/.exec(path);
    if (proof) {
      if (!env.CANDLE_OBSERVATION_TOKEN || request.headers.get('Authorization') !== 'Bearer '+env.CANDLE_OBSERVATION_TOKEN) return reply(403);
      if (request.method !== 'POST') return reply(405);
      const size = Number(request.headers.get('Content-Length'));
      if (!Number.isSafeInteger(size) || size < 2 || size > 65536) return reply(413);
      const body = await request.text();
      let rows;
      try {
        rows = JSON.parse(body);
        if (!Array.isArray(rows) || !rows.length || rows.length > 128) return reply(400);
        candleWindow(rows.map(row=>JSON.stringify(row)),proof[1],proof[2]);
      } catch { return reply(400); }
      const key = proof[1]+'/'+proof[2];
      const db = env.DB.withSession('first-primary');
      const result = await db.prepare(`SELECT count(*) AS matched FROM json_each(?) AS input
        WHERE EXISTS (SELECT 1 FROM bob_candle_d1_revision_v1 AS r
          WHERE r.source_key=? AND r.open_time=json_extract(input.value,'$.openTime')
          AND NOT EXISTS (SELECT key,value FROM json_each(input.value)
                          EXCEPT SELECT key,value FROM json_each(r.payload)))`).bind(body,key).first();
      if (result.matched !== rows.length) return reply(409);
      return Response.json({key,matched:result.matched,digest:await candleHash(body)},{headers});
    }
    const shared = /^\/v1\/xaus-observation\/(5m|15m|30m)$/.exec(path);
    const provider = /^\/v1\/provider-observation\/(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/.exec(path);
    if (shared || provider) {
      const token = shared ? env.XAUS_OBSERVATION_TOKEN : env.CANDLE_OBSERVATION_TOKEN;
      if (!token || request.headers.get('Authorization') !== 'Bearer '+token) return reply(403);
      if (request.method !== 'GET') return reply(405);
      const source = shared ? 'xaus' : provider[1], frame = shared ? shared[1] : provider[2];
      const range = new URL(request.url).searchParams.get('range');
      const ranges = {'1m':['5d'], '5m':['5d','1mo'], '15m':['5d','1mo'], '30m':['1mo'], '1h':['3mo'], '4h':['3mo']};
      if (source === 'biquote' ? range !== null : !(shared ? ['5d','1mo'] : ranges[frame]).includes(range)) return reply(400);
      try {
        const packet = source === 'xaus' ? await xausPacket(frame, range) :
          await biquoteJson('/ohlc?interval='+frame+'&limit=1000');
        const observed = Date.now();
        const verifyOnly = env.CANDLE_SINGLE_WRITER === '1';
        const receipt = await collectFrame(env,frame,true,source,packet,observed,null,verifyOnly);
        return Response.json({packet,observed,receipt},{headers:{...headers,'Cache-Control':'no-store'}});
      } catch {
        return reply(503);
      }
    }
    const reconcile=path.match(/^\/v1\/candle-reconcile\/biquote\/(1m|5m|15m|30m|1h|4h)$/);
    if (reconcile && request.method==='POST' && env.CANDLE_EXTERNAL_FRAMES==='1' && env.CANDLE_RECONCILE_TOKEN &&
        request.headers.get('Authorization')==='Bearer '+env.CANDLE_RECONCILE_TOKEN) {
      try {
        if (!await freshBiQuote(Date.now())) return Response.json({status:'market-quote-unavailable'},{status:503,headers});
        const receipt=await collectFrame(env,reconcile[1],true);
        return Response.json(receipt,{headers});
      } catch(error) {
        console.error('BOB_CANDLE_RECONCILE_FAILED',reconcile[1],error.name,error.message);
        const reason=String(error.message).match(/^(?:BiQuote HTTP \d{3}|Unexpected BiQuote series|Invalid provider timestamp|Invalid provider candle|Missing or regressing closed series|D1 rejected biquote\/[a-z0-9]+ delta: \d+|Missing verified D1 baseline|D1 delta readback unavailable: \d+|D1 provider readback mismatch|Window memo checksum mismatch|Response is not JSON|AbortSignal.timeout is not a function|Network connection lost\\.|The operation was aborted\\.)$/)?.[0] || 'storage-or-upstream-error';
        return Response.json({status:'failed',frame:reconcile[1],reason},{status:503,headers});
      }
    }
    if (path === '/v1/candle-results/mtf' && request.method === 'GET' && env.CANDLE_RESULTS_READ_TOKEN &&
        request.headers.get('Authorization') === 'Bearer ' + env.CANDLE_RESULTS_READ_TOKEN)
      return candleResults(env.DB.withSession('first-primary'), Date.now());
    if (path === '/v1/paper-shadow/compare' && request.method === 'POST') {
      if (!env.PAPER_COMPARE_TOKEN || request.headers.get('Authorization') !== 'Bearer ' + env.PAPER_COMPARE_TOKEN)
        return new Response('paper-auth', {status:403, headers});
      if (!env.PAPER_SHADOW) return new Response(null, {status:503, headers});
      const size = Number(request.headers.get('Content-Length'));
      if (!Number.isSafeInteger(size) || size < 1 || size > 524288)
        return new Response(null, {status:413, headers});
      const family = request.headers.get('X-Bob-Paper-Family');
      const expected = request.headers.get('X-Bob-Next-Digest');
      if (!['confirmed-scenario','independent-intraday'].includes(family) || !/^[a-f0-9]{64}$/.test(expected || ''))
        return new Response(null, {status:400, headers});
      const snapshot = await request.text();
      try {
        return Response.json(await env.PAPER_SHADOW.compare(family, snapshot, expected), {headers});
      } catch {
        return new Response(null, {status:409, headers});
      }
    }
    if (path === '/v1/candle-history/biquote/1m/page' && request.method === 'GET' &&
        env.NATIVE_HISTORY_READ_TOKEN && request.headers.get('Authorization') === 'Bearer '+env.NATIVE_HISTORY_READ_TOKEN)
      return historicalSeries(request,env,'biquote/1m','1m',true);
    const statisticsAccess = path === '/v1/statistics' && env.SCANNER_STATISTICS_TOKEN &&
      request.headers.get('Authorization') === 'Bearer ' + env.SCANNER_STATISTICS_TOKEN;
    if (!statisticsAccess && (!env.WRITE_TOKEN ||
        request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN))
      return new Response(null, {status: 403, headers});
    const observationArchive = /^\/v1\/candle-archive\/d1-observations\/(head|[a-f0-9]{64})$/.exec(path);
    if (observationArchive) {
      if (request.method !== 'GET') return reply(405);
      if (!env.CANDLE_ARCHIVE) return reply(503);
      const id = observationArchive[1];
      const record = id === 'head' ? (await readObservationHead(env.CANDLE_ARCHIVE))?.data :
        await restoreD1ObservationPage(env.CANDLE_ARCHIVE, id);
      return record ? Response.json(record,{headers}) : reply(404);
    }
    if (path === '/v1/candle-originals/xaus/1h') return receiveXausOriginals(request,env.CANDLE_ARCHIVE);
    const history = /^\/v1\/candle-history\/(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)(\/page)?$/.exec(path);
    if (history)
      return historicalSeries(request, env, history[1]+'/'+history[2], history[2], Boolean(history[3]));
    if (path === '/v1/candle-results/background-probe' && request.method === 'GET' && env.CANDLE_ANALYSIS) {
      const q=new URL(request.url).searchParams;
      return env.CANDLE_ANALYSIS.fetch('https://analysis.internal/probe?frame='+encodeURIComponent(q.get('frame') || '15m'));
    }
    const xaus = /^\/v1\/candle-reconcile\/xaus\/(1m|5m|15m|30m|1h|4h)$/.exec(path);
    if (xaus && request.method==='POST') {
      if (!await freshBiQuote(Date.now())) return Response.json({status:'market-quote-unavailable'},{status:503,headers});
      return Response.json(await collectFrame(env,xaus[1],true,'xaus'),{headers});
    }
    const archive = /^\/v1\/candle-archive\/(pages|snapshots)\/([a-f0-9]{64})$/.exec(path);
    if (archive) return immutableCandleArchive(request, env.CANDLE_ARCHIVE, archive[1], archive[2]);
    const db = env.DB.withSession('first-primary');
    if (path === '/v1/candle-results/mtf' && request.method === 'GET')
      return candleResults(db, Date.now());
    if (path.startsWith('/v1/candles/')) {
      return candleCheckpoint(path.slice('/v1/candles/'.length), request, db, env);
    }
    if (path.startsWith('/v1/window/')) return windowOperation(path.slice(11), request, db);
    if (path === '/v1/capacity') return capacity(request,db,env,ctx);
    if (path === '/v1/ledger') return ledger(request, db);
    if (path === '/v1/operations') return operations(request, db, env, ctx);
    if (path === '/v1/status-views') return statusViews(request, db, env);
    if (path === '/v1/handset') return handset(request, db);
    if (path === '/v1/simulation-status') return simulationReport(request, db);
    if (path !== '/v1/statistics') return new Response(null, {status: 403, headers});
    if (request.method === 'GET') {
      const row = await db.prepare('SELECT revision, owner, payload FROM bob_source_state_v1 WHERE id = 1').first();
      return Response.json(row ? {...row, payload: JSON.parse(row.payload)} : null, {headers});
    }
    if (request.method !== 'PUT') return new Response(null, {status: 405, headers});
    const length = Number(request.headers.get('Content-Length'));
    if (!length || length > 950000) return new Response(null, {status: 413, headers});
    const {revision, owner, payload} = await request.json();
    if (!Number.isSafeInteger(revision) || revision < 0 || !Number.isFinite(owner) ||
        owner < 0 || !payload || typeof payload !== 'object' || Array.isArray(payload))
      return new Response(null, {status: 400, headers});
    const data = JSON.stringify(payload);
    const result = revision === 0
      ? await db.prepare('INSERT INTO bob_source_state_v1(id, revision, owner, payload) VALUES(1, 1, ?, ?) ON CONFLICT(id) DO NOTHING').bind(owner, data).run()
      : await db.prepare('UPDATE bob_source_state_v1 SET revision=revision+1, owner=?, payload=? WHERE id=1 AND revision=? AND owner<=?').bind(owner, data, revision, owner).run();
    return new Response(null, {status: result.meta.changes === 1 ? 204 : 409, headers});
  }
};

async function simulationReport(request, db) {
  if (request.method === 'GET') {
    const row = await db.prepare('SELECT payload FROM bob_simulation_status_v1 WHERE id=1').first();
    return new Response(row?.payload ?? null, {status: row ? 200 : 404,
      headers: {...headers, 'Content-Type':'application/json'}});
  }
  if (request.method !== 'PUT') return new Response(null, {status:405, headers});
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(length) || length <= 0 || length > 950000)
    return new Response(null, {status:413, headers});
  const raw = await request.text();
  let report;
  try { report = JSON.parse(raw); } catch { return new Response(null, {status:400, headers}); }
  const observed = Date.parse(report?.observedAt);
  if (!Number.isSafeInteger(observed) || observed <= 0 || observed > Date.now()+5000 ||
      report?.scope !== 'live-controls-and-current-day-case-sample' || !Array.isArray(report.accounts))
    return new Response(null, {status:400, headers});
  await db.prepare('INSERT INTO bob_simulation_status_v1(id, observed_at_ms, payload) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET observed_at_ms=excluded.observed_at_ms, payload=excluded.payload WHERE excluded.observed_at_ms>bob_simulation_status_v1.observed_at_ms').bind(observed,raw).run();
  return new Response(null,{status:204,headers});
}

const reports = new Set(['product-audit','storage-health','android-diagnostic-status','android-read-status',
  'research-status','push-delivery-history','comparison-status','risk-paper']);
const reply = status => new Response(null,{status,headers});

async function windowOperation(path, request, db) {
  const report = path.startsWith('report/') && reports.has(path.slice(7)) ? path.slice(7) : null;
  if (!report && path !== 'journal') return reply(404);
  if (request.method === 'GET') {
    if (report) {
      const row = await db.prepare('SELECT at,payload FROM bob_window_report WHERE name=?').bind(report).first();
      return row ? Response.json({at:row.at,report:JSON.parse(row.payload)},{headers}) : reply(404);
    }
    const {results} = await db.prepare('SELECT received,payload FROM bob_window_inbox ORDER BY received,id LIMIT 5').all();
    return Response.json(results.map(r=>({received:r.received,event:JSON.parse(r.payload)})),{headers});
  }
  const len = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(len) || len <= 0 || len > (report ? 1951000 : 100000)) return reply(413);
  let value;
  try { value = await request.json(); } catch { return reply(400); }
  const now = Date.now()/1000;
  if (report && request.method === 'PUT') {
    if (!Number.isFinite(value?.at) || value.at > now+5 || value.at < now-600 ||
        !value.report || typeof value.report !== 'object' || Array.isArray(value.report)) return reply(400);
    await db.prepare('INSERT INTO bob_window_report(name,at,payload) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_window_report.at')
      .bind(report,value.at,JSON.stringify(value.report)).run();
    return reply(204);
  }
  if (!report && request.method === 'POST') {
    if (!/^[a-f0-9]{32}$/.test(value?.id) || !Number.isFinite(value.at) || value.at < now-86400 || value.at > now+60) return reply(400);
    await db.prepare('INSERT INTO bob_window_inbox(id,received,payload) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING').bind(value.id,now,JSON.stringify(value)).run();
    return reply(204);
  }
  if (!report && request.method === 'DELETE') {
    value = value?.ids;
    if (!Array.isArray(value) || value.length < 1 || value.length > 5 || value.some(id=>typeof id!=='string' || !/^[a-f0-9]{32}$/.test(id))) return reply(400);
    await db.prepare('DELETE FROM bob_window_inbox WHERE id IN (SELECT value FROM json_each(?))').bind(JSON.stringify(value)).run();
    return reply(204);
  }
  return reply(405);
}

async function handset(request, db) {
  if (request.method !== 'POST') return new Response(null, {status:405, headers});
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(length) || length < 1 || length > 250000)
    return new Response(null, {status:413, headers});
  const {op, scope, digest, keys, payload, observed, reportId} = await request.json();
  const key = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
  const ok = data => Response.json(data, {headers});
  const bad = () => new Response(null, {status:400, headers});
  if (op === 'run-put' && key(digest) && typeof payload === 'string') {
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(payload));
    if (Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2,'0')).join('') !== digest) return bad();
    await db.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?) ON CONFLICT DO NOTHING').bind(digest,payload).run();
    return ok(true);
  }
  if (op === 'run-get' && Array.isArray(keys) && keys.length > 0 && keys.length <= 10 && keys.every(key)) {
    const digests = [...new Set(keys)];
    const lookup = 'SELECT digest,payload FROM bob_handset_runs_v1 WHERE digest=?';
    // D1 limits compound SELECTs to five terms. Keep each lookup indexed and
    // return separate payload rows in a single consistent statement.
    const groups = [digests.slice(0, 5), digests.slice(5)].filter(group => group.length);
    const sql = groups.map(group =>
      'SELECT * FROM (' + group.map(() => lookup).join(' UNION ALL ') + ')'
    ).join(' UNION ALL ');
    const rows = await db.prepare(sql).bind(...digests).all();
    return ok(Object.fromEntries(rows.results.map(r=>[r.digest,r.payload])));
  }
  if (!key(scope)) return bad();
  if (op === 'snapshot' && Number.isSafeInteger(observed) && typeof payload === 'string') {
    const saved = await db.prepare('INSERT INTO bob_handset_snapshot_v1 VALUES(?,?,?,?) ON CONFLICT(scope) DO UPDATE SET observed=excluded.observed,received=excluded.received,payload=excluded.payload WHERE excluded.observed>=bob_handset_snapshot_v1.observed')
      .bind(scope,observed,new Date().toISOString(),payload).run();
    return ok(saved.meta.changes === 1);
  }
  if (op === 'workflow' && typeof reportId === 'string' && /^[a-f0-9]{32}$/.test(reportId) && typeof payload === 'string') {
    const statements = [
      db.prepare('INSERT OR IGNORE INTO bob_handset_workflow_v1 VALUES(?,?,?)').bind(scope,reportId,payload),
      db.prepare('SELECT payload FROM bob_handset_workflow_v1 WHERE scope=? AND report_id=?').bind(scope,reportId),
      db.prepare('DELETE FROM bob_handset_workflow_v1 WHERE scope=? AND rowid NOT IN (SELECT rowid FROM bob_handset_workflow_v1 WHERE scope=? ORDER BY rowid DESC LIMIT 32)').bind(scope,scope)
    ];
    const results = await db.batch(statements);
    return ok(results[1].results[0].payload === payload);
  }
  if (op === 'status') {
    const [snap,flows] = await db.batch([
      db.prepare('SELECT received,payload FROM bob_handset_snapshot_v1 WHERE scope=?').bind(scope),
      db.prepare('SELECT payload FROM bob_handset_workflow_v1 WHERE scope=? ORDER BY rowid').bind(scope)
    ]);
    return ok({snapshot:snap.results[0] ?? null, workflows:flows.results.map(r=>JSON.parse(r.payload))});
  }
  if (op === 'erase') {
    await db.batch([db.prepare('DELETE FROM bob_handset_snapshot_v1 WHERE scope=?').bind(scope),
      db.prepare('DELETE FROM bob_handset_workflow_v1 WHERE scope=?').bind(scope)]);
    return ok(true);
  }
  return bad();
}

async function operations(request, db, env, ctx) {
  if (request.method !== 'POST') return reply(405);
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(length) || length < 1 || length > 32000) return reply(413);
  const body = await request.json();
  const now = Date.now()/1000;
  if (body.op === 'put') {
    const e = body.event;
    if (!['health','transport','push-delivery'].includes(e?.stage) || !/^[a-f0-9]{32}$/.test(e.id) ||
        !/^[a-f0-9]{32}$/.test(e.traceId) || !Number.isFinite(e.at) ||
        e.at < now-86400 || e.at > now+60 || !e.payload) return reply(400);
    const payload = JSON.stringify(e);
    const batch = [db.prepare('INSERT INTO bob_operations_v1(id,stage,observed,received,event) VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING')
      .bind(e.id,e.stage,e.at,now,payload)];
    // Derive repair evidence from the stored original, including on a retry.
    if (e.stage === 'health' && env.HEALTH_CODE_STORAGE !== 'compact') batch.push(db.prepare(`
      WITH original AS (SELECT id,observed,event FROM bob_operations_v1 WHERE id=? AND stage='health' AND NOT EXISTS (SELECT 1 FROM bob_health_samples_v2 WHERE event_id=bob_operations_v1.id)),
      flags AS (
        SELECT j.value AS code, (json_extract(event,'$.payload.evidenceVersion')=2) AS good,0 AS bad FROM original,json_each(event,'$.payload.goodCodes') j WHERE j.type='text'
        UNION ALL SELECT j.value,0,1 FROM original,json_each(event,'$.payload.badCodes') j WHERE j.type='text')
      INSERT OR IGNORE INTO bob_operation_codes_v1(code,observed,event_id,good,bad)
      SELECT code,original.observed,original.id,coalesce(max(good),0),max(bad) FROM flags,original GROUP BY code`).bind(e.id));

    if (e.stage === 'health' && env.HEALTH_CODE_STORAGE === 'compact') {
      // Canonical flags are shared across events. All clocks and IDs remain independent.
      batch.push(db.prepare(`
        WITH original AS (
          SELECT id,observed,event FROM bob_operations_v1 WHERE id=? AND stage='health'
          AND NOT EXISTS (SELECT 1 FROM bob_operation_codes_v1 WHERE event_id=bob_operations_v1.id)
        ), bits AS (
          SELECT j.value code,coalesce(json_extract(event,'$.payload.evidenceVersion')=2,0) good,0 bad
          FROM original,json_each(event,'$.payload.goodCodes') j WHERE j.type='text'
          UNION ALL SELECT j.value,0,1 FROM original,json_each(event,'$.payload.badCodes') j WHERE j.type='text'
        ), grouped AS (SELECT code,max(good) good,max(bad) bad FROM bits GROUP BY code ORDER BY code)
        INSERT OR IGNORE INTO bob_health_samples_v2(flags,observed,event_id)
        SELECT (SELECT json_group_array(json_array(code,good,bad)) FROM grouped),observed,id
        FROM original WHERE EXISTS (SELECT 1 FROM grouped)`).bind(e.id));
      batch.push(db.prepare(`
        INSERT OR IGNORE INTO bob_health_flags_v2(code,flags,good,bad)
        SELECT j.value->>0,s.flags,j.value->>1,j.value->>2
        FROM bob_health_samples_v2 s,json_each(s.flags) j WHERE s.event_id=?`).bind(e.id));
    }
    await db.batch(batch);
    if (env.OPS_ARCHIVE && parseInt(e.id.slice(0,2),16) % 64 === 0)
      ctx.waitUntil(archiveOperations(db,env.OPS_ARCHIVE,now));
    return Response.json(true,{headers});
  }
  if (body.op !== 'report' || !Array.isArray(body.repairs) || body.repairs.length > 20 ||
      body.repairs.some(r=>typeof r.code!=='string' || !Number.isFinite(r.after))) return reply(400);
  const statements = ['health','transport','push-delivery'].map(stage=>db.prepare(
    'SELECT event,received FROM bob_operations_v1 WHERE stage=? AND received>=? ORDER BY received DESC,id DESC LIMIT 20').bind(stage,now-604800));
  for (const r of body.repairs) statements.push(db.prepare(
    `SELECT coalesce(sum(good),0) good,coalesce(sum(bad),0) bad,min(first) first,max(last) last FROM (
        SELECT sum(good) good,sum(bad) bad,min(observed) first,max(observed) last
        FROM bob_operation_codes_v1 WHERE code=? AND observed>?
        UNION ALL
        SELECT sum(f.good) good,sum(f.bad) bad,min(s.observed) first,max(s.observed) last
        FROM bob_health_flags_v2 f CROSS JOIN bob_health_samples_v2 s
        WHERE f.code=? AND s.flags=f.flags AND s.observed>?
    )`).bind(r.code,r.after,r.code,r.after));
  const [health,transport,deliveries,...totals] = await db.batch(statements);
  const events = [...health.results,...transport.results,...deliveries.results].map(row=>{
    const {at,...event}=JSON.parse(row.event);
    return {...event,observedAt:at,_received:row.received};
  });
  return Response.json({events,totals:totals.map(r=>r.results[0])},{headers});
}

// SQLite merges the known stage streams in chronological order. Enumerating
// other stage names uses one index seek per distinct value. At most one page
// per unknown stage enters the merge, including historical names or "".
// The projection, predicates and ordering are constants, never request text.
export function operationChronology(db, archive, args = []) {
  const columns = archive ? ['id','received','event'] : ['id','stage','received'];
  const select = (alias='') => columns.map(c=>alias+c).join(',') +
    (archive ? '' : ",json_extract("+alias+"event,'$.payload.outcome') outcome");
  const filter = archive ? ' AND (received,id)>(?,?) AND received<min(?,unixepoch()-604800)' : '';
  const end = archive ? ' ORDER BY received,id LIMIT 128' : ' ORDER BY received DESC,id DESC LIMIT 64';
  const known = ["'health'","'push-delivery'","'transport'"];
  const nameIndex = 'bob_operations_sample';
  const arms = known.map(s=>'SELECT '+select()+' FROM bob_operations_v1 INDEXED BY '+nameIndex+
    ' WHERE stage='+s+filter);
  const stages = 'WITH RECURSIVE stages(s) AS (SELECT min(stage) FROM bob_operations_v1 INDEXED BY '+nameIndex+
    ' UNION ALL SELECT (SELECT min(stage) FROM bob_operations_v1 INDEXED BY '+nameIndex+
    ' WHERE stage>stages.s) FROM stages WHERE s IS NOT NULL) ';
  arms.push('SELECT '+select('e.')+' FROM stages CROSS JOIN bob_operations_v1 e WHERE stages.s NOT IN ('+
    known.join(',')+') AND e.rowid IN (SELECT rowid FROM bob_operations_v1 INDEXED BY '+nameIndex+
    ' WHERE stage=stages.s'+filter+end+')');
  const stmt = db.prepare(stages+arms.join(' UNION ALL ')+end);
  return archive ? stmt.bind(...arms.flatMap(()=>args)) : stmt;
}

// Pack expired operational events in a separate KV namespace. Retry by content
// hash. The archive projection is not a complete independent restore proof.
async function archiveOperations(db, archive, now) {
  const cursor = await db.prepare(
    'SELECT received,event_id,generation FROM bob_operations_archive_cursor_v1 WHERE singleton=1'
  ).first();
  if (!cursor) throw new Error('Operational archive cursor missing');
  const {results} = await operationChronology(db,true,[cursor.received,cursor.event_id,now-604800]).all();
  if (!results.length) return;
  const data = JSON.stringify(results);
  const digest = await crypto.subtle.digest('SHA-256',new TextEncoder().encode(data));
  const key = 'operations/v1/'+new Date(results[0].received*1000).toISOString().slice(0,10)+'/'+
    Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
  let stream = await archive.get(key,'stream');
  if (!stream) {
    const zipped = await new Response(new Blob([data]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
    await archive.put(key,zipped);
    stream = await archive.get(key,'stream');
  }
  if (!stream || await new Response(stream.pipeThrough(new DecompressionStream('gzip'))).text() !== data)
    throw new Error('Operational archive readback incomplete');
  const last = results.at(-1);
  await db.prepare(
    `UPDATE bob_operations_archive_cursor_v1 SET received=?,event_id=?,generation=generation+1
     WHERE singleton=1 AND generation=?`
  ).bind(last.received,last.id,cursor.generation).run();
  // Fail closed: this projection omits dependent legacy codes and compact
  // health samples. A matching KV readback does not authorize original
  // retirement. Preserve the original and all references until native target
  // parity, independent restore, cutover and conditional retirement gates
  // are implemented and proven. Archive capture and request ACK stay intact.
}

async function ledger(request,db) {
  if (request.method!=='POST') return reply(405);
  const len=Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(len)||len<=0||len>200000) return reply(413);
  const b=await request.json();
  const now=Date.now()/1000;
  const output=data=>Response.json(data,{headers});
  const id=v=>typeof v==='string' && /^[a-f0-9]{32}$/.test(v);
  const repairKinds=['detected','repair-attempt','repair-failed','repair-verified','recovered'];
  if (b.op==='repair-put'||b.op==='seed') {
    if (!Array.isArray(b.rows)||b.rows.length<1||b.rows.length>32) return reply(400);
    const statements=[];
    for (const row of b.rows) {
      if (!id(row.id)||!Number.isFinite(row.at)||!Number.isFinite(row.received)) return reply(400);
      if (row.type==='repair' && repairKinds.includes(row.kind) && /^[a-z0-9-]{1,80}$/.test(row.code)) {
        statements.push(db.prepare('INSERT INTO bob_repairs_v1(id,kind,code,at,received) VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING')
          .bind(row.id,row.kind,row.code,row.at,b.op==='repair-put'?now:row.received));
      } else if (b.op==='seed' && row.type==='delivery' && row.event?.stage==='push-delivery' && row.event.id===row.id) {
        statements.push(db.prepare('INSERT INTO bob_operations_v1(id,stage,observed,received,event) VALUES(?,?,?,?,?) ON CONFLICT(id) DO NOTHING')
          .bind(row.id,'push-delivery',row.at,row.received,JSON.stringify(row.event)));
      } else return reply(400);
    }
    const results=await db.batch(statements);
    return output(results.map(r=>r.meta.changes===1));
  }
  if (b.op==='verify' && Array.isArray(b.ids) && b.ids.length<=32 && b.ids.every(id)) {
    const ids=JSON.stringify(b.ids);
    const [rep,del]=await db.batch([
      db.prepare("SELECT 'repair' type,id,kind,code,at,received FROM bob_repairs_v1 WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id").bind(ids),
      db.prepare("SELECT 'delivery' type,id,observed at,received,event FROM bob_operations_v1 WHERE stage='push-delivery' AND id IN (SELECT value FROM json_each(?)) ORDER BY id").bind(ids)]);
    return output([...rep.results,...del.results.map(r=>({...r,event:JSON.parse(r.event)}))]);
  }
  if (b.op==='diagnosis-sample') {
    const rows=await operationChronology(db,false).all();
    return output(rows.results);
  }
  if (b.op==='repair-summary') {
    const [totals,last]=await db.batch([
      db.prepare('SELECT kind,count(*) n FROM bob_repairs_v1 GROUP BY kind ORDER BY kind'),
      db.prepare('SELECT kind,code,at,received FROM bob_repairs_v1 ORDER BY received DESC,id DESC LIMIT 20')]);
    return output({totals:totals.results,last:last.results});
  }
  if (b.op==='recoveries') {
    const rows=await db.prepare(`SELECT r.id,r.code,r.kind,r.at,(SELECT count(*) FROM bob_repairs_v1 d
      WHERE d.code=r.code AND d.kind='detected' AND d.at>r.at) recurrences FROM bob_repairs_v1 r
      WHERE kind IN ('repair-verified','recovered') AND at>? ORDER BY at DESC,id DESC LIMIT 20`).bind(now-604800).all();
    return output(rows.results);
  }
  if (b.op==='episodes' && Number.isFinite(b.now)) {
    const sql=`WITH recent AS (SELECT at,kind,code,id FROM bob_repairs_v1 WHERE at BETWEEN ? AND ?
      ORDER BY at DESC,id DESC LIMIT 10001) SELECT at,kind,code,id FROM recent ORDER BY at DESC,id DESC`;
    const rows=(await db.prepare(sql).bind(b.now-2592000,b.now).all()).results;
    const truncated=rows.length>10000; rows.length=Math.min(10000,rows.length);
    rows.sort((a,c)=>a.at-c.at||repairKinds.indexOf(a.kind)-repairKinds.indexOf(c.kind)||a.id.localeCompare(c.id));
    const active=new Map(), types=new Set();
    let episodes=0,duplicates=0,verified=0,recovered=0,orphaned=0,seconds=0;
    for(const r of rows) {
      if(r.kind==='detected') {
        if(active.has(r.code)) duplicates++;
        else {active.set(r.code,r.at);types.add(r.code);episodes++;}
      } else if(r.kind==='repair-verified') {
        if(active.has(r.code)){seconds+=r.at-active.get(r.code);active.delete(r.code);verified++;}
        else orphaned++;
      } else if(r.kind==='recovered' && active.delete(r.code)) recovered++;
    }
    return output({truncated,episodes,types:types.size,verified,open:active.size,recoveredWithoutVerifiedRepair:recovered,
      repeatedDetections:duplicates,recurrences:episodes-types.size,orphanedVerifications:orphaned,
      verifiedPct:episodes?100*verified/episodes:null,meanRepairSeconds:verified?seconds/verified:null});
  }
  if(b.op==='delivery-page' && Number.isFinite(b.start) && Number.isFinite(b.end) &&
     b.end>b.start && b.end-b.start<=86400.000001 && Number.isInteger(b.offset) && b.offset>=0 && b.offset<=9900) {
    const rows=await db.prepare(`SELECT id,received,json_extract(event,'$.payload') payload FROM bob_operations_v1 WHERE stage='push-delivery'
        AND json_extract(event,'$.payload.outcome') IS NOT 'browser-receipt' AND received>=? AND received<? ORDER BY received,id LIMIT 101 OFFSET ?`)
      .bind(b.start,b.end,b.offset).all();
    return output(rows.results.map(r=>({...r,payload:JSON.parse(r.payload)})));
  }
  if(b.op==='receipt-keys' && Array.isArray(b.ids) && b.ids.length<=200 && b.ids.every(id)) {
    const rows=await db.prepare(`SELECT id,received,json_extract(event,'$.payload.receiptId') rid,json_extract(event,'$.payload.receiptState') state
      FROM bob_operations_v1 WHERE id IN (SELECT value FROM json_each(?)) AND stage='push-delivery'
      AND json_extract(event,'$.payload.outcome')='browser-receipt' AND received>=? ORDER BY id`).bind(JSON.stringify(b.ids),now-604800).all();
    return output(rows.results);
  }
  if(b.op==='test-receipts' && id(b.trace)) {
    const rows=await db.prepare(`SELECT DISTINCT json_extract(r.event,'$.payload.receiptState') state FROM bob_operations_v1 a
      JOIN bob_operations_v1 r ON json_extract(r.event,'$.traceId')=json_extract(a.event,'$.payload.receiptId')
      WHERE a.stage='push-delivery' AND r.stage='push-delivery' AND json_extract(a.event,'$.traceId')=?
      AND json_extract(r.event,'$.payload.outcome')='browser-receipt' ORDER BY state`).bind(b.trace).all();
    return output(rows.results.map(r=>r.state));
  }
  return reply(400);
}

async function capacity(request,db,env,ctx) {
  if(request.method!=='POST') return reply(405);
  const length=Number(request.headers.get('Content-Length'));
  if(!Number.isSafeInteger(length)||length<1||length>950000) return reply(413);
  const b=await request.json();
  const slot=v=>Number.isSafeInteger(v)&&v>0&&v%1800===0;
  if(b.op==='slots') {
    const r=await db.prepare('SELECT slot FROM bob_capacity_v1 ORDER BY slot DESC LIMIT 336').all();
    return Response.json(r.results.map(row=>row.slot),{headers});
  }
  if(b.op==='contains' && slot(b.slot)) {
    const r=await db.prepare('SELECT EXISTS(SELECT 1 FROM bob_capacity_v1 WHERE slot=? AND NOT EXISTS(SELECT 1 FROM bob_capacity_v1 WHERE slot>? LIMIT 1 OFFSET 335)) AS stored')
      .bind(b.slot,b.slot).first();
    if(r?.stored!==0 && r?.stored!==1) return reply(503);
    return Response.json(r.stored===1,{headers});
  }
  if(b.op==='get' && Array.isArray(b.slots) && b.slots.length<=6 && b.slots.every(slot)) {
    const r=await db.prepare('SELECT slot,packed FROM bob_capacity_v1 WHERE slot IN (SELECT value FROM json_each(?)) ORDER BY slot DESC')
      .bind(JSON.stringify(b.slots)).all();
    return Response.json(r.results,{headers});
  }
  if(b.op==='put' && Array.isArray(b.rows) && b.rows.length>0 && b.rows.length<=16 &&
     b.rows.every(r=>slot(r.slot)&&typeof r.packed==='string'&&r.packed.length<=140000&&/^[A-Za-z0-9+/]+=*$/.test(r.packed))) {
    await db.batch(b.rows.map(r=>db.prepare('INSERT INTO bob_capacity_v1(slot,packed) VALUES(?,?) ON CONFLICT(slot) DO NOTHING').bind(r.slot,r.packed)));
    if(env.OPS_ARCHIVE) ctx.waitUntil(archiveCapacity(db,env.OPS_ARCHIVE));
    return Response.json(true,{headers});
  }
  return reply(400);
}

async function archiveCapacity(db,archive) {
  const {results}=await db.prepare('SELECT slot,packed FROM bob_capacity_v1 WHERE slot<? ORDER BY slot LIMIT 12')
    .bind(Date.now()/1000-90*86400).all();
  if(!results.length) return;
  const packed=JSON.stringify(results);
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(packed));
  const key='capacity/v1/'+results[0].slot+'/'+Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
  if(await archive.get(key)!==packed) await archive.put(key,packed);
  if(await archive.get(key)!==packed) return;
  await db.prepare('DELETE FROM bob_capacity_v1 WHERE slot IN (SELECT value FROM json_each(?))')
    .bind(JSON.stringify(results.map(r=>r.slot))).run();
}

const statusNames = new Set([...reports, 'signal-history','simulation-status','trade-status',
  'candidate-proofs','monitor-status','diagnostics']);
const validKey = k => k === 'default' || typeof k === 'string' && /^[0-9a-f]{64}$/.test(k);

function instant(value) {
  // Compare source timestamps at microsecond resolution, including zero-fraction Python ISO dates.
  const match = typeof value === 'string' && value.match(/^(.*?:\d\d)(?:\.(\d{1,6}))?(Z|[+-]\d\d:\d\d)$/);
  return match ? Date.parse(match[1]+match[3])*1000 + Number((match[2]||'').padEnd(6,'0')) : NaN;
}

function historySubset(name, p, f) {
  if (!f || !p.window || p.window.offset !== 0 || p.nextOffset != null || p.scanTruncated ||
      !Array.isArray(p.records) || !(instant(p.window.start)<=instant(f.start) &&
      instant(p.window.end)>=instant(f.end))) return null;
  const signal = name === 'signal-history';
  const timeKey = signal ? 'recordedAt' : 'attemptedAt';
  const start = instant(f.start), end = instant(f.end);
  const rows = p.records.filter(row=>instant(row[timeKey])>=start && instant(row[timeKey])<end);
  const result = {...p, window:f, records:rows.slice(f.offset,f.offset+100),
    nextOffset:f.offset+100<rows.length?f.offset+100:null, status:rows.length?'observed':'empty'};
  if (signal) {
    const previous = new Map(), transitions = [], counts = {};
    for (const row of rows) {
      const group = JSON.stringify([row.origin,row.ruleVersion]);
      const state = JSON.stringify([row.direction,row.earlyImpulse.direction,row.earlyImpulse.available]);
      counts[row.direction||'unknown'] = (counts[row.direction||'unknown']||0)+1;
      if (previous.get(group)!==state) transitions.push(row);
      previous.set(group,state);
    }
    Object.assign(result,{recordsInWindow:rows.length,scannedRecords:rows.length,
      counts,transitions:transitions.slice(0,100),transitionsTruncated:transitions.length>100});
  }
  return result;
}

// Input rows are the fixed daily projections from storage_decision_learning.project.
export function weeklyDecisionSummary(rows, end) {
  const day = 86400;
  const date = slot => new Date((slot - 2*day)*1000).toISOString().slice(0,10);
  const counts = ['favorable','unfavorable','flat','neutral','missing'];
  const pairs = ['paired','activeBetter','shadowBetter','equal','neutralShadowFavorable','neutralShadowUnfavorable'];
  const horizons = ['15','60','240'];
  const sides = ['active','shadow'];
  if (!Number.isSafeInteger(end) || end%day || end < 14*day || !Array.isArray(rows) || rows.length>14)
    throw Error('Invalid weekly window');
  const saved = new Map();
  for (const [slot,value] of rows) {
    if (!Number.isSafeInteger(slot) || slot%day || slot<end-14*day || slot>=end || saved.has(slot))
      throw Error('Invalid decision day');
    saved.set(slot,value);
  }
  const zeros = keys => Object.fromEntries(keys.map(k=>[k,0]));
  function window(first) {
    const w={scheduledWeekdays:0,observedWeekdays:0,observedHours:0,otherRuleHours:0,
      startDay:date(first),endDayExclusive:date(first+7*day),horizons:{}};
    for(const h of horizons) w.horizons[h]={active:zeros(counts),shadow:zeros(counts),...zeros(pairs)};
    for(let slot=first;slot<first+7*day;slot+=day) {
      const weekday=new Date((slot-2*day)*1000).getUTCDay();
      if(weekday===0 || weekday===6) continue;
      w.scheduledWeekdays++;
      const v=saved.get(slot);
      if(v?.status!=='observed' || v.day!==date(slot) || v.ruleVersion!=='intraday-trend-follow-v7') continue;
      if(!Number.isInteger(v.observedHours) || v.observedHours<1 || v.observedHours>14 ||
          !Number.isInteger(v.otherRuleHours) || v.otherRuleHours<0 || v.otherRuleHours>v.observedHours)
        throw Error('Invalid hours');
      w.observedWeekdays++;
      w.observedHours+=v.observedHours;
      w.otherRuleHours+=v.otherRuleHours;
      for(const h of horizons) {
        const g=v.horizons[h], out=w.horizons[h];
        const add=(dest,src,key)=>{
          if(!Number.isInteger(src[key]) || src[key]<0 || src[key]>v.observedHours-v.otherRuleHours)
            throw Error('Invalid count');
          dest[key]+=src[key];
        };
        for(const side of sides) for(const k of counts) add(out[side],g[side],k);
        for(const k of pairs) add(out,g,k);
      }
    }
    w.missingWeekdays=w.scheduledWeekdays-w.observedWeekdays;
    w.expectedHours=w.scheduledWeekdays*14;
    w.missingHours=w.expectedHours-w.observedHours;
    for(const h of horizons) for(const side of sides) {
      const c=w.horizons[h][side], n=c.favorable+c.unfavorable+c.flat;
      // Match Python round(rate, 2) for exact half cents such as 3.125.
      const numerator=10000*c.favorable, whole=n ? Math.floor(numerator/n) : 0;
      const remainder=n ? numerator%n : 0;
      const up=2*remainder>n || (2*remainder===n && whole%2===1);
      w.horizons[h][side+'HitRatePct']=n ? (whole+Number(up))/100 : null;
    }
    return w;
  }
  const previous=window(end-14*day),recent=window(end-7*day);
  return {status:previous.observedWeekdays||recent.observedWeekdays?'observed':'not-observed',
    scope:'two-seven-day-windows-saved-hourly-decision-samples',ruleVersion:'intraday-trend-follow-v7',
    endSlotExclusive:end,previous,recent,independentReplayVerified:false,improvementVerified:false,
    netProfitVerified:false,deletionAuthorized:false};
}

async function statusViews(request, db, env) {
  if (request.method !== 'POST') return reply(405);
  const size = Number(request.headers.get('Content-Length'));
  if (!(size>0 && size<=1950000)) return reply(413);
  const value = await request.json();
  if (value.op === 'weekly-compute') {
    if (!env.TURSO_DATABASE_URL || size > 120000) return reply(400);
    try { return Response.json(weeklyDecisionSummary(value.rows,value.end),{headers}); }
    catch { return reply(400); }
  }
  if (value.op === 'save') {
    const {name,key,at,report} = value;
    if (!statusNames.has(name) || !validKey(key) || !Number.isFinite(at) ||
        at<Date.now()/1000-120 || at>Date.now()/1000+5 || !report || typeof report!=='object' || Array.isArray(report)) return reply(400);
    if (env.TURSO_DATABASE_URL) {
      await writeExternalStatus(env,name,key,at,JSON.stringify(report));
      return Response.json(true,{headers});
    }
    await db.batch([db.prepare('INSERT INTO bob_status_views_v1 VALUES(?,?,?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at').bind(name,key,at,JSON.stringify(report)),
      db.prepare("DELETE FROM bob_status_views_v1 WHERE name=? AND key!='default' AND key NOT IN (SELECT key FROM bob_status_views_v1 WHERE name=? AND key!='default' ORDER BY at DESC,key LIMIT 32)").bind(name,name)]);
    return Response.json(true,{headers});
  }
  if (value.op!=='read' || !Array.isArray(value.views) || value.views.length<1 ||
      value.views.length>statusNames.size) return reply(400);
  const output = {}; let bytes=0;
  for (const v of value.views) {
    if (!statusNames.has(v.name) || !validKey(v.key) || !Number.isFinite(v.since)) return reply(400);
    let row = env.TURSO_DATABASE_URL
      ? await readExternalStatus(env,v.name,v.key,v.since)
      : await db.prepare('SELECT at,payload FROM bob_status_views_v1 WHERE name=? AND key=? AND at>=?').bind(v.name,v.key,v.since).first();
    let report = row && JSON.parse(row.payload);
    if (!row && v.filter && ['push-delivery-history','signal-history'].includes(v.name)) {
      row = env.TURSO_DATABASE_URL ? await readExternalStatus(env,v.name,'default',v.since)
        : await db.prepare("SELECT at,payload FROM bob_status_views_v1 WHERE name=? AND key='default' AND at>=?").bind(v.name,v.since).first();
      if (row) report = historySubset(v.name,JSON.parse(row.payload),v.filter);
    }
    if (report && bytes+row.payload.length*3<5800000) {
      output[v.name]={at:row.at,report}; bytes+=row.payload.length*3;
    }
  }
  // These are dated configuration facts, not evidence of a tick or ledger run.
  // Keep optional diagnostics independent of every existing report/read result.
  try {
    output._ownerCloudflareConfig={schemaVersion:1,source:'cloudflare-source-state',
      scope:'dispatcher-configuration',readOnly:true,realOrders:false,
      observedAt:new Date().toISOString(),
      classicDispatchEnabled:env.CLASSIC_CAMPAIGN_ENABLED==='1',
      classicWriterBound:typeof env.CLASSIC_WRITER?.fetch==='function'};
  } catch {}
  return Response.json(output,{headers});
}



const candleHead = 'SELECT revision,digest,latest,row_count FROM bob_candle_d1_head_v1 WHERE source_key=?';
const candleRows = `SELECT r.payload FROM bob_candle_d1_current_v1 c
 JOIN bob_candle_d1_revision_v1 r USING(source_key,open_time,digest)
 WHERE c.source_key=? ORDER BY c.open_time`;
const candleClock = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
const candleSource = {biquote:'biquote · XAU/USD Broker/MT5',xaus:'XAUS · datierte XAU/USD-Historie'};

async function candleHash(s) {
  const bytes = await crypto.subtle.digest('SHA-256', typeof s === 'string' ? new TextEncoder().encode(s) : s);
  return Array.from(new Uint8Array(bytes), b=>b.toString(16).padStart(2,'0')).join('');
}

// Each string is the producer's canonical JSON, preserving its original numeric
// representation for the Python snapshot digest. Never reserialize OHLC in JS.
function candleWindow(payloads, source, frame) {
  if (!Array.isArray(payloads) || payloads.length > 2000) throw Error('window size');
  const rows = new Map();
  const step = candleClock[frame] * 60000;
  let latest = 0;
  for (const raw of payloads) {
    if (typeof raw !== 'string' || raw.length > 1800) throw Error('payload');
    const b = JSON.parse(raw);
    const prices = [b.open,b.high,b.low,b.close];
    if (Object.keys(b).sort().join() !== 'close,high,instrument,isOpen,low,open,openTime,providerIsOpen,source' ||
        b.source !== candleSource[source] || b.instrument !== 'XAU/USD' ||
        b.isOpen !== false || b.providerIsOpen !== false ||
        !Number.isSafeInteger(b.openTime) || b.openTime <= latest ||
        b.openTime % step !== 0 || b.openTime + step > Date.now() ||
        prices.some(p=>!Number.isFinite(p) || p <= 0) ||
        b.high < Math.max(b.open,b.close) || b.low > Math.min(b.open,b.close)) throw Error('invalid candle');
    latest = b.openTime;
    rows.set(latest,raw);
  }
  return {rows, latest, text:'[' + payloads.join(',') + ']'};
}

async function candleCheckpoint(key, request, db, env) {
  if (!/^(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/.test(key))
    return new Response(null,{status:404,headers});
  const head = db.prepare(candleHead).bind(key);
  if (request.method === 'HEAD') {
    const h = await head.first();
    return new Response(null,{status:h ? 200 : 404, headers:h ?
      {...headers,'ETag':'"' + h.digest + '"','X-Bob-Revision':String(h.revision)} : headers});
  }
  if (request.method === 'GET') {
    const [meta,data] = await db.batch([head,db.prepare(candleRows).bind(key)]);
    const h = meta.results[0];
    if (!h) return new Response(null,{status:404,headers});
    const rows = data.results.map(r=>r.payload);
    if (rows.length !== h.row_count || await candleHash('[' + rows.join(',') + ']') !== h.digest)
      return new Response(null,{status:503,headers});
    return Response.json({head:h,rows},{headers});
  }
  // Bounded independent readback of changed and retired clocks, in the same
  // atomic D1 read batch as the head. The caller must already have verified
  // the complete previous snapshot and derive the requested clocks itself.
  // This is not a historical evidence or full-restore endpoint.
  if (request.method === 'POST') {
    const length = Number(request.headers.get('Content-Length'));
    if (!Number.isSafeInteger(length) || length < 1 || length > 4096)
      return new Response(null,{status:413,headers});
    let input;
    try {
      input = await request.json();
      if (!Number.isSafeInteger(input.revision) || input.revision < 1 ||
          typeof input.digest !== 'string' || !/^[a-f0-9]{64}$/.test(input.digest) ||
          !Array.isArray(input.clocks) || input.clocks.length < 1 || input.clocks.length > 64 ||
          input.clocks.some((clock,i)=>!Number.isSafeInteger(clock) || clock<=0 ||
            (i>0 && clock<=input.clocks[i-1]))) throw Error('invalid readback');
    } catch { return new Response(null,{status:400,headers}); }
    const [meta,data] = await db.batch([head, db.prepare(`SELECT c.open_time,r.payload
      FROM json_each(?) requested
      CROSS JOIN bob_candle_d1_current_v1 c
      CROSS JOIN bob_candle_d1_revision_v1 r
      WHERE c.source_key=? AND c.open_time=CAST(requested.value AS INTEGER)
        AND r.source_key=c.source_key AND r.open_time=c.open_time AND r.digest=c.digest
      ORDER BY c.open_time`).bind(JSON.stringify(input.clocks),key)]);
    const h = meta.results[0];
    if (!h || h.revision !== input.revision || h.digest !== input.digest)
      return new Response(null,{status:409,headers});
    return Response.json({head:h,rows:data.results},{headers});
  }
  if (request.method !== 'PUT') return new Response(null,{status:405,headers});
  if (env.CANDLE_CHECKPOINT_WRITES !== '1') return new Response(null,{status:503,headers});
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(length) || length < 1 || length > 2500000)
    return new Response(null,{status:413,headers});
  let old, next, revision;
  try {
    const input = await request.json();
    const [source,frame] = key.split('/');
    old = candleWindow(input.previous,source,frame);
    next = candleWindow(input.rows,source,frame);
    revision = input.revision;
  } catch { return new Response(null,{status:400,headers}); }
  return commitCandleWindow(key, db, env, revision, old, next);
}

async function commitCandleWindow(key, db, env, revision, old, next) {
  if (env.CANDLE_CHECKPOINT_WRITES !== '1') return new Response(null,{status:503,headers});
  if (!Number.isSafeInteger(revision) || revision < 0 || !!revision !== !!old.rows.size ||
      !next.rows.size || next.latest < old.latest ||
      (next.latest === old.latest && next.rows.size < old.rows.size))
    return new Response(null,{status:400,headers});
  const head = db.prepare(candleHead).bind(key);
  const previousDigest = await candleHash(old.text);
  const digest = await candleHash(next.text);
  const h = await head.first();
  if (h?.digest === digest) return Response.json(h,{headers});
  if ((h?.revision ?? 0) !== revision || (h && h.digest !== previousDigest))
    return new Response(null,{status:409,headers});
  if (!h && next.rows.size > 64 && env.CANDLE_INITIAL_BACKFILL_WRITES !== '1')
    return new Response(null,{status:503,headers});
  const changed = [];
  for (const [clock,payload] of next.rows) {
    if (old.rows.get(clock) !== payload) changed.push({clock,payload,hash:await candleHash(payload)});
  }
  const retired = [...old.rows.keys()].filter(clock=>!next.rows.has(clock));
  const op = crypto.randomUUID();
  const claim = revision === 0 ?
    db.prepare('INSERT INTO bob_candle_d1_head_v1(source_key,revision,digest,latest,row_count,op) VALUES(?,1,?,?,?,?) ON CONFLICT DO NOTHING').bind(key,digest,next.latest,next.rows.size,op) :
    db.prepare('UPDATE bob_candle_d1_head_v1 SET revision=revision+1,digest=?,latest=?,row_count=?,op=? WHERE source_key=? AND revision=? AND digest=?').bind(digest,next.latest,next.rows.size,op,key,revision,previousDigest);
  const guard = 'EXISTS(SELECT 1 FROM bob_candle_d1_head_v1 WHERE source_key=? AND revision=? AND op=?)';
  const fence = [key,revision+1,op];
  const batch = [claim];
  if (changed.length) {
    const delta = JSON.stringify(changed);
    batch.push(db.prepare(`INSERT INTO bob_candle_d1_revision_v1(source_key,open_time,digest,payload,d1_first_seen_ms)
      SELECT ?,json_extract(value,'$.clock'),json_extract(value,'$.hash'),json_extract(value,'$.payload'),
        CAST(ROUND((julianday('now')-2440587.5)*86400000) AS INTEGER) FROM json_each(?) WHERE ${guard} ON CONFLICT DO NOTHING`).bind(key,delta,...fence));
    batch.push(db.prepare(`INSERT INTO bob_candle_d1_current_v1(source_key,open_time,digest)
      SELECT ?,json_extract(value,'$.clock'),json_extract(value,'$.hash') FROM json_each(?) WHERE ${guard}
      ON CONFLICT(source_key,open_time) DO UPDATE SET digest=excluded.digest`).bind(key,delta,...fence));
  }
  if (retired.length) batch.push(db.prepare(`DELETE FROM bob_candle_d1_current_v1 WHERE source_key=?
    AND open_time IN (SELECT value FROM json_each(?)) AND ${guard}`).bind(key,JSON.stringify(retired),...fence));
  batch.push(head);
  const result = (await db.batch(batch)).at(-1).results[0];
  if (result?.digest !== digest) return new Response(null,{status:409,headers});
  return Response.json(result,{headers});
}


// Provider acquisition runs inside Cloudflare. There is no Render callback.
async function biquoteJson(path) {
  const response = await fetch('https://biquote.io/api/XAUUSD' + path, {
    redirect:'manual', signal:AbortSignal.timeout(10000),
    headers:{Accept:'application/json','User-Agent':'Bob-Cloudflare-Candles/1.0'}
  });
  if (!response.ok) throw Error('BiQuote HTTP ' + response.status);
  const raw = await response.text();
  if (raw.length > 1500000) throw Error('BiQuote response too large');
  try { return JSON.parse(raw); } catch { throw Error('Response is not JSON'); }
}

export function biquoteHourTarget(previous, packet, now) {
  return biquoteTarget(previous, packet, now, '1h', 64);
}

export function biquoteTarget(previous, packet, now, frame, maxChanges=4000) {
  const step=candleClock[frame]*60000;
  if (!step) throw Error('Invalid interval');
  if (packet?.symbol !== 'XAUUSD' || packet.interval !== frame ||
      !Array.isArray(packet.bars) || !packet.bars.length || packet.bars.length > 1000)
    throw Error('Unexpected BiQuote series');
  const old = candleWindow(previous,'biquote',frame);
  const incoming = new Map();
  const seen = new Set();
  for (const b of packet.bars) {
    if (typeof b?.openTime !== 'string' ||
        !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.0+)?(?:Z|[+-]\d\d:\d\d)$/.test(b.openTime))
      throw Error('Invalid provider timestamp');
    const clock = Date.parse(b.openTime);
    if (!Number.isSafeInteger(clock) || clock <= 0 || clock % step || clock > now ||
        seen.has(clock) || typeof b.isOpen !== 'boolean' ||
        [b.open,b.high,b.low,b.close].some(p=>!Number.isFinite(p) || p<=0) ||
        b.high < Math.max(b.open,b.close) || b.low > Math.min(b.open,b.close))
      throw Error('Invalid provider candle');
    seen.add(clock);
    if (b.isOpen || clock+step > now) continue;
    const prior = old.rows.get(clock);
    const match = prior && JSON.parse(prior);
    if (match && ['open','high','low','close'].every(k=>match[k]===b[k])) {
      incoming.set(clock,prior);
    } else {
      const row={close:b.close,high:b.high,instrument:'XAU/USD',isOpen:false,low:b.low,
        open:b.open,openTime:clock,providerIsOpen:false,source:candleSource.biquote};
      incoming.set(clock,JSON.stringify(row).replace(/[^\x00-\x7f]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0')));
    }
  }
  return mergedWindow(old,incoming,'biquote',frame,maxChanges);
}

function mergedWindow(old,incoming,source,frame,maxChanges) {
  const clocks = [...incoming.keys()].sort((a,b)=>a-b);
  if (!clocks.length || clocks.at(-1)<old.latest) throw Error('Missing or regressing closed series');
  // As in candle_reliability.observe: retain only the older prefix; a gap
  // inside the provider response must not be silently filled from history.
  const target = new Map([...old.rows].filter(([clock])=>clock<clocks[0]));
  for (const clock of clocks) target.set(clock,incoming.get(clock));
  const rows = [...target.values()].slice(-2000);
  const final = candleWindow(rows,source,frame);
  const changed=[...new Set([...old.rows.keys(),...final.rows.keys()])]
    .filter(t=>old.rows.get(t)!==final.rows.get(t)).sort((a,b)=>a-b);
  if (changed.length>maxChanges) throw Error('External series requires bounded catch-up');
  return {rows,changed,final,previous:old};
}


export function xausTarget(previous, packet, now, frame) {
  const base=frame==='4h'?'1h':frame, step=candleClock[base]*60000;
  if (!step || packet?.symbol!=='xau' || packet.currency!=='USD' || packet.interval!==base ||
      packet.label!=='Gold (XAU/USD)' || !Array.isArray(packet.points) || packet.points.length>20000)
    throw Error('Unexpected XAUS series');
  const old=candleWindow(previous,'xaus',frame);
  const points=new Map(), duplicates=new Set();
  for(const p of packet.points) {
    if(!p || !Number.isSafeInteger(p.t) || p.t<=0) continue;
    const clock=p.t*1000;
    if(!Number.isSafeInteger(clock) || clock%step || clock+step>now) continue;
    const prices=[p.o,p.h,p.l,p.c].map(v=>
      (typeof v==='number'||typeof v==='string' && v.trim()!=='') ? Number(v) : NaN);
    if(prices.some(v=>!Number.isFinite(v)||v<=0)) continue;
    const [open,high,low,close]=prices;
    if(low>Math.min(open,close)||high<Math.max(open,close)) continue;
    if(points.has(clock)) duplicates.add(clock);
    points.set(clock,{open,high,low,close});
  }
  for(const clock of duplicates) points.delete(clock);
  const incoming=new Map();
  for(const [clock,p] of [...points].sort(([a],[b])=>a-b)) {
    let bar=p;
    if(frame==='4h') {
      if(clock%(step*4)) continue;
      const group=[p,...[1,2,3].map(n=>points.get(clock+n*step))];
      if(group.some(v=>!v)) continue;
      bar={open:p.open,high:Math.max(...group.map(v=>v.high)),
           low:Math.min(...group.map(v=>v.low)),close:group[3].close};
    }
    const prior=old.rows.get(clock), parsed=prior && JSON.parse(prior);
    if(parsed && ['open','high','low','close'].every(k=>parsed[k]===bar[k])) incoming.set(clock,prior);
    else incoming.set(clock,JSON.stringify({close:bar.close,high:bar.high,instrument:'XAU/USD',isOpen:false,
      low:bar.low,open:bar.open,openTime:clock,providerIsOpen:false,source:candleSource.xaus})
      .replace(/[^\x00-\x7f]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0')));
  }
  return mergedWindow(old,incoming,'xaus',frame,4000);
}

// Error-only operational metadata. Never serialize provider payloads, exception
// messages, stacks, request URLs or credentials; preserve the original rejection.
function reportCandleCollectionFailure(now, source, frame, phase, error) {
  if (!Number.isSafeInteger(now)) return;
  const allowed = ['Error','TypeError','SyntaxError','RangeError','AbortError','TimeoutError','AggregateError'];
  const errorClass = allowed.includes(error?.name) ? error.name : 'Other';
  const validationReason = candleValidationReason(phase,error);
  console.error('BOB_CANDLE_COLLECTION_FAILED',{scheduledTime:now,source,frame,phase,errorClass,
    ...(validationReason ? {validationReason} : {})});
}
export function candleValidationReason(phase, error) {
  if (phase !== 'validation') return undefined;
  switch (error?.message) {
    case 'Unexpected XAUS series': return 'unexpected-series';
    case 'Missing or regressing closed series': return 'missing-or-regressing';
    case 'External series requires bounded catch-up': return 'bounded-catch-up';
    default: return 'other';
  }
}
async function scheduledCandleStep(now, source, frame, phase, run) {
  try { return await run(); }
  catch (error) {
    reportCandleCollectionFailure(now,source,frame,phase,error);
    throw error;
  }
}

async function collectBiQuoteHour(env, now) {
  if (await scheduledCandleStep(now,'biquote','1h','quote',()=>freshBiQuote(now)))
    await collectFrame(env,'1h',false,'biquote',null,null,now);
}

export function dueFrames(now, heads, source='biquote') {
  const latest=new Map(heads.map(row=>[row.source_key,row.latest]));
  const due=['1m','5m','15m','30m','1h','4h'].filter(frame=>{
    const step=candleClock[frame]*60000;
    const closed=Math.floor(now/step)*step-step;
    return (latest.get(source+'/'+frame) || 0)<closed;
  });
  // XAUS has one transfer slot and performs its own fair selection below.
  // Pre-truncating its due set aliases the two rotations and can starve 30m.
  if(source==='xaus' || due.length<=3) return due;
  const minute=Math.floor(now/60000);
  // On close boundaries prioritize trading frames. Rotate one slot on retries
  // so a temporarily unavailable fast series cannot starve slower intervals.
  const third=minute%3===0?2:2+(Math.floor(minute/3)%(due.length-2));
  return [due[0],due[1],due[third]];
}

// Share the existing two consecutive three-frame budgets. Move just the
// slow closes forward. Keep at least one slot for the following minute and
// never run more than three transfers at once. The next slot count is
// deterministic even if this invocation terminates early or a writer races.
function boundaryPlan(now, enabled) {
  const minute=classicCronMinute(now), phase=(minute/60000)%30;
  if (!enabled || phase>1) return {limit:3,advance:0};
  const close=minute-phase*60000;
  if (!classicTradingMinute(close)) return {limit:3,advance:0};
  const moved=close%3600000===0 ? 2 : 1;
  return phase===0 ? {limit:3,advance:moved} : {limit:3-moved,advance:0};
}

async function collectBiQuoteFrames(env, now) {
  const {limit,advance}=boundaryPlan(now,env.CLASSIC_CAMPAIGN_ENABLED==='1' && env.CLASSIC_MODEL_MODE==='1');
  const minute=classicCronMinute(now);
  let quoteAt, slots=limit;
  const confirm=()=>scheduledCandleStep(now,'biquote',null,'quote',()=>freshBiQuote(now));
  try { quoteAt=await confirm(); }
  catch(error) {
    // Spend one of this close's frame slots, never an additional transfer.
    // No retry on stale, closed or invalid quotes. Keep the ordinary tick unchanged.
    const at=Date.now();
    if (!advance || error?.name!=='TimeoutError' || at<now || at>minute+14000) throw error;
    slots--;
    quoteAt=await confirm();
    if (Date.now()>minute+25000) throw error;
  }
  if (!quoteAt) return;
  const heads=()=>scheduledCandleStep(now,'biquote',null,'head',async()=>{
    const db=env.DB.withSession('first-primary');
    const result=await db.prepare("SELECT source_key,latest FROM bob_candle_d1_head_v1 WHERE source_key IN ('biquote/1m','biquote/5m','biquote/15m','biquote/30m','biquote/1h','biquote/4h')").all();
    return result.results;
  });
  const read=async frames=>{
    const jobs=await Promise.allSettled(frames.map(frame=>collectFrame(env,frame,true,'biquote',null,null,now)));
    const failures=jobs.filter(job=>job.status==='rejected');
    if (failures.length) throw new AggregateError(failures.map(job=>job.reason),'External candle collection failed');
  };
  const initial=await heads();
  const first=dueFrames(now,initial).slice(0,slots);
  await read(first);
  if (!advance || first.length!==slots) return;
  // Only newly closed, previously caught-up native series. No synthetic bars,
  // no second attempt at a frame and no attempt to recover old gaps here.
  const series=slots===limit ? ['30m','1h','4h'] : ['1m','5m','15m','30m','1h','4h'];
  const pending=rows=>series.filter(frame=>{
    const step=candleClock[frame]*60000;
    return minute%step===0 && !first.includes(frame) &&
      rows.some(r=>r.source_key==='biquote/'+frame && r.latest===minute-2*step);
  });
  const deferred=pending(initial);
  if (!deferred.length) return;
  // Leave the regular shared ingestion time to win. Recheck the primary
  // before consuming any moved slot. Keep the original quote timestamp.
  const eligible=t=>t>=now && t<=minute+29000 && Number.isSafeInteger(quoteAt) &&
    t>=quoteAt && t-quoteAt<=60000;
  const start=Date.now();
  if (!eligible(start)) return;
  const wait=minute+24000-start;
  if (wait>0) await new Promise(resolve=>setTimeout(resolve,wait));
  if (!eligible(Date.now())) return;
  const current=await heads();
  const outstanding=pending(current).filter(frame=>deferred.includes(frame)).slice(0,advance);
  if (!outstanding.length || !eligible(Date.now())) return;
  await read(outstanding);
}

// Keep the backup source independent of the primary provider's HTTP/freshness
// gate. The existing shared minute tick still owns both bounded branches.
// Neither a stale primary nor a rejected promise can suppress the other.
export function xausTradingWindow(now) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone:'Europe/Zurich',weekday:'short',hour:'2-digit',hourCycle:'h23'
  }).formatToParts(now);
  const weekday = parts.find(p=>p.type==='weekday')?.value;
  const hour = Number(parts.find(p=>p.type==='hour')?.value);
  return ['Mon','Tue','Wed','Thu','Fri'].includes(weekday) && hour>=8 && hour<22;
}

export async function collectCandleSources(env, now, collectors = {}) {
  const biquote = collectors.biquote ?? collectBiQuoteFrames;
  const xaus = collectors.xaus ?? collectXausFrames;
  const work = [Promise.resolve().then(()=>biquote(env,now))];
  if (env.CANDLE_EXTERNAL_XAUS==='1' && xausTradingWindow(now))
    work.push(Promise.resolve().then(()=>xaus(env,now)));
  const jobs = await Promise.allSettled(work);
  const failures = jobs.filter(job=>job.status==='rejected');
  if (failures.length) throw new AggregateError(failures.map(job=>job.reason),'External candle collection failed');
}

async function freshBiQuote(now) {
  const local = new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',weekday:'short'}).format(now);
  if (local==='Sat'||local==='Sun') return;
  const quote=await biquoteJson('');
  const stamp=Date.parse(quote.lastQuoteAt);
  if (quote.symbol!=='XAUUSD'||quote.marketState!=='open'||quote.stale!==false||
      !Number.isFinite(stamp)||stamp>now+60000||Date.now()-stamp>60000) return false;
  return stamp;
}

async function xausPacket(frame, requestedRange) {
  const base=frame==='4h'?'1h':frame;
  const ranges={'1m':'5d','5m':'1mo','15m':'1mo','30m':'1mo','1h':'3mo','4h':'3mo'};
  const url='https://xaus.com/api/v1/chart?symbol=xau&range='+(requestedRange ?? ranges[frame])+'&interval='+base+
    '&fresh='+Math.floor(Date.now()/60000)*60000;
  const response=await fetch(url,{redirect:'manual',signal:AbortSignal.timeout(10000),
    headers:{'User-Agent':'Bob/1.4',Accept:'application/json'}});
  if(!response.ok) throw Error('XAUS HTTP '+response.status);
  const raw=await response.text();
  if(raw.length>4000000) throw Error('Oversized XAUS response');
  return JSON.parse(raw);
}

async function collectXausFrames(env, now) {
  const frame=await scheduledCandleStep(now,'xaus',null,'head',async()=>{
    const db=env.DB.withSession('first-primary');
    const heads=await db.prepare("SELECT source_key,latest FROM bob_candle_d1_head_v1 WHERE source_key LIKE 'xaus/%'").all();
    return xausCollectionFrame(now,heads.results);
  });
  await collectFrame(env,frame,true,'xaus',null,null,now);
}

export function xausCollectionFrame(now, heads) {
  const due = dueFrames(now, heads, 'xaus');
  const minute = Math.floor(now / 60000);
  if (minute % 2 === 0 && due.includes('1m')) return '1m';
  // Rotate against the fixed full list, not a changing/truncated list. Every
  // continuously due slower frame gets an odd-minute slot in each aligned
  // ten-minute block, even if other frames remain overdue. Keep the due
  // phase fixed across blocks; the shifted phase is only for corrections.
  const frames = ['5m', '15m', '30m', '1h', '4h'];
  const dueSlot = Math.floor(minute / 2);
  const slot = dueSlot + Math.floor(minute / 10);
  for (let offset=0; offset<frames.length; offset++) {
    const frame = frames[(dueSlot+offset)%frames.length];
    if (due.includes(frame)) return frame;
  }
  if (minute % 2 === 0) return '1m';

  // With no overdue slower frame, preserve the existing correction rotation.
  return frames[slot % frames.length];
}

// The memo is derived, not an original candle revision. Preserve the existing
// ordering and same-revision repair semantics; only exact replay is a no-op.
export async function saveCandleMemo(db,key,revision,rows) {
  return db.prepare(`INSERT INTO bob_candle_window_memo_v1(source_key,revision,payload)
    VALUES(?,?,?) ON CONFLICT(source_key) DO UPDATE SET revision=excluded.revision,payload=excluded.payload
    WHERE excluded.revision>bob_candle_window_memo_v1.revision
      OR (excluded.revision=bob_candle_window_memo_v1.revision
          AND excluded.payload IS NOT bob_candle_window_memo_v1.payload)`)
    .bind(key,revision,JSON.stringify(rows)).run();
}

export function verifiedReaderReceipt(key,baseline,target) {
  if (!Number.isSafeInteger(baseline.head.revision) || baseline.head.revision < 1 || target.changed.length ||
      baseline.rows.length !== target.rows.length || !target.rows.every((row,i)=>row===baseline.rows[i]))
    throw Error('Original packet not yet committed');
  return {sourceKey:key,revision:baseline.head.revision,changed:0,latest:target.final.latest};
}

async function collectFrame(env,frame,memoized,source='biquote',captured=null,observed=null,scheduledTime=null,verifyOnly=false) {
  let phase='packet';
  try {
    const packet=captured ?? (source==='xaus' ? await xausPacket(frame) : await biquoteJson('/ohlc?interval='+frame+'&limit=1000'));
    phase='baseline';
    const key=source+'/'+frame, db=env.DB.withSession('first-primary');
    const request=(method,obj)=>{
      const body=obj===undefined?undefined:JSON.stringify(obj);
      return new Request('https://candle.internal/',{method,body,headers:body===undefined?{}:
        {'Content-Length':String(new TextEncoder().encode(body).length)}});
    };
    let baseline;
    if (memoized) {
      const memo=await db.prepare(`SELECT h.revision,h.digest,m.payload FROM bob_candle_d1_head_v1 h
      JOIN bob_candle_window_memo_v1 m ON m.source_key=h.source_key AND m.revision=h.revision
      WHERE h.source_key=?`).bind(key).first();
      if (memo) {
        const rows=JSON.parse(memo.payload);
        if (await candleHash('['+rows.join(',')+']')!==memo.digest) throw Error('Window memo checksum mismatch');
        baseline={head:memo,rows};
      }
    }
    const cold=!baseline;
    if (cold) {
      const get=await candleCheckpoint(key,request('GET'),db,env);
      if (get.status===404 && source==='xaus') baseline={head:{revision:0},rows:[]};
      else {
        if (!get.ok) throw Error('Missing verified D1 baseline');
        baseline=await get.json();
      }
    }
    phase='validation';
    const packetAt=observed ?? Date.now();
    const target=source==='xaus' ? xausTarget(baseline.rows,packet,packetAt,frame) :
      biquoteTarget(baseline.rows,packet,packetAt,frame);
    if (verifyOnly) return verifiedReaderReceipt(key,baseline,target);
    let revision=baseline.head.revision+Number(target.changed.length>0);
    if (target.changed.length) {
      phase='commit';
      const put=await commitCandleWindow(key,db,env,baseline.head.revision,target.previous,target.final);
      if (!put.ok) {
        if (put.status===409) {
          phase='commit-conflict';
          // A concurrent writer may already have applied this entire packet.
          // Read its committed memo once. Never replay a stale write.
          const won=await db.prepare(`SELECT h.revision,h.digest,m.payload FROM bob_candle_d1_head_v1 h
            JOIN bob_candle_window_memo_v1 m ON m.source_key=h.source_key AND m.revision=h.revision
            WHERE h.source_key=?`).bind(key).first();
          if (won && won.revision>baseline.head.revision) {
            const rows=JSON.parse(won.payload);
            if (await candleHash('['+rows.join(',')+']')!==won.digest) throw Error('Window memo checksum mismatch');
            const checked=source==='xaus'?xausTarget(rows,packet,packetAt,frame):biquoteTarget(rows,packet,packetAt,frame);
            if (!checked.changed.length) {
              const receipt=verifiedReaderReceipt(key,{head:won,rows},checked);
              console.log('BOB_CANDLE_ALREADY_COMMITTED',key,receipt.revision);
              return receipt;
            }
          }
        }
        throw Error('D1 rejected '+key+' delta: '+put.status);
      }
      const committed=await put.json();
      const {digest}=committed;
      if (!Number.isSafeInteger(committed.revision) || committed.revision<revision ||
          digest!==await candleHash(target.final.text)) throw Error('Invalid committed candle head');
      revision=committed.revision;
      phase='readback';
      for(let i=0;i<target.changed.length;i+=64) {
        const clocks=target.changed.slice(i,i+64);
        const proof=await candleCheckpoint(key,request('POST',{revision,digest,clocks}),db,env);
        if (!proof.ok) throw Error('D1 delta readback unavailable: '+proof.status);
        const actual=await proof.json();
        const expected=clocks.filter(t=>target.final.rows.has(t)).map(t=>[t,target.final.rows.get(t)]);
        if (actual.head.digest!==digest || actual.head.revision!==revision ||
            JSON.stringify(actual.rows.map(r=>[r.open_time,r.payload]))!==JSON.stringify(expected))
          throw Error('D1 provider readback mismatch');
      }
    }
    if (memoized && (cold || target.changed.length)) {
      phase='memo';
      await saveCandleMemo(db,key,revision,target.rows);
    }
    phase='receipt';
    console.log('BOB_EXTERNAL_CANDLE',key,revision,target.changed.length);
    return {sourceKey:key,revision,changed:target.changed.length,latest:target.final.latest};
  } catch (error) {
    reportCandleCollectionFailure(scheduledTime,source,frame,phase,error);
    throw error;
  }
}


// Same closed-window inputs and directional rules as server._mtf_score.
// The consumer checks age at read time, including when an upstream job stops.
export function externalMtf(rows, frame, now) {
  const step=candleClock[frame]*60000;
  const closed=rows.slice(-220).map(raw=>JSON.parse(raw));
  const n=closed.length, count={bars:n};
  const neutral={dir:'NEUTRAL',available:false};
  if (n>=3 && (closed[n-1].openTime-closed[n-2].openTime!==step ||
                closed[n-2].openTime-closed[n-3].openTime!==step))
    return {...neutral,fresh:false,reason:'Ungültige oder lückenhafte Kerzen',...count};
  if (n<100) return {...neutral,reason:'zu wenig Historie',...count};
  const latest=closed[n-1].openTime;
  const age=now-latest;
  if (age<0 || age>step*2)
    return {...neutral,fresh:false,openTime:latest,reason:age<0?'Kurszeit zukünftig':'Historie zu alt',...count,ageMs:age};
  const values=closed.map(b=>b.close);
  const ema=(prev,value,period)=>value*(2/(period+1))+prev*(1-2/(period+1));
  let fast=values[0],slow=fast,ema20=fast,ema50=fast,signal=0,macd=0,gains=0,losses=0;
  for(let i=1;i<n;i++) {
    const v=values[i],d=v-values[i-1];
    ema20=ema(ema20,v,20); ema50=ema(ema50,v,50);
    fast=v*2/13+fast*(1-2/13); slow=v*2/27+slow*(1-2/27);
    macd=fast-slow; signal=ema(signal,macd,9);
    if(i<=14) {
      gains+=Math.max(d,0); losses+=Math.max(-d,0);
      if(i===14) { gains/=14; losses/=14; }
    } else {
      gains=(gains*13+Math.max(d,0))/14; losses=(losses*13+Math.max(-d,0))/14;
    }
  }
  const rsi=gains===0&&losses===0?50:losses===0?100:100-100/(1+gains/losses);
  const trend=Math.sign(ema20-ema50),momentum=Math.sign(macd-signal);
  const score=trend && momentum===trend ? trend*(Math.sign(values[n-1]-ema20)===trend && Math.sign(rsi-50)===trend?1:0.5):0;
  return {dir:score>=0.5?'LONG':score<=-0.5?'SHORT':'NEUTRAL',available:true,reason:'ok',bars:n,
    rsi:Number(rsi.toFixed(2)),score,ageMs:age,fresh:true,openTime:latest};
}

// Read-only H4 context from the same verified memo snapshot. Never persist derived prices.
export function h4Context(frames, now) {
  const H=3600000, step=4*H, end=Math.floor(now/step)*step;
  const rows=frames['4h'].slice(-3).map(JSON.parse);
  const blocked={available:false,reason:'unverified-gap'};
  if(!rows.length || !Number.isSafeInteger(end)) return blocked;
  const valid=(b,t)=>b.openTime===t && b.instrument==='XAU/USD' &&
    b.source===candleSource.biquote && b.isOpen===false && !b.estimated &&
    b.providerIsOpen!==true && ['open','high','low','close'].every(k=>Number.isFinite(b[k])&&b[k]>0) &&
    b.low<=Math.min(b.open,b.close) && b.high>=Math.max(b.open,b.close);
  if(rows.some((b,i)=>!valid(b,b.openTime)||!Number.isSafeInteger(b.openTime)||
    b.openTime%step || b.openTime>=end || (i && rows[i-1].openTime>=b.openTime))) return blocked;
  const first=rows[0].openTime;
  if(end-first>16*step) return blocked;
  const missing=[];
  for(let t=first;t<end;t+=step) if(!rows.some(b=>b.openTime===t)) missing.push(t);
  if(!missing.length) return {available:rows.length===3,derived:[]};
  const inputs=['1h','15m'].map(tf=>frames[tf].slice(-260).map(JSON.parse));
  const derived=[],weekend=[];
  for(const t of missing) {
    let bar;
    for(const [i,series] of inputs.entries()) {
      const n=i?16:4;
      const group=series.filter(b=>b.openTime>=t && b.openTime<t+step);
      if(group.length!==n || !group.every((b,j)=>valid(b,t+j*step/n))) continue;
      bar={openTime:t,open:group[0].open,high:Math.max(...group.map(b=>b.high)),
        low:Math.min(...group.map(b=>b.low)),close:group.at(-1).close,
        derivedFrom:i?'biquote/15m':'biquote/1h',isOpen:false,derived:true};
      break;
    }
    if(bar) derived.push(bar);
    else if([0,6].includes(new Date(t).getUTCDay()) &&
      new Date(t+step-1).getUTCDay()===new Date(t).getUTCDay() &&
      !(new Date(t).getUTCDay()===0 && new Date(t).getUTCHours()>=20)) weekend.push(t);
    else return blocked;
  }
  if(weekend.length) return {...blocked,reason:'weekend-session-unverified',weekend,derived};
  return {available:rows.length+derived.length>=3,derived};
}

async function candleResults(db, now) {
  const {results}=await db.prepare(`SELECT m.source_key,m.revision,m.payload,h.digest FROM bob_candle_window_memo_v1 m
    JOIN bob_candle_d1_head_v1 h ON m.source_key=h.source_key AND m.revision=h.revision
    WHERE m.source_key IN ('biquote/5m','biquote/15m','biquote/1h','biquote/4h')`).all();
  const scores={},revisions={},frames={};
  for(const row of results) {
    const frame=row.source_key.split('/')[1];
    const series=JSON.parse(row.payload);
    if(await candleHash('['+series.join(',')+']')!==row.digest)
      return new Response(null,{status:503,headers});
    frames[frame]=series;
    scores[frame]=externalMtf(series,frame,now);
    revisions[frame]=row.revision;
  }
  if(Object.keys(scores).length!==4) return Response.json({status:'incomplete',revisions},{status:503,headers});
  const valid=['5m','15m'].every(tf=>scores[tf].available && scores[tf].fresh);
  const setup=scores['15m'].dir, timing=scores['5m'].dir;
  const overall=valid && setup===timing ? setup:'NEUTRAL';
  const reason=!valid?'Intraday-MTF unvollständig oder veraltet':setup==='NEUTRAL'?'15m-Setup neutral':
    setup!==timing?'5m bestätigt das 15m-Setup nicht':'Intraday: 15m Setup · 5m Einstieg · 1h/4h Kontext';
  return Response.json({overall,valid,results:scores,h4Recovery:h4Context(frames,now),revisions,source:'biquote',verifiedAt:new Date(now).toISOString(),
    hierarchy:{regime:scores['4h'].dir,trend:scores['1h'].dir,setup,timing,bias:overall==='LONG'?1:overall==='SHORT'?-1:0,reason}},
    {headers});
}


const fibLevels=['r382','r500','r618','r786','e1272','e1618'];
const fibSteps={'5m':300000,'15m':900000,'1h':3600000};

export function fibonacciCrossings(monitor, rows, now) {
  const step=fibSteps[monitor.timeframe];
  let {processedAt,previousClose}=monitor;
  const events=[];
  const lastCloseAt=rows.length ? rows.at(-1).openTime+step : null;
  if(lastCloseAt===null || now-lastCloseAt>2*step)
    return {processedAt,previousClose,lastCloseAt,status:'unavailable',events};
  for(const bar of rows) {
    const closedAt=bar.openTime+step;
    if(closedAt<=processedAt) continue;
    if(closedAt-processedAt<=2*step && now-closedAt<=2*step) {
      for(const [level,price] of Object.entries(monitor.levels)) {
        const up=previousClose<=price && price<bar.close;
        const down=bar.close<price && price<=previousClose;
        if(up||down) events.push({level,close:bar.close,closedAt,up});
      }
    }
    processedAt=closedAt;
    previousClose=bar.close;
  }
  return {processedAt,previousClose,lastCloseAt,status:'active',events};
}

async function fibonacciResults(request, db) {
  const raw=await request.text();
  if(raw.length>32768) return new Response(null,{status:413,headers});
  let monitors;
  try { monitors=JSON.parse(raw); } catch { return new Response(null,{status:400,headers}); }
  const positive=x=>Number.isFinite(x)&&x>0;
  const now=Date.now();
  if(!Array.isArray(monitors)||!monitors.length||monitors.length>32||
     monitors.some(m=>!m||!Object.hasOwn(fibSteps,m.timeframe)||!positive(m.processedAt)||
       !positive(m.previousClose)||!m.levels||Object.keys(m.levels).length!==fibLevels.length||
       !fibLevels.every(k=>positive(m.levels[k]))))
    return new Response(null,{status:400,headers});
  const frames=[...new Set(monitors.map(m=>m.timeframe))];
  const batches=await db.batch(frames.map(tf=>db.prepare(`SELECT r.payload FROM bob_candle_d1_current_v1 c
    JOIN bob_candle_d1_revision_v1 r USING(source_key,open_time,digest)
    WHERE c.source_key=? AND c.open_time<=? ORDER BY c.open_time DESC LIMIT 12`)
    .bind('biquote/'+tf,now-fibSteps[tf])));
  const windows=new Map(frames.map((tf,i)=>[tf,batches[i].results.map(r=>JSON.parse(r.payload)).reverse()]));
  return Response.json({checkedAt:now,results:monitors.map(m=>fibonacciCrossings(m,windows.get(m.timeframe),now))},{headers});
}

export async function immutableCandleArchive(request, bucket, kind, digest) {
  if (!bucket) return new Response(null, {status:503,headers});
  const key = 'gold-candle-history/v1/' + (kind === 'pages'
    ? digest + '.json.gz' : 'snapshots/' + digest + '.json');
  if (request.method === 'GET') {
    const obj = await bucket.get(key);
    return new Response(obj ? obj.body : null, {status:obj ? 200 : 404,headers:{
      'Content-Type':'application/octet-stream','Cache-Control':'private, no-store'}});
  }
  if (request.method !== 'PUT') return new Response(null,{status:405,headers});
  const length = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(length) || length < 1 || length > 1500000)
    return new Response(null,{status:413,headers});
  const body = await request.arrayBuffer();
  const sum = await crypto.subtle.digest('SHA-256',body);
  const hex = Array.from(new Uint8Array(sum), b=>b.toString(16).padStart(2,'0')).join('');
  if (body.byteLength !== length || hex !== digest) return new Response(null,{status:400,headers});
  await bucket.put(key,body,{onlyIf:{etagDoesNotMatch:'*'},sha256:sum});
  return new Response(null,{status:204,headers});
}

const originalDayMs = 86400000;
const originalKey = day => 'gold-candle-originals/v1/xaus/1h/' + day + '.json';
const originalId = row => row.open_time + '/' + row.fingerprint;

function originalValue(value) {
  return JSON.isRawJSON(value) ? Number(value.rawJSON) : value;
}

function sameOriginalField(a, b) {
  if (a === b) return true;
  if ((!JSON.isRawJSON(a) && !JSON.isRawJSON(b)) || originalValue(a) !== originalValue(b)) return false;
  // A legacy daily copy can spell 5.0 as 5. Compare exact decimals after
  // the cheap numeric check so distinct high-precision tokens cannot alias.
  const decimal = value => {
    const [mantissa, exp = '0'] = JSON.stringify(value).toLowerCase().split('e');
    const [whole, fraction = ''] = mantissa.split('.');
    const digits = whole + fraction;
    const coefficient = digits.replace(/0+$/, '');
    return coefficient.replace(/^0+/, '') + 'e' + (Number(exp) - fraction.length + digits.length - coefficient.length);
  };
  return decimal(a) === decimal(b);
}

function originalEqual(a, b) {
  const fields = ['openTime','open','high','low','close','source','instrument','isOpen','providerIsOpen'];
  return a.source_key === b.source_key && a.open_time === b.open_time &&
    a.fingerprint === b.fingerprint && a.recorded_at === b.recorded_at &&
    Object.keys(a.payload).length === fields.length && Object.keys(b.payload).length === fields.length &&
    fields.every(k => sameOriginalField(a.payload[k], b.payload[k]));
}

function validOriginal(row) {
  const p = row?.payload;
  if (row?.source_key !== 'xaus/1h' || !Number.isSafeInteger(row.open_time) ||
      row.open_time <= 0 || row.open_time % 3600000 || !/^[a-f0-9]{64}$/.test(row.fingerprint) ||
      !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/.test(row.recorded_at) || !p) return false;
  const at = Date.parse(row.recorded_at);
  const [open, high, low, close] = [p.open,p.high,p.low,p.close].map(originalValue);
  return Number.isFinite(at) && at >= row.open_time + 3600000 && at <= Date.now()+60000 &&
    p.openTime === row.open_time && p.source === candleSource.xaus && p.instrument === 'XAU/USD' &&
    p.isOpen === false && p.providerIsOpen === false && Object.keys(p).length === 9 &&
    [open,high,low,close].every(v => Number.isFinite(v) && v > 0) &&
    low <= Math.min(open,close) && high >= Math.max(open,close);
}

async function readOriginalDay(bucket, day) {
  const object = await bucket.get(originalKey(day));
  if (!object) return {rows:[], etag:null};
  if (object.size > 1500000) throw Error('Original day exceeds read budget');
  const rows = JSON.parse(await object.text(), preserveArchivePrice);
  if (!Array.isArray(rows) || rows.some(r => !validOriginal(r) ||
      Math.floor(r.open_time / originalDayMs) !== day)) throw Error('Invalid stored original day');
  return {rows, etag:object.etag};
}

async function appendOriginalDay(bucket, day, batch) {
  for (let attempt=0; attempt<3; attempt++) {
    const saved = await readOriginalDay(bucket,day);
    const map = new Map(saved.rows.map(r=>[originalId(r),r]));
    for (const row of batch) {
      const previous = map.get(originalId(row));
      if (previous && !originalEqual(previous,row)) throw Error('Conflicting original revision');
      if (!previous) map.set(originalId(row),row);
    }
    if (map.size === saved.rows.length) return;
    const data = JSON.stringify([...map.values()]);
    if (new TextEncoder().encode(data).length>1500000) throw Error('Original day exceeds write budget');
    const condition = saved.etag ? {etagMatches:saved.etag} : {etagDoesNotMatch:'*'};
    if (!await bucket.put(originalKey(day),data,{onlyIf:condition})) continue;
    const actual = new Map((await readOriginalDay(bucket,day)).rows.map(r=>[originalId(r),r]));
    if (batch.every(r=>actual.has(originalId(r)) && originalEqual(actual.get(originalId(r)),r))) return;
    throw Error('Original readback failed');
  }
  throw Error('Original day changed concurrently');
}

async function receiveXausOriginals(request, bucket) {
  if (request.method !== 'POST' || !bucket) return reply(405);
  const size = Number(request.headers.get('Content-Length'));
  if (!Number.isSafeInteger(size) || size<1 || size>32768) return reply(413);
  const rows = JSON.parse(await request.text(), preserveArchivePrice);
  if (!Array.isArray(rows) || !rows.length || rows.length>16 || !rows.every(validOriginal)) return reply(400);
  const days = new Map();
  for (const row of rows) {
    const day = Math.floor(row.open_time / originalDayMs);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(row);
  }
  for (const [day, batch] of days) await appendOriginalDay(bucket,day,batch);
  return Response.json(rows.map(r=>[r.open_time,r.fingerprint,r.recorded_at]),{headers});
}

function preserveArchivePrice(key, value, context) {
  if (typeof value === 'number' && (key === 'open' || key === 'high' || key === 'low' || key === 'close') &&
      context.source !== JSON.stringify(value)) return JSON.rawJSON(context.source);
  return value;
}

async function historicalSeries(request, env, key, frame, paged) {
  if (request.method !== 'GET') return new Response(null,{status:405,headers});
  const params=new URL(request.url).searchParams;
  const manifestId=params.get('manifest'), asOf=params.get('asOf'), cutoff=Date.parse(asOf);
  const step=candleClock[frame]*60000;
  const lastClosed=Math.floor(cutoff/step)*step-step;
  const clock=paged ? Number(params.get('beforeOpenTime') ?? lastClosed+step)-step :
    Number(params.get('openTime'));
  if (!/^[0-9a-f]{64}$/.test(manifestId || '') || !Number.isSafeInteger(clock) || clock<=0 ||
      clock%step || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/.test(asOf || '') ||
      !Number.isFinite(cutoff) || cutoff>Date.now() || clock>lastClosed)
    return new Response(null,{status:400,headers});
  const earliest=paged ? Math.max(step,clock-127*step) : clock;
  const first=Number(params.get('firstOpenTime') ?? earliest);
  if (!Number.isSafeInteger(first) || first%step || first<earliest || first>clock)
    return new Response(null,{status:400,headers});
  const prefix='gold-candle-history/v1/';
  const saved=await env.CANDLE_ARCHIVE.get(prefix+'snapshots/'+manifestId+'.json');
  if (!saved) return new Response(null,{status:404,headers});
  const raw=await saved.text();
  if (await candleHash(raw)!==manifestId) return new Response(null,{status:503,headers});
  const manifest=JSON.parse(raw);
  if (manifest.version!==1 || manifest.key!==key || !Array.isArray(manifest.pages))
    return new Response(null,{status:400,headers});
  const pages=manifest.pages.filter(p=>p.sourceReceipt.first[1]<=clock && p.sourceReceipt.last[1]>=first);
  const requested=params.getAll('delta');
  const configured=new Map();
  if (env.CANDLE_HISTORY_DELTAS) {
    const catalog=JSON.parse(env.CANDLE_HISTORY_DELTAS);
    if (!Array.isArray(catalog) || catalog.length>128)
      return new Response(null,{status:503,headers});
    for (const entry of catalog) {
      if (!entry || !/^[a-f0-9]{64}$/.test(entry.base) || !/^[a-f0-9]{64}$/.test(entry.id) ||
          !Number.isSafeInteger(entry.start) || !Number.isSafeInteger(entry.end) || entry.start>=entry.end)
        return new Response(null,{status:503,headers});
      if (entry.base===manifestId && entry.start<=clock && entry.end>first)
        configured.set(entry.id,entry);
    }
  }
  const deltas=[...new Set([...configured.keys(),...requested])];
  if (deltas.length>8 || deltas.some(id=>!/^[a-f0-9]{64}$/.test(id)))
    return new Response(null,{status:400,headers});
  for (const id of deltas) {
    const object=await env.CANDLE_ARCHIVE.get(prefix+'snapshots/'+id+'.json');
    if (!object) return new Response(null,{status:404,headers});
    const body=await object.text();
    if (await candleHash(body)!==id) return new Response(null,{status:503,headers});
    const delta=JSON.parse(body);
    const range=delta.delta;
    if (delta.version!==2 || delta.key!==key || range?.base!==manifestId ||
        !Number.isSafeInteger(range.startOpenTime) || !Number.isSafeInteger(range.endOpenTimeExclusive) ||
        range.startOpenTime>=range.endOpenTimeExclusive || !Array.isArray(delta.pages) ||
        !delta.pages.length) return new Response(null,{status:400,headers});
    const entry=configured.get(id);
    if (entry && (entry.start!==range.startOpenTime || entry.end!==range.endOpenTimeExclusive))
      return new Response(null,{status:503,headers});
    for (const page of delta.pages) {
      const lo=page.sourceReceipt.first[1], hi=page.sourceReceipt.last[1];
      if (lo<range.startOpenTime || hi>=range.endOpenTimeExclusive || hi<lo)
        return new Response(null,{status:503,headers});
      if (lo<=clock && hi>=first) pages.push(page);
    }
  }
  if (pages.length > 16) return new Response(null,{status:503,headers});
  const revisions=[];
  for (const p of pages) {
    if (!/^[a-f0-9]{64}$/.test(p.compressedSha256) ||
        p.key!==prefix+p.compressedSha256+'.json.gz' || p.uncompressedBytes>1500000)
      return new Response(null,{status:503,headers});
    const obj=await env.CANDLE_ARCHIVE.get(p.key);
    if (!obj || obj.size!==p.compressedBytes) return new Response(null,{status:503,headers});
    let total=0;
    const bounded=new TransformStream({transform(chunk,controller) {
      total+=chunk.byteLength;
      if(total>p.uncompressedBytes) throw Error('Oversized archive page');
      controller.enqueue(chunk);
    }});
    const text=await new Response(obj.body.pipeThrough(new DecompressionStream('gzip')).pipeThrough(bounded)).text();
    if (text.length!==p.uncompressedBytes || await candleHash(text)!==p.sourceReceipt.sha256)
      return new Response(null,{status:503,headers});
    // The source receipts hash Python JSON. Preserve each archived OHLC
    // token on both exact-clock and paginated reads for every series.
    const rows = JSON.parse(text, preserveArchivePrice);
    for(const row of rows) {
      if(row.source_key===key && row.open_time>=first && row.open_time<=clock && row.recorded_at<=asOf)
        revisions.push(row);
    }
  }
  const useOriginalDays = key === 'xaus/1h' && env.XAUS_ORIGINAL_DELIVERY === '1';
  if (useOriginalDays) {
    for (let day=Math.floor(first/originalDayMs); day<=Math.floor(clock/originalDayMs); day++) {
      const saved = await readOriginalDay(env.CANDLE_ARCHIVE,day);
      for (const row of saved.rows) {
        if (row.open_time>=first && row.open_time<=clock && row.recorded_at<=asOf) revisions.push(row);
      }
    }
  }
  if (deltas.length || useOriginalDays) {
    const identities=new Map();
    for (const row of revisions) {
      const id=JSON.stringify([row.open_time,row.fingerprint]);
      const prior=identities.get(id);
      if (prior && !(useOriginalDays ? originalEqual(prior,row) : JSON.stringify(prior)===JSON.stringify(row)))
        return new Response(null,{status:503,headers});
      // The authenticated snapshot keeps its original spelling even when
      // an older daily object contains a numerically equal, normalized copy.
      if (!prior) identities.set(id,row);
    }
    revisions.length=0;
    revisions.push(...identities.values());
    revisions.sort((a,b)=>a.open_time-b.open_time || a.fingerprint.localeCompare(b.fingerprint));
  }
  if (paged) {
    // Return the two original clocks and fingerprints separately. Imported D1
    // observations cannot stand in for PostgreSQL evidence at an earlier cutoff.
    const db=env.DB.withSession('first-primary');
    const live=await db.prepare(`SELECT open_time,digest,payload,d1_first_seen_ms
      FROM bob_candle_d1_revision_v1
      WHERE source_key=? AND open_time BETWEEN ? AND ?
      ORDER BY open_time,digest LIMIT 513`).bind(key,first,clock).all();
    if (live.results.length>512) return new Response(null,{status:503,headers});
    return Response.json({key,manifest:manifestId,...(deltas.length?{deltas}:{}),asOf,firstOpenTime:first,lastOpenTime:clock,
      nextBeforeOpenTime:first>step?first:null,
      archiveRevisions:revisions,
      d1Revisions:live.results.filter(row=>Number.isSafeInteger(row.d1_first_seen_ms) &&
        row.d1_first_seen_ms<=cutoff)
    },{headers});
  }
  return Response.json({key,openTime:clock,asOf,manifest:manifestId,...(deltas.length?{deltas}:{}),
    status:revisions.length===0?'absent':revisions.length===1?'unique':'ambiguous',revisions},{headers});
}

// Native D1 observations have a different fingerprint and observation clock from
// the older PostgreSQL archive. Preserve the producer's exact JSON text.
const d1ArchivePrefix = 'gold-candle-history/v1/d1-observations/';
const observationHash = /^[0-9a-f]{64}$/;
const observationSeries = /^(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/;
const observationPageLimit = 128;
const observationPageBytes = 524288;
const initialObservationCursor = start => [start, '', 0, ''];
const observationCursor = row => [row.d1_first_seen_ms, row.source_key, row.open_time, row.digest];

function validObservationCursor(cursor, start) {
  if (!Array.isArray(cursor) || cursor.length !== 4) return false;
  const [seen,series,clock,digest] = cursor;
  return Number.isSafeInteger(seen) && seen >= start &&
    (seen === start && series === '' && clock === 0 && digest === '' ||
      observationSeries.test(series) && Number.isSafeInteger(clock) && clock > 0 && observationHash.test(digest));
}

function cursorFollows(left, right) {
  for (let i=0; i<left.length; i++) {
    if (left[i] !== right[i]) return left[i] > right[i];
  }
  return false;
}

async function validateObservationPage(page) {
  if (page.version !== 1 || page.provenance !== 'd1-first-seen' ||
      !Number.isSafeInteger(page.start) || page.start <= 0 || !validObservationCursor(page.after,page.start) ||
      (page.previous === null ? page.after[1] !== '' :
        !observationHash.test(page.previous) || page.after[1] === '') ||
      !Array.isArray(page.rows) || !page.rows.length || page.rows.length > observationPageLimit)
    throw Error('Invalid D1 observation page');
  let prior = page.after;
  for (const row of page.rows) {
    const cursor = observationCursor(row);
    if (!validObservationCursor(cursor,page.start) || !cursor[1] || !cursorFollows(cursor,prior))
      throw Error('Invalid D1 observation order');
    const [source,frame] = row.source_key.split('/');
    const window = candleWindow([row.payload],source,frame);
    if (window.latest !== row.open_time || row.open_time + candleClock[frame]*60000 > row.d1_first_seen_ms ||
        await candleHash(row.payload) !== row.digest) throw Error('D1 observation identity mismatch');
    prior = cursor;
  }
  return prior;
}

async function readObservationHead(bucket) {
  const object = await bucket.get(d1ArchivePrefix+'head.json');
  if (!object) return null;
  if (object.size > 2048) throw Error('Oversized D1 observation head');
  const data = await object.json();
  if (data.version !== 1 || !observationHash.test(data.tip) ||
      !Number.isSafeInteger(data.start) || data.start <= 0 ||
      !validObservationCursor(data.after,data.start) || !data.after[1] || !object.etag)
    throw Error('Invalid D1 observation head');
  return {data,etag:object.etag};
}

async function readObservationPageBytes(bucket, id) {
  if (!observationHash.test(id)) throw Error('Invalid D1 observation digest');
  const object = await bucket.get(d1ArchivePrefix+id+'.json.gz');
  if (!object) return null;
  if (object.size > observationPageBytes) throw Error('Oversized D1 observation object');
  let size = 0;
  const bounded = new TransformStream({transform(chunk,controller) {
    size += chunk.byteLength;
    if (size > observationPageBytes) throw Error('Oversized D1 observation text');
    controller.enqueue(chunk);
  }});
  const bytes = await new Response(object.body.pipeThrough(new DecompressionStream('gzip')).pipeThrough(bounded)).arrayBuffer();
  if (await candleHash(bytes) !== id) throw Error('D1 archive checksum mismatch');
  return bytes;
}

export async function restoreD1ObservationPage(bucket, id) {
  const bytes = await readObservationPageBytes(bucket,id);
  if (!bytes) return null;
  const page = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  await validateObservationPage(page);
  return page;
}

export async function archiveD1ObservationPage(env, now) {
  const start = Number(env.CANDLE_D1_R2_START_MS);
  const end = now - 120000;
  if (!Number.isSafeInteger(start) || start <= 0 || start > end || !env.CANDLE_ARCHIVE)
    throw Error('Missing D1 archive boundary or binding');
  const bucket = env.CANDLE_ARCHIVE;
  const head = await readObservationHead(bucket);
  if (head && head.data.start !== start) throw Error('D1 archive origin changed');
  const after = head?.data.after ?? initialObservationCursor(start);
  // Every new revision gets its first_seen timestamp in the committing D1 INSERT.
  // A stable delay closes timestamp ties. NULL (unknown historical observation
  // time) has separate provenance and is never promoted to a timestamped row.
  const db = env.DB.withSession('first-primary');
  const {results:rows} = await db.prepare(`SELECT source_key,open_time,digest,payload,d1_first_seen_ms
    FROM bob_candle_d1_revision_v1 INDEXED BY bob_candle_d1_observation_archive_order
    WHERE d1_first_seen_ms IS NOT NULL AND (d1_first_seen_ms,source_key,open_time,digest)>(?,?,?,?)
      AND d1_first_seen_ms<=? ORDER BY d1_first_seen_ms,source_key,open_time,digest LIMIT ?`)
    .bind(...after,end,observationPageLimit).all();
  if (!rows.length) return {status:'caught-up',through:end,tip:head?.data.tip ?? null,cursorSeenMs:after[0]};
  const page = {version:1,provenance:'d1-first-seen',start,previous:head?.data.tip ?? null,after,rows};
  const encoder = new TextEncoder();
  let text = JSON.stringify(page);
  if (encoder.encode(text).byteLength > observationPageBytes) {
    // D1 limits rows, but R2 restoration limits UTF-8 bytes. Keep the largest
    // complete prefix; the unchanged keyset query resumes at its last row.
    let size = encoder.encode(JSON.stringify({...page,rows:[]})).byteLength;
    let count = 0;
    for (const row of rows) {
      size += encoder.encode(JSON.stringify(row)).byteLength + (count ? 1 : 0);
      if (size > observationPageBytes) break;
      count++;
    }
    if (!count) throw Error('Single D1 observation exceeds archive limit');
    page.rows = rows.slice(0,count);
    text = JSON.stringify(page);
  }
  const last = await validateObservationPage(page);
  const id = await candleHash(text);
  const key = d1ArchivePrefix+id+'.json.gz';
  if (!await bucket.head(key)) {
    const compressed = await new Response(new Response(text).body.pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
    await bucket.put(key,compressed,{onlyIf:{etagDoesNotMatch:'*'}});
  }
  // A matching SHA of decompressed R2 bytes proves the page matches the page
  // validated above. Independent restore still validates every row it reads.
  if (!await readObservationPageBytes(bucket,id)) throw Error('Missing D1 observation readback');
  const next = {version:1,start,tip:id,after:last};
  const updated = await bucket.put(d1ArchivePrefix+'head.json',JSON.stringify(next),
    {onlyIf:head ? {etagMatches:head.etag} : {etagDoesNotMatch:'*'}});
  if (!updated) return {status:'concurrent-update'};
  return {status:'archived',tip:id,count:page.rows.length,cursorSeenMs:last[0]};
}
