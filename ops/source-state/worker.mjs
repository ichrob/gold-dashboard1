const headers = {'Cache-Control': 'no-store'};

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (!env.WRITE_TOKEN ||
        request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN)
      return new Response(null, {status: 403, headers});
    const db = env.DB.withSession('first-primary');
    if (path.startsWith('/v1/window/')) return windowOperation(path.slice(11), request, db);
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
