const headers = {'Cache-Control': 'no-store'};

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (!env.WRITE_TOKEN ||
        request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN)
      return new Response(null, {status: 403, headers});
    const db = env.DB.withSession('first-primary');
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
