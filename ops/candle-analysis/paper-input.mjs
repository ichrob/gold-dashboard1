// XAUS spot and the versioned BiQuote windows are independent observations.
const quoteUrl = 'https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz';
const backupUrl = 'https://api.gold-api.com/price/XAU';
const frames = ['1m', '5m', '15m', '30m', '1h', '4h'];
const timeWithZone = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;

export function parsePaperSpot(payload, now) {
  const quote = payload?.xau, meta = payload?.data_state;
  const at = Date.parse(meta?.as_of), published = Date.parse(payload?.updated_at);
  if (quote?.currency !== 'USD' || !['troy_oz', 'oz'].includes(quote.unit) ||
      !Number.isFinite(quote.price) || quote.price <= 0 || quote.price !== payload.spot_usd_oz ||
      payload.stale === true ||
      (payload.price_as_of !== undefined && (!timeWithZone.test(payload.price_as_of) || Date.parse(payload.price_as_of) !== at)) ||
      meta?.status !== 'fresh' || meta.source !== 'upstream' ||
      !timeWithZone.test(meta.as_of) || !timeWithZone.test(payload.updated_at) ||
      !(at <= published && published <= now && now - at <= 60000)) throw Error('spot-unavailable');
  return {xaus:quote.price, spot_price_as_of:meta.as_of, xaus_is_spot:true,
    is_genuine_xauusd_spot:true, estimated:false};
}

export function parseBackupSpot(payload, now) {
  const at = Date.parse(payload?.updatedAt);
  if (payload?.symbol !== 'XAU' || payload.name !== 'Gold' ||
      (payload.currency !== undefined && payload.currency !== 'USD') ||
      !Number.isFinite(payload.price) || payload.price <= 0 ||
      !timeWithZone.test(payload.updatedAt) || !(at <= now && now-at <= 60000))
    throw Error('backup-spot-unavailable');
  return {xaus:payload.price, spot_price_as_of:payload.updatedAt, xaus_is_spot:true,
    is_genuine_xauusd_spot:true, estimated:false};
}

async function readSpot(url) {
  const res = await fetch(url, {redirect:'error', cache:'no-store', signal:AbortSignal.timeout(3000),
    headers:{Accept:'application/json'}});
  if (!res.ok || !res.body) throw Error('spot-unavailable');
  const reader = res.body.getReader(), decoder = new TextDecoder();
  let n = 0, text = '';
  for (;;) {
    const {done,value} = await reader.read();
    if (done) break;
    n += value.length;
    if (n > 65536) { await reader.cancel(); throw Error('spot-oversize'); }
    text += decoder.decode(value,{stream:true});
  }
  return JSON.parse(text + decoder.decode());
}

// The digest pins a projection of the owner's verified export, outside the code repository.
// In the original protocol a collection cycle cannot adopt ADX until a subsequent
// 42-day validation succeeds. Rejection, missed monitoring and rollback select baseline.
export const proofDigest = '2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b';
export async function classicIssuer(raw) {
  const bytes = new TextEncoder().encode(raw.trim());
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    b => b.toString(16).padStart(2,'0')).join('');
  if (digest !== proofDigest) throw Error('classic-policy-source');
  const proof = JSON.parse(raw);
  const {state} = proof;
  if (state.phase !== 'collection' || state.active !== 'baseline' ||
      state.validationEnds !== state.selectionEnds + 42*86400000) throw Error('classic-policy-protocol');
  return now => {
    if (!Number.isSafeInteger(now) || now < proof.snapshotAt || now >= state.validationEnds) return null;
    return {campaign:'entry-filter-v2-guarded',base:'intraday-trend-follow-v7',variant:'baseline',
      version:'entry-filter-v2-guarded:baseline',issuedAt:now,expiresAt:Math.min(now+120000,state.validationEnds),
      cohort:proof.cohort,sourceDigest:digest,sourceAt:proof.snapshotAt};
  };
}

export async function paperInput(db, evaluate, {classic = false} = {}) {
  // Read the six existing provider windows in one D1 statement for every model.
  // The evaluator and the returned original bars share these exact revisions.
  const {results} = await db.prepare(`SELECT h.source_key,h.digest,h.revision,m.payload,
    CASE WHEN h.source_key='biquote/1m' THEN
      (SELECT payload FROM bob_classic_policy_input_v1 WHERE id=1) END AS policy_payload
    FROM bob_candle_d1_head_v1 h JOIN bob_candle_window_memo_v1 m
    ON m.source_key=h.source_key AND m.revision=h.revision
    WHERE h.source_key IN ('biquote/1m','biquote/5m','biquote/15m',
      'biquote/30m','biquote/1h','biquote/4h')`).all();
  const bars = {}, originals = {}, revisions = {};
  let learningPolicy, issueFromProof;
  for (const row of results) {
    const frame = row.source_key.slice('biquote/'.length);
    if (!frames.includes(frame) || Object.hasOwn(revisions,frame)) throw Error('series-mismatch');
    if (frame === '1m' && row.policy_payload) {
      const policy = JSON.parse(row.policy_payload);
      if (classic && policy?.kind === 'classic-verified-collection-v1')
        issueFromProof = await classicIssuer(row.policy_payload);
      if (policy?.campaign === 'entry-filter-v2-guarded' && policy.base === 'intraday-trend-follow-v7' &&
          ['baseline','adx25','adx30'].includes(policy.variant) &&
          policy.version === policy.campaign+':'+policy.variant &&
          Number.isSafeInteger(policy.issuedAt) && Number.isSafeInteger(policy.expiresAt) &&
          policy.expiresAt > policy.issuedAt && policy.expiresAt-policy.issuedAt <= 120000)
        learningPolicy = policy;
    }
    const raw = JSON.parse(row.payload);
    const bytes = new TextEncoder().encode('['+raw.join(',')+']');
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
      v=>v.toString(16).padStart(2,'0')).join('');
    if (digest !== row.digest) throw Error('series-digest');
    const tail = raw.slice(-240);
    bars[frame] = tail.map(JSON.parse);
    originals[frame] = tail;
    revisions[frame] = {revision:row.revision,digest};
  }
  if (frames.some(frame=>!bars[frame]?.length)) throw Error('series-missing');
  // Finish preparing the immutable candle snapshot before acquiring the spot.
  // If the primary expires during evaluation, evaluate again on the fallback's own price.
  let spots, result, now, source;
  for (const [url, parse] of [[quoteUrl, parsePaperSpot], [backupUrl, parseBackupSpot]]) {
    let quote;
    try {
      quote = await readSpot(url);
      spots = parse(quote,Date.now());
    } catch (error) {
      if (url === backupUrl) throw error;
      continue;
    }
    const evaluatedAt = Date.now();
    if (issueFromProof) learningPolicy = issueFromProof(evaluatedAt);
    const currentPolicy = learningPolicy && learningPolicy.issuedAt <= evaluatedAt && evaluatedAt < learningPolicy.expiresAt
      ? learningPolicy : undefined;
    result = evaluate({learningPolicy:currentPolicy,timeframe:'15m',trailAtr:1.5,bundle:{spots,history:{bars_by_tf:bars}}});
    now = Date.now();
    if (now-Date.parse(spots.spot_price_as_of) > 60000 && url === quoteUrl) continue;
    parse(quote,now);
    source = url;
    break;
  }
  if (result.priceFresh !== true || result.dataAt !== Date.parse(spots.spot_price_as_of) ||
      result.price !== spots.xaus || !['LONG','SHORT','NEUTRAL'].includes(result.direction) ||
      !Number.isSafeInteger(result.analysisBarAt) || result.analysisBarAt > now ||
      now-result.analysisBarAt > 20*60000) throw Error('signal-unavailable');
  // Classic profiles need the evaluator's original plans, gates, trend and score.
  // Keep the existing compact projection alongside the original evaluator result.
  const market = {ready:result.ready===true,priceFresh:true,direction:result.direction,
    price:result.price,dataAt:result.dataAt,analysisBarAt:result.analysisBarAt};
  // Raw JSON strings retain provider price precision for the Python models.
  const classicPolicy = learningPolicy && learningPolicy.issuedAt <= now && now < learningPolicy.expiresAt &&
    result.learningPolicy === learningPolicy.version ? learningPolicy : null;
  return {scope:'external-paper-comparison-v1',now,spots,market,classicMarket:result,
    classicPolicy,classicInputStatus:classicPolicy ? 'policy-confirmed' : 'policy-unavailable',revisions,
    source,barRows:originals};
}
