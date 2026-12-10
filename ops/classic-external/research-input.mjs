// Read-only. This route has no account balance, order, entry or ledger operation.
const key='bbb112f69367111aa03e9149f62828dfbf7ca6d560849b6560f74478ddfd452e';
const clock=v=>typeof v==='string'&&/^\d{4}-\d\d-\d\dT.+(?:Z|[+-]\d\d:\d\d)$/.test(v)?Date.parse(v):NaN;
const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'});
const fresh=(t,n,ms)=>Number.isFinite(t)&&0<=n-t&&n-t<=ms;
const positive=v=>typeof v==='number'&&Number.isFinite(v)&&v>0;
const hash=async s=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s))),b=>b.toString(16).padStart(2,'0')).join('');
const nope=(state)=>({state,scope:'classic-research-valuation-v1',executable:false,realOrders:false,items:[]});
export async function researchInput(read, prices, now=Date.now()){
  const row=await read('product-audit',key);
  // Missing exact bytes may neither be replaced by the names in the audit
  // nor reconstructed from the separate handset detail-run archive.
  if(!row?.payload)return nope('missing-committed-list');
  const packet=JSON.parse(row.payload),src=packet.classicOriginalList;
  if(!src)return nope('missing-committed-list');
  const raw=src.listJson;
  const t=clock(packet.sourceAt);
  if(src.schema!=='classic-committed-list-v1'||typeof raw!=='string'||new TextEncoder().encode(raw).length>180000||
    !fresh(t,now,24*3600000)||Math.abs(t-row.at*1000)>1||
    await hash(raw)!==src.listSha256||'sha256-v1:'+await hash('bob-product-feed-v1\0'+raw)!==src.auditFeedBinding)
    return nope('invalid-committed-list');
  const feed=JSON.parse(raw),u=clock(feed.listUploadedAt);
  if(feed.listOrigin!=='degiro-screenshot'||!fresh(u,t,24*3600000)||day.format(u)!==day.format(now)||
    !Array.isArray(feed.products)||!feed.products.length||feed.products.length>12||
    feed.products.some(p=>!p||!/^([A-Z]{2})[A-Z0-9]{9}[0-9]$/.test(p.isin))||
    new Set(feed.products.map(p=>p.isin)).size!==feed.products.length)return nope('invalid-or-old-list');
  const items=feed.products.map(p=>({isin:p.isin,model:src.modelTerms?.[p.isin]}));
  const valid=(m,i)=>m?.isin===i&&m.underlying==='XAU/USD'&&['LONG','SHORT'].includes(m.direction)&&
    [43,45,47,'BNP_UNLIMITED','BNP_MINI'].includes(m.classification)&&[m.ko,m.strike,m.ratio].every(positive)&&
    fresh(clock(m.checkedAt),now,30*60000)&&clock(m.tradingEndAt)>now;
  const market=items.some(r=>valid(r.model,r.isin))?await prices():null;
  const end=typeof market?.receivedAt==='number'?Math.max(now,market.receivedAt):now;
  const clocks=[clock(market?.goldAt),clock(market?.fxAt),clock(market?.fxEffectiveAt)];
  const usable=positive(market?.gold)&&positive(market?.fx)&&clocks.every(c=>fresh(c,end,60000))&&Math.max(...clocks)-Math.min(...clocks)<=15000;
  const result=items.map(({isin,model:m})=>{
    if(!valid(m,isin)||!fresh(clock(m?.checkedAt),end,30*60000)||clock(m?.tradingEndAt)<=end)return {isin,state:'missing-current-terms'};
    if(!usable)return {isin,state:'missing-current-gold-or-fx'};
    const sign=m.direction==='LONG'?1:-1;
    const price=sign*(market.gold-m.strike)*m.ratio*market.fx;
    if(sign*(market.gold-m.ko)<=0||!positive(price))return {isin,state:'barrier-or-strike-reached'};
    return {isin,state:'intrinsic-only',currency:'EUR',price,goldAt:market.goldAt,fxAt:market.fxAt,fxEffectiveAt:market.fxEffectiveAt};
  });
  return {...nope(result.some(x=>x.state==='intrinsic-only')?'modeled':'no-eligible-model'),listUploadedAt:feed.listUploadedAt,listSha256:src.listSha256,items:result};
}
async function limited(url){
  const r=await fetch(url,{redirect:'manual',signal:AbortSignal.timeout(3500),headers:{Accept:'application/json'},cache:'no-store'});
  if(!r.ok||!r.body)throw Error('market-unavailable');
  const reader=r.body.getReader(),dec=new TextDecoder();let size=0,s='';
  for(;;){let q=await reader.read();if(q.done)break;size+=q.value.byteLength;if(size>65536){await reader.cancel();throw Error('market-size')};s+=dec.decode(q.value,{stream:true});}
  return JSON.parse(s+dec.decode());
}
export async function liveResearchMarket(){
  try{
    const [g,f]=await Promise.all([limited('https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz'),limited('https://api.exchangerate.dev/v1/latest/USD?symbols=EUR,CHF')]);
    const n=Date.now(),a=clock(g.data_state?.as_of),p=clock(g.updated_at);
    if(g.stale===true||g.data_state?.status!=='fresh'||g.data_state?.source!=='upstream'||g.xau?.currency!=='USD'||
      !['troy_oz','oz'].includes(g.xau?.unit)||g.xau.price!==g.spot_usd_oz||!fresh(a,n,60000)||!(a<=p&&p<=n)||
      (g.price_as_of!==undefined&&clock(g.price_as_of)!==a)||f.result!=='success'||f.base!=='USD'||f.source!=='live'||
      f.sources?.EUR!=='live'||f.market_session!=='open')return null;
    return {gold:g.spot_usd_oz,goldAt:g.data_state.as_of,fx:f.rates?.EUR,fxAt:f.data_updated_at,fxEffectiveAt:f.effective_at?.EUR,receivedAt:n};
  }catch{return null;}
}

const listId=s=>{
  if(typeof s!=='string'||!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(s))return false;
  const d=[...s].map(c=>c<='9'?c:String(c.charCodeAt(0)-55)).join('');
  return [...d].reverse().reduce((a,c,i)=>{const v=Number(c)*(1+i%2);return a+(v>9?v-9:v)},0)%10===0;
};
// A device read may cover a subset. Use only its server-matched identifiers,
// never its unverified display numbers, and never call it the canonical feed.
export async function memberIds(row,n){
  if(!row||typeof row.payload!=='string'||row.payload.length>250000||await hash(row.payload)!==row.digest)return [];
  const r=JSON.parse(row.payload),ids=r.isins,ts=clock(r.originalList?.uploadedAt),rt=clock(r.receivedAt);
  if(r.scope!=='unverified-app-observations-not-market-inputs'||r.tradeApproved!==false||r.realOrders!==false||
    !/^[a-f0-9]{32}$/.test(r.originalList?.batchId)||!Array.isArray(ids)||ids.length<1||ids.length>12||
    !fresh(ts,n,14*3600000)||day.format(ts)!==day.format(n)||!fresh(rt,n,14*3600000)||rt<ts||
    !Array.isArray(r.results)||!ids.every(listId)||new Set(ids).size!==ids.length)return [];
  return ids.filter(i=>r.results.some(v=>v.isin===i&&v.matchedCurrentList===true));
}
export function sgTerms(p,rows,isin,n){
  if(!listId(isin)||p?.Isin!==isin||!Number.isSafeInteger(p.Id)||p.Id<1||p.ExchangeCode!=='CBDE'||p.Status!==1||
    p.AssetNMP!=='XAUUSD'||p.AssetCurrency!=='USD'||p.Currency!=='EUR'||p.TodayBarrierHitDate||
    ![43,45,47].includes(p.ProductClassificationId)||!Array.isArray(rows)||rows.length>512)return null;
  const a=new Map();for(const row of rows){if(!row||typeof row.Name!=='string'||a.has(row.Name))return null;a.set(row.Name,row)}
  const v=k=>a.get(k)?.Value;
  const flags=[v('IsQuanto'),v('Quanto'),p.IsQuanto].filter(x=>x!=null);
  if(v('Isin')!==isin||!flags.length||flags.some(x=>!['false','0','nein','no'].includes(String(x).trim().toLowerCase())))return null;
  const dir=v('PutOrCall'),b=a.get('BarrierTurboCertificate')??a.get('Barrier'),s=a.get('Strike'),r=a.get('Ratio');
  if(!['Call','Put'].includes(dir)||b?.Suffix?.trim()!=='USD'||s?.Suffix?.trim()!=='USD'||r?.Suffix?.trim()!==':1'||
    ![b?.Value,s?.Value,r?.Value].every(positive)||!String(v('StrikeBarrierUpdateTime')||'').match(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d/)||
    v('StrikeBarrierUpdateTime').slice(0,10)!==day.format(n))return null;
  if(p.MaturityDate==null){if(!/Open-End|Unlimited/i.test(String(v('ClassificationName')||'')))return null}
  else if(typeof p.MaturityDate!=='string'||!/^\d{4}-\d\d-\d\d/.test(p.MaturityDate)||p.MaturityDate.slice(0,10)<day.format(n))return null;
  if(dir==='Call'?b.Value<s.Value:b.Value>s.Value)return null;
  return {direction:dir==='Call'?'LONG':'SHORT',ratio:1/r.Value,strike:s.Value,ko:b.Value};
}
export async function observeMembers(row,marketFn=liveResearchMarket,provider=limited,n=Date.now(),now=Date.now){
  const ids=await memberIds(row,n),base=nope('missing-owned-read');
  if(!ids.length)return base;
  const at=JSON.parse(row.payload).originalList.uploadedAt;
  const base2={...base,scope:'handset-membership-model-only',listReferenceAt:at,completeOriginalList:false};
  const hour=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',hour:'numeric',hourCycle:'h23'}).format(n));
  if(hour<8||hour>=22||[0,6].includes(new Date(n).getUTCDay())||['2026-12-24','2026-12-25','2026-12-31','2027-01-01'].includes(day.format(n)))return {...base2,state:'outside-session',items:ids.map(isin=>({isin,state:'identified'}))};
  const origin='https://www.sg-zertifikate.de/EmcWebApi/api/Products/';
  const terms=[];
  for(let i=0;i<ids.length;i+=3)terms.push(...await Promise.all(ids.slice(i,i+3).map(async isin=>{
    if(!/^DE000(?:F[A-H]|S[JQX])/.test(isin))return null;
    try{const p=await provider(origin+isin);if(p?.Isin!==isin||p.ExchangeCode!=='CBDE'||p.Currency!=='EUR'||!Number.isSafeInteger(p.Id)||p.Id<=0)return null;
      return sgTerms(p,await provider(origin+'AllProperties/'+p.Id),isin,n)}catch{return null;}
  })));
  const market=terms.some(Boolean)?await marketFn():null,t=now();
  const dates=[clock(market?.goldAt),clock(market?.fxAt),clock(market?.fxEffectiveAt)];
  const ok=positive(market?.gold)&&positive(market?.fx)&&dates.every(x=>fresh(x,t,60000))&&Math.max(...dates)-Math.min(...dates)<=15000&&fresh(n,t,60000);
  const items=ids.map((isin,i)=>{const m=terms[i];if(!m)return {isin,state:'issuer-terms-unconfirmed'};
    if(!ok)return {isin,state:'missing-current-gold-or-fx'};
    const sign=m.direction==='LONG'?1:-1,price=sign*(market.gold-m.strike)*m.ratio*market.fx;
    if(sign*(market.gold-m.ko)<=0||!positive(price))return {isin,state:'barrier-or-strike-reached'};
    return {isin,state:'intrinsic-only',price,currency:'EUR',goldAt:market.goldAt,fxAt:market.fxAt,fxEffectiveAt:market.fxEffectiveAt};});
  return {...base2,state:items.some(r=>r.state==='intrinsic-only')?'modeled':'no-eligible-model',items};
}

// Existing minute trigger; one latest private snapshot, no financial writes.
// Two natural attempts per morning run, at most three per day across batches.
export async function morningValuation(env,at){
  if(env.CLASSIC_MORNING_RESEARCH!=='1'||!Number.isSafeInteger(at)||at%300000!==0||!fresh(at,Date.now(),60000))return;
  const localDay=day.format(at),hr=t=>Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',hour:'numeric',hourCycle:'h23'}).format(t));
  if(hr(at)<8||hr(at)>=22||[0,6].includes(new Date(at).getUTCDay())||['2026-12-24','2026-12-25','2026-12-31','2027-01-01'].includes(localDay))return;
  const db=env.DB.withSession('first-primary');
  const row=await db.prepare(`SELECT r.digest,json_extract(r.payload,'$.originalList.batchId') batch,
    json_extract(r.payload,'$.originalList.uploadedAt') uploaded,json_extract(r.payload,'$.receivedAt') received,
    s.batch old_batch,s.day old_day,s.at old_at,s.attempts attempts,s.daily daily,s.state old_state
    FROM (SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1) r
    LEFT JOIN bob_classic_morning_research_v1 s ON s.id=1`).first();
  const u=clock(row?.uploaded),received=clock(row?.received),batch=row?.batch;
  if(!/^[a-f0-9]{32}$/.test(batch)||!fresh(u,at,14*3600000)||day.format(u)!==localDay||hr(u)<8||
    !fresh(received,at,14*3600000)||at-received<90000||received<u)return;
  const same=row.old_batch===batch&&row.old_day===localDay;
  if((row.old_day===localDay&&row.daily>=3)||(same&&(row.old_state==='modeled'||row.attempts>=2||at-row.old_at<900000)))return;
  const old=row.old_at??-1;
  const held=await db.prepare(`INSERT INTO bob_classic_morning_research_v1(id,day,batch,at,attempts,daily,state,payload)
    VALUES(1,?,?,?,?,?,'checking',NULL) ON CONFLICT(id) DO UPDATE SET day=excluded.day,batch=excluded.batch,
    at=excluded.at,attempts=excluded.attempts,daily=excluded.daily,state='checking',payload=NULL
    WHERE bob_classic_morning_research_v1.at=? AND excluded.at>bob_classic_morning_research_v1.at`)
    .bind(localDay,batch,at,same?row.attempts+1:1,row.old_day===localDay?row.daily+1:1,old).run();
  if(held.meta?.changes!==1)return;
  const source=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 WHERE digest=?').bind(row.digest).first();
  const value=await observeMembers(source);
  await db.prepare('UPDATE bob_classic_morning_research_v1 SET state=?,payload=? WHERE id=1 AND day=? AND batch=? AND at=?')
    .bind(value.state,JSON.stringify({...value,recordedAt:new Date().toISOString()}),localDay,batch,at).run();
}
