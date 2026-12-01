const services = {
  scanner: 'https://bob-private-scanner.onrender.com/health',
  push: 'https://bob-push-service.onrender.com/health',
};
const repo = 'https://api.github.com/repos/ichrob/gold-dashboard1';
const sha = /^[a-f0-9]{40}$/;

async function read(url, get) {
  try {
    const response = await get(url, {redirect: 'manual', signal: AbortSignal.timeout(8000),
      headers: {'User-Agent': 'bob-runtime-observer', 'Accept': 'application/json'}});
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null;
  }
}

export async function observe(time, store, get = fetch) {
  const [scanner, push] = await Promise.all(Object.values(services).map(url => read(url, get)));
  const health = {scanner: scanner?.status === 'ok', push: push?.ok === true};
  const prior = await store.get('snapshot', 'json');
  if (prior && prior.at >= time) return;
  let release = prior?.release ?? null;
  if (!release || time - release.at >= 1800000) {
    const [main, runs] = await Promise.all([
      read(repo + '/git/ref/heads/main', get),
      read(repo + '/actions/workflows/ci.yml/runs?branch=main&event=push&per_page=5', get),
    ]);
    const head = main?.object?.sha;
    const run = runs?.workflow_runs?.find(item => item.head_sha === head && item.name === 'Bob CI' && item.event === 'push');
    const verified = sha.test(head ?? '') && run?.status === 'completed' && run.conclusion === 'success'
      && health.scanner && health.push && scanner.build === head && push.build === head;
    release = {at: time, state: verified ? 'verified' : 'unconfirmed', head: sha.test(head ?? '') ? head : null};
  }
  await store.put('snapshot', JSON.stringify({at: time, health, release}));
}

export default {
  scheduled(event, env, ctx) {
    ctx.waitUntil(observe(event.scheduledTime, env.RECEIPTS));
  },
  async fetch(request, env) {
    if (request.method !== 'GET' || new URL(request.url).pathname !== '/health') return new Response(null, {status: 404});
    const latest = await env.RECEIPTS.get('snapshot', 'json');
    const age = latest ? Date.now() - latest.at : -1;
    return Response.json({fresh: age >= 0 && age <= 420000, latest}, {headers:{'Cache-Control':'no-store'}});
  },
};
