export default {
  async fetch(request, env) {
    const headers = {'Cache-Control': 'private, no-store'};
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
