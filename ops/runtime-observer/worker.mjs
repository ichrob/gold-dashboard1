import {requestRepairs, confirmRepairs} from './repair.mjs';
const services = {
  scanner: 'https://bob-private-scanner.onrender.com/health',
  push: 'https://bob-push-service.onrender.com/health',
  background: 'https://bob-private-scanner.onrender.com/health/background',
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

const codes = new Set(["background-not-current", "cfd-worker-stopped", "ci-main-failed", "cloudflare-observability-coverage", "cloudflare-worker-error", "collection-main-failed", "comparison-worker-stopped", "market-worker-stopped", "paper-unhealthy", "push-unhealthy", "push-unreachable", "repair-watch-stalled", "research-worker-stopped", "scanner-degraded", "scanner-unreachable", "screenshot-import-failed", "smoke-main-failed", "spot-change-worker-stopped", "study-original-input-degraded", "study-outcome-coverage-degraded", "study-worker-stale", "trade-setup-stalled", "watchdog-main-failed"]);
const flags = list => Array.isArray(list) ? [...new Set(list.filter(v => codes.has(v)))] : [];
function repairProjection(doc) {
  const known = (value, allowed) => allowed.includes(value) ? value : null;
  const bool = value => typeof value === 'boolean' ? value : null;
  return {
    state: known(doc?.state, ['starting','stopped','stalled','ok','external']),
    executor: known(doc?.executor, ['local','external']),
    configurationValid: bool(doc?.configurationValid),
    renderAnalysisEnabled: bool(doc?.renderAnalysisEnabled),
    running: bool(doc?.running),
  };
}
function projection(scanner, push, background) {
  const build = doc => sha.test(doc?.build ?? '') ? doc.build : null;
  const status = doc => doc?.status === 'ok' ? 'ok' : 'degraded';
  const object = v => v && typeof v === 'object' && !Array.isArray(v);
  const app = object(scanner) ? {status:status(scanner),build:build(scanner),
    assistanceCodes:flags(scanner.assistanceCodes),repairPendingCodes:flags(scanner.repairPendingCodes),
    repairSupervision:repairProjection(scanner.repairSupervision),
    auxiliaryWorkers:{}} : null;
  for (const k of ['automaticCollection','strategyResearch'])
    if (app && object(scanner[k])) app[k]={enabled:scanner[k].enabled===true,running:scanner[k].running===true};
  for (const k of ['cfd-worker-stopped','spot-change-worker-stopped','comparison-worker-stopped'])
    if (app && scanner.auxiliaryWorkers?.[k]?.running===false) app.auxiliaryWorkers[k]={running:false};
  const sender = object(push) ? {ok:push.ok===true,build:build(push)} : null;
  if (sender && object(push.paperObservation)) {
    const {state, pauseReason} = push.paperObservation;
    sender.paperObservation = state === 'paused' && pauseReason === 'owner-storage-pause'
      ? {state, pauseReason}
      : {state: ['ok', 'warming'].includes(state) ? state : 'degraded'};
  }
  const h=push?.studyHealth;
  const studyCodes=['study-original-input-degraded','study-outcome-coverage-degraded','study-worker-stale'];
  if(sender && h?.scope==='bob-original-study-watchdog-v1' && h.readOnly===true && h.realOrders===false &&
      ['observed','stale'].includes(h.status) && Array.isArray(h.codes) && h.codes.length<=3 &&
      h.codes.every(v=>studyCodes.includes(v)) && new Set(h.codes).size===h.codes.length)
    sender.studyHealth={scope:h.scope,readOnly:true,realOrders:false,status:h.status,codes:h.codes};
  return {scanner:app,push:sender,background:object(background)?{status:status(background)}:null};
}

export async function observe(time, store, get = fetch, repairToken, sourceClock = null) {
  const [scanner, push, background] = await Promise.all(Object.values(services).map(url => read(url, get)));
  const health = {scanner: scanner?.status === 'ok', push: push?.ok === true};
  const prior = await store.get('snapshot', 'json');
  if (prior && prior.at >= time) return;
  let release = prior?.release ?? null;
  const verifiedReleaseMatchesHealth = release?.state !== 'verified' || (
    health.scanner && health.push
    && scanner?.build === release.head
    && push?.build === release.head
  );
  if (!release || !release.head || time - release.at >= 1800000 || !verifiedReleaseMatchesHealth) {
    const [main, runs] = await Promise.all([
      read(repo + '/git/ref/heads/main', get),
      read(repo + '/actions/workflows/ci.yml/runs?branch=main&event=push&per_page=5', get),
    ]);
    const head = main?.object?.sha ?? (await read(repo + '/commits/main', get))?.sha;
    const run = runs?.workflow_runs?.find(item => item.head_sha === head && item.name === 'Bob CI' && item.event === 'push');
    const verified = sha.test(head ?? '') && run?.status === 'completed' && run.conclusion === 'success'
      && health.scanner && health.push && scanner.build === head && push.build === head;
    release = {at: time, state: verified ? 'verified' : 'unconfirmed', head: sha.test(head ?? '') ? head : null};
  }
  const checkedAt = Date.now();
  const repairAttempts = await requestRepairs(scanner, repairToken, get);
  const repairReceipts = confirmRepairs(prior?.repairReceipts, scanner, repairAttempts, checkedAt, Date.now());
  await store.put('snapshot', JSON.stringify({at: time, health, release, sourceClock, repairReceipts, repairAttempts, inputs:projection(scanner,push,background)}));
}

export default {
  scheduled(event, env, ctx) {
    ctx.waitUntil(observe(event.scheduledTime, env.RECEIPTS, fetch, env.BOB_WORKER_REPAIR_TOKEN));
  },
  async fetch(request, env) {
    if (request.method !== 'GET' || new URL(request.url).pathname !== '/health') return new Response(null, {status: 404});
    const latest = await env.RECEIPTS.get('snapshot', 'json');
    const age = latest ? Date.now() - latest.at : -1;
    return Response.json({fresh: age >= 0 && age <= 420000, latest}, {headers:{'Cache-Control':'no-store'}});
  },
};

