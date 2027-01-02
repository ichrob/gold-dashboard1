const reply = (value, status=200) => Response.json(value,{status,headers:{'Cache-Control':'no-store'}});
export const upsert = `INSERT INTO bob_weekly_inputs_v1(kind,slot,rev,day,valid,price,eligible,original_at,completed,sign)
 SELECT value->>0,value->>1,value->>2,value->>3,value->>4,value->>5,value->>6,value->>7,value->>8,value->>9
 FROM json_each(?) WHERE true ON CONFLICT(kind,slot) DO UPDATE SET rev=excluded.rev,day=excluded.day,
 valid=excluded.valid,price=excluded.price,eligible=excluded.eligible,original_at=excluded.original_at,
 completed=excluded.completed,sign=excluded.sign WHERE excluded.rev>bob_weekly_inputs_v1.rev`;
// The day index need not be rewritten when only the revision or projection changes.
// The first statement never SETs day/kind/slot. The existing upsert then handles
// new keys or changed days (including tombstones) in the same atomic batch.
export const sameDayUpdate = `UPDATE bob_weekly_inputs_v1 AS current
 SET rev=value->>2,valid=value->>4,price=value->>5,eligible=value->>6,
 original_at=value->>7,completed=value->>8,sign=value->>9
 FROM json_each(?) WHERE current.kind=value->>0 AND current.slot=value->>1
 AND current.day IS value->>3 AND current.rev<value->>2`;

// The existing upsert's final state is the greatest revision per key; the
// first equal revision wins. Normalizing prevents the two batch statements
// from applying intermediate revisions out of order. Never merge distinct keys.
export function latestSyncRows(rows){
    const byKind=new Map();
    for(const row of rows){
        let slots=byKind.get(row[0]);
        if(!slots) byKind.set(row[0],slots=new Map());
        const prior=slots.get(row[1]);
        if(!prior||row[2]>prior[2]) slots.set(row[1],row);
    }
    return [...byKind.values()].flatMap(slots=>[...slots.values()]);
}
export const summarize = `SELECT day,
 count(*) FILTER(WHERE kind='o') observed, count(*) FILTER(WHERE kind='o' AND valid) valid,
 max(slot) FILTER(WHERE kind='o') lastSlot, max(price) FILTER(WHERE kind='o' AND valid) lastValidSourceAt,
 count(*) FILTER(WHERE kind='t') trials, count(*) FILTER(WHERE kind='t' AND completed) completed,
 count(*) FILTER(WHERE kind='t' AND eligible AND NOT completed AND original_at+3780000<?) missingOutcomes,
 count(*) FILTER(WHERE kind='t' AND sign=1) positive, count(*) FILTER(WHERE kind='t' AND sign=-1) negative
 FROM bob_weekly_inputs_v1 WHERE day>=? AND day<=? AND (kind='t' OR (slot>=? AND slot<?)) GROUP BY day`;
export default {
 async fetch(request,env){
    if(!env.ACCESS || request.headers.get('Authorization')!=='Bearer '+env.ACCESS) return reply(null,403);
    const path=new URL(request.url).pathname, db=env.DB.withSession('first-primary');
    if(path==='/latest' && request.method==='GET'){
        const row=await db.prepare('SELECT payload FROM bob_weekly_result_v1 WHERE id=1').first();
        return reply(row?JSON.parse(row.payload):null);
    }
    if(request.method!=='POST') return reply(null,405);
    const data=await request.json();
    if(path==='/sync'){
        if(!Array.isArray(data)||!data.length||data.length>256||data.some(r=>!Array.isArray(r)||r.length!==10||
          !['o','t'].includes(r[0])||!Number.isSafeInteger(r[1])||!Number.isSafeInteger(r[2])||
          (r[3]!==null&&!/^\d{4}-\d{2}-\d{2}$/.test(r[3])))) return reply(null,400);
        const encoded=JSON.stringify(latestSyncRows(data));
        await db.batch([db.prepare(sameDayUpdate).bind(encoded),db.prepare(upsert).bind(encoded)]);
        return reply({ok:true});
    }
    if(path==='/calculate'){
        const {at,days,firstSlot}=data;
        if(!Number.isSafeInteger(at)||!Number.isSafeInteger(firstSlot)||!days?.length||days.length>7) return reply(null,400);
        const cutoff=Math.floor(at/30000)*30000;
        const q=await db.prepare(summarize).bind(at,days[0].day,days.at(-1).day,firstSlot,cutoff).all();
        const rows=days.map(({day,open,close})=>{
            const raw=q.results.find(x=>x.day===day)??{observed:0,valid:0,lastSlot:null,lastValidSourceAt:null,
                trials:0,completed:0,missingOutcomes:0,positive:0,negative:0};
            const expected=Math.max(0,Math.floor((Math.min(cutoff,close)-open)/30000));
            // Match Python round(x,2), including exact half-even ties.
            const pct=expected?Math.min(100,100*raw.valid/expected):null;
            const coveragePct=pct===null?null:Number(pct.toFixed(2));
            const tie=pct!==null && Number.isInteger(pct*8) && !Number.isInteger(pct*4);
            const rounded=tie && Math.floor(pct*100)%2===0 ? Math.floor(pct*100)/100 : coveragePct;
            return {...raw,day,expected,closed:at>=close,coveragePct:rounded,
                missingSlots:Math.max(0,expected-raw.observed),invalidSlots:raw.observed-raw.valid};
        });
        return reply({at,rows});
    }
    if(path==='/publish' && Number.isSafeInteger(data.at) && Array.isArray(data.rows) && data.rows.length<=7){
        await db.prepare('INSERT INTO bob_weekly_result_v1 VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>=bob_weekly_result_v1.at AND (excluded.at IS NOT bob_weekly_result_v1.at OR excluded.payload IS NOT bob_weekly_result_v1.payload)')
            .bind(data.at,JSON.stringify(data)).run();
        // Optional retention: enable only after archive/restore and quota verification.
        // Keep a margin beyond the seven-day read window, including tombstones.
        if (env.WEEKLY_RETENTION_ENABLED === 'true') {
            await db.prepare('DELETE FROM bob_weekly_inputs_v1 WHERE (kind,slot) IN (SELECT kind,slot FROM bob_weekly_inputs_v1 WHERE slot<? ORDER BY slot LIMIT 256)')
                .bind(data.at-14*86400000).run();
        }
        return reply({ok:true});
    }
    return reply(null,400);
 }
};

