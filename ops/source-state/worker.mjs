const headers = {'Cache-Control': 'no-store'};

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (!env.WRITE_TOKEN ||
        request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN)
      return new Response(null, {status: 403, headers});
    const db = env.DB.withSession('first-primary');
    if (path.startsWith('/v1/window/')) return windowOperation(path.slice(11), request, db);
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
    const rows = await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 WHERE digest IN ('+
      keys.map(()=>'?').join(',')+')').bind(...keys).all();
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
