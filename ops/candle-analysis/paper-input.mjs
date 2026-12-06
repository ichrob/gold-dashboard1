// XAUS spot and the versioned BiQuote windows are independent observations.
const quoteUrl = 'https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz';
const frames = ['1m', '5m', '15m', '30m', '1h', '4h'];
const timeWithZone = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;

export function parsePaperSpot(payload, now) {
  const quote = payload?.xau, meta = payload?.data_state;
  const at = Date.parse(meta?.as_of), published = Date.parse(payload?.updated_at);
  if (quote?.currency !== 'USD' || quote.unit !== 'oz' ||
      !Number.isFinite(quote.price) || quote.price <= 0 || quote.price !== payload.spot_usd_oz ||
      meta?.status !== 'fresh' || meta.source !== 'upstream' ||
      !timeWithZone.test(meta.as_of) || !timeWithZone.test(payload.updated_at) ||
      !(at <= published && published <= now && now - at <= 60000)) throw Error('spot-unavailable');
  return {xaus:quote.price, spot_price_as_of:meta.as_of, xaus_is_spot:true,
    is_genuine_xauusd_spot:true, estimated:false};
}

async function readSpot() {
  const res = await fetch(quoteUrl, {redirect:'error', signal:AbortSignal.timeout(3000),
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

export async function paperInput(db, evaluate) {
  // Read the six existing provider windows in one D1 statement for every model.
  // The evaluator and the returned original bars share these exact revisions.
  const quote = await readSpot();
  parsePaperSpot(quote, Date.now());
  const {results} = await db.prepare(`SELECT h.source_key,h.digest,h.revision,m.payload
    FROM bob_candle_d1_head_v1 h JOIN bob_candle_window_memo_v1 m
    ON m.source_key=h.source_key AND m.revision=h.revision
    WHERE h.source_key IN ('biquote/1m','biquote/5m','biquote/15m',
      'biquote/30m','biquote/1h','biquote/4h')`).all();
  const bars = {}, originals = {}, revisions = {};
  for (const row of results) {
    const frame = row.source_key.slice('biquote/'.length);
    if (!frames.includes(frame) || Object.hasOwn(revisions,frame)) throw Error('series-mismatch');
    const raw = JSON.parse(row.payload);
    const bytes = new TextEncoder().encode('['+raw.join(',')+']');
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
      v=>v.toString(16).padStart(2,'0')).join('');
    if (digest !== row.digest) throw Error('series-digest');
    const tail = raw.slice(-240);
    bars[frame] = tail.map(JSON.parse);
    if (['1m','5m','15m'].includes(frame)) originals[frame] = tail;
    revisions[frame] = {revision:row.revision,digest};
  }
  if (frames.some(frame=>!bars[frame]?.length)) throw Error('series-missing');
  const spots = parsePaperSpot(quote,Date.now());
  const result = evaluate({timeframe:'15m',trailAtr:1.5,bundle:{spots,history:{bars_by_tf:bars}}});
  const now = Date.now();
  parsePaperSpot(quote,now);
  if (result.priceFresh !== true || result.dataAt !== Date.parse(spots.spot_price_as_of) ||
      result.price !== spots.xaus || !['LONG','SHORT','NEUTRAL'].includes(result.direction) ||
      !Number.isSafeInteger(result.analysisBarAt) || result.analysisBarAt > now ||
      now-result.analysisBarAt > 20*60000) throw Error('signal-unavailable');
  const market = {ready:result.ready===true,priceFresh:true,direction:result.direction,
    price:result.price,dataAt:result.dataAt,analysisBarAt:result.analysisBarAt};
  // Raw JSON strings retain provider price precision for the Python models.
  return {scope:'external-paper-comparison-v1',now,spots,market,revisions,
    source:quoteUrl,barRows:originals};
}
