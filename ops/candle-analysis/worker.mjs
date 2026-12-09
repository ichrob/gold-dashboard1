import {paperInput,readClassicTrades} from './paper-input.mjs';
import {evaluate} from './evaluator.mjs';

export default {
  async fetch(request, env) {
    const url=new URL(request.url), frame=url.searchParams.get('frame')||'15m';
    const classic = url.pathname === '/classic-input';
    if (url.origin === 'https://analysis.internal' && (classic || url.pathname === '/paper-input') &&
        (request.method === 'GET' || (classic && request.method === 'POST'))) {
      let trades;
      if (request.method === 'POST') {
        try { trades = await readClassicTrades(request); }
        catch { return new Response(null,{status:400}); }
      }
      try {
        return Response.json(await paperInput(env.DB.withSession('first-primary'),evaluate,{classic,trades}),
          {headers:{'Cache-Control':'private, no-store'}});
      } catch {
        return new Response(null,{status:503});
      }
    }
    if(request.method!=='GET' || url.pathname!=='/probe' || !['1m','5m','15m','30m','1h','4h'].includes(frame))
      return new Response(null,{status:404});
    const db=env.DB.withSession('first-primary');
    const data=await db.prepare(`SELECT h.source_key,h.digest,h.revision,m.payload
      FROM bob_candle_d1_head_v1 h JOIN bob_candle_window_memo_v1 m
      ON h.source_key=m.source_key AND h.revision=m.revision
      WHERE h.source_key LIKE 'biquote/%'`).all();
    const bars={},revisions={};
    for(const row of data.results) {
      const raw=JSON.parse(row.payload);
      const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode('['+raw.join(',')+']'));
      const digest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
      if(digest!==row.digest)return new Response(null,{status:503});
      const tf=row.source_key.split('/')[1];bars[tf]=raw.slice(-240).map(JSON.parse);revisions[tf]=row.revision;
    }
    if(Object.keys(bars).length!==6)return new Response(null,{status:503});
    // No spot observation is supplied by this candle-only acceptance probe.
    const result=evaluate({timeframe:frame,bundle:{history:{bars_by_tf:bars},spots:{}}});
    return Response.json({scope:'market-only-probe',frame,revisions,ready:result.ready,
      direction:result.direction,analysisBarAt:result.analysisBarAt,decisionReason:result.decisionReason,
      score:result.score,fields:Object.keys(result).length},{headers:{'Cache-Control':'private, no-store'}});
  }
};
