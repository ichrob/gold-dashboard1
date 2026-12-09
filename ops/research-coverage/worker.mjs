import { verifyGithubOIDCDetail } from './job-auth.mjs';

export default {
  async fetch(request, env) {
    const headers = {'Cache-Control': 'private, no-store'};
    if (new URL(request.url).pathname === '/aiven-health') {
      if (request.method !== 'GET') return new Response(null, {status: 405, headers});
      const token = (request.headers.get('Authorization') || '').match(/^Bearer (\S+)$/)?.[1];
      if (await verifyGithubOIDCDetail(token, fetch, Date.now(), false, 'urn:bob:entwickler:aiven-health') !== 'ok')
        return new Response(null, {status: 403, headers});
      try {
        const live = await env.AIVEN_HEALTH.sample();
        if (live.status === 'observed' && Number.isSafeInteger(live.databaseBytes) && live.databaseBytes > 0 &&
            Number.isFinite(Date.parse(live.observedAt))) return Response.json(live, {headers});
      } catch {
        // Preserve the actual observation timestamp when only historical evidence is available.
      }
      const sample = await env.CATALOG.prepare(`
        SELECT json_extract(payload, '$.archiveWorker.aivenHealth.latest.observedAt') AS observedAt,
               json_extract(payload, '$.archiveWorker.aivenHealth.latest.status') AS status,
               json_extract(payload, '$.archiveWorker.aivenHealth.latest.databaseBytes') AS databaseBytes,
               json_extract(payload, '$.archiveWorker.aivenHealth.latest.clientConnections') AS clientConnections,
               json_extract(payload, '$.archiveWorker.aivenHealth.latest.activeClients') AS activeClients,
               json_extract(payload, '$.archiveWorker.aivenHealth.latest.hostMemoryAvailablePercent') AS hostMemoryAvailablePercent
        FROM (SELECT payload FROM bob_window_report WHERE name='storage-health'
              UNION ALL SELECT payload FROM bob_status_views_v1 WHERE name='storage-health' AND key='default')
        WHERE json_extract(payload, '$.archiveWorker.aivenHealth.latest.readOnly') = 1
          AND json_extract(payload, '$.archiveWorker.aivenHealth.latest.status') = 'observed'
          AND julianday(json_extract(payload, '$.archiveWorker.aivenHealth.latest.observedAt')) IS NOT NULL
        ORDER BY julianday(json_extract(payload, '$.archiveWorker.aivenHealth.latest.observedAt')) DESC LIMIT 1
      `).first();
      return Response.json(sample || {}, {headers});
    }
    if (!env.READ_TOKEN || request.headers.get('Authorization') !== 'Bearer ' + env.READ_TOKEN)
      return new Response(null, {status: 401, headers});
    if (request.method !== 'GET' || new URL(request.url).pathname !== '/daily')
      return new Response(null, {status: 404, headers});
    const {results} = await env.CATALOG.prepare(
      'SELECT day,reported_at,observed,valid,expected FROM bob_research_coverage_daily_v1 WHERE campaign=? ORDER BY day DESC LIMIT 20'
    ).bind('better-v1-20261019').all();
    return Response.json({campaign:'better-v1-20261019', intervalSeconds:30, days:results}, {headers});
  }
};
