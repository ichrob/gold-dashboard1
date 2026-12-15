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
async function limited(url,headers={}){
  const ctrl=new AbortController(),timer=setTimeout(()=>ctrl.abort(),8000);
  try{
    const r=await fetch(url,{redirect:'manual',signal:ctrl.signal,headers:{Accept:'application/json','Cache-Control':'no-cache',...headers}});
    if(!r.ok||!r.body)throw Error('source-response');
    const reader=r.body.getReader(),dec=new TextDecoder();let size=0,s='';
    for(;;){const q=await reader.read();if(q.done)break;size+=q.value.byteLength;if(size>65536){await reader.cancel();throw Error('source-size')};s+=dec.decode(q.value,{stream:true});}
    return JSON.parse(s+dec.decode());
  }finally{clearTimeout(timer)}
}
// Preserve each original observation. The two XAUS representations can have
// different upstream clocks even though both explicitly identify USD/oz.
const biUrl='https://biquote.io/api/XAUUSD';
export function biSpot(q,now){
  const at=Date.parse(q?.lastQuoteAt);
  if(q?.symbol!=='XAUUSD'||q.marketState!=='open'||q.stale!==false||
     (q.delayed!==undefined&&q.delayed!==false)||!Number.isFinite(q.bid)||!Number.isFinite(q.ask)||
     q.bid<=0||q.ask<q.bid||!Number.isFinite(q.bid+q.ask)||!/(?:Z|[+-]\d\d:\d\d)$/.test(q.lastQuoteAt)||!(at<=now&&now-at<=60000))throw Error('spot-unavailable');
  return {xaus:(q.bid+q.ask)/2,spot_price_as_of:q.lastQuoteAt,xaus_is_spot:true,is_genuine_xauusd_spot:true,estimated:false,quoteBasis:'BiQuote XAUUSD bid/ask midpoint'};
}
export async function liveResearchMarket(provider=limited,now=Date.now,sleep=(t)=>new Promise(r=>setTimeout(r,t)),rounds=5,evidence=null){
  const urls=[biUrl,'https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz','https://biquote.io/api/EURUSD',
    'https://api.exchangerate.dev/v1/latest/USD?symbols=EUR,CHF','https://api.gold-api.com/price/XAU'];
  const start=now(),spots=[],rates=[];
  for(let i=0;i<rounds&&i<8;i++){
    if(i){if(now()-start>(rounds>5?74000:40000))break;await sleep(rounds>5?10000:7500)}
    const [g1,g2,q,f,backup]=await Promise.all((i?urls.slice(0,3):urls).map(url=>Promise.resolve().then(()=>provider(url)).catch(()=>null)));
    const n=now();
    try{const b=biSpot(g1,n);spots.push([b.xaus,b.spot_price_as_of,'BiQuote XAU/USD midpoint']);}catch{}
    for(const g of [g2]){
      const a=clock(g?.data_state?.as_of),p=clock(g?.updated_at);
      if(g?.stale===true||g?.data_state?.status!=='fresh'||g.data_state.source!=='upstream'||g.xau?.currency!=='USD'||
        !['troy_oz','oz'].includes(g.xau?.unit)||!positive(g.xau.price)||g.xau.price!==g.spot_usd_oz||!fresh(a,n,60000)||!(a<=p&&p<=n)||
        (g.price_as_of!==undefined&&clock(g.price_as_of)!==a))continue;
      spots.push([g.spot_usd_oz,g.data_state.as_of,'XAUS spot USD/oz']);
    }
    if(backup?.symbol==='XAU'&&backup.name==='Gold'&&(backup.currency===undefined||backup.currency==='USD')&&positive(backup.price)&&fresh(clock(backup.updatedAt),n,60000))
      spots.push([backup.price,backup.updatedAt,'Gold-API XAU/USD']);
    if(f?.result==='success'&&f.base==='USD'&&f.source==='live'&&f.sources?.EUR==='live'&&f.market_session==='open'&&
       !(Number(f.delayed_minutes)>0)&&f.stale?.EUR!==true&&positive(f.rates?.EUR))rates.push([f.rates.EUR,f.data_updated_at,f.effective_at?.EUR,'exchangerate.dev']);
    if(q?.symbol==='EURUSD'&&q.marketState==='open'&&q.stale===false&&q.delayed!==true&&positive(q.bid)&&positive(q.ask)&&q.ask>=q.bid&&fresh(clock(q.lastQuoteAt),n,60000))
      rates.push([2/(q.bid+q.ask),q.lastQuoteAt,q.lastQuoteAt,'BiQuote EUR/USD']);
    if(evidence)Object.assign(evidence,{round:i+1,observedAt:n,
      goldSourceAt:[g1?.lastQuoteAt,g2?.data_state?.as_of].map(x=>Number.isFinite(clock(x))?x:null),
      fxSourceAt:Number.isFinite(clock(q?.lastQuoteAt))?q.lastQuoteAt:null,
      acceptedSpot:spots.length,acceptedFx:rates.length});
    const pairs=[];
    for(const [gold,goldAt,goldSource] of spots)for(const [fx,fxAt,fxEffectiveAt,fxSource] of rates){
      const times=[clock(goldAt),clock(fxAt),clock(fxEffectiveAt)],diff=Math.max(...times)-Math.min(...times);
      if(times.every(t=>fresh(t,n,60000))&&diff<=15000&&!spots.some(s=>s[2]===goldSource&&clock(s[1])===times[0]&&s[0]!==gold)&&
         !rates.some(f=>f[3]===fxSource&&clock(f[2])===times[2]&&f[0]!==fx))
        pairs.push({gold,goldAt,goldSource,fx,fxAt,fxEffectiveAt,fxSource,receivedAt:n});
    }
    if(pairs.length)return pairs.sort((a,b)=>Number(b.goldSource.startsWith("BiQuote"))-Number(a.goldSource.startsWith("BiQuote"))||Math.min(clock(b.goldAt),clock(b.fxEffectiveAt))-Math.min(clock(a.goldAt),clock(a.fxEffectiveAt)))[0];
  }
  return null;
}
const listId=s=>{
  if(typeof s!=='string'||!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(s))return false;
  const d=[...s].map(c=>c<='9'?c:String(c.charCodeAt(0)-55)).join('');
  return [...d].reverse().reduce((a,c,i)=>{const v=Number(c)*(1+i%2);return a+(v>9?v-9:v)},0)%10===0;
};
// A device read may cover a subset. Use only its server-matched identifiers,
// never its unverified display numbers, and never call it the canonical feed.
export async function memberIds(row,n,{listOnly=false}={}){
  if(!row||typeof row.payload!=='string'||row.payload.length>250000||await hash(row.payload)!==row.digest)return [];
  let r;try{r=JSON.parse(row.payload)}catch{return []}
  const ids=r?.isins,ts=clock(r?.originalList?.uploadedAt),rt=clock(r?.receivedAt);
  const maxAge=14*3600000;
  // Classic's carried universe is membership only. It must have been recorded
  // promptly against the original import; issuer terms and prices are checked
  // on the current session below. Other callers still require a fresh upload.
  const validClock=listOnly?Number.isFinite(rt)&&rt<=n&&fresh(ts,rt,maxAge):
    fresh(ts,n,maxAge)&&fresh(rt,n,maxAge)&&rt>=ts&&day.format(ts)===day.format(n);
  if(r?.scope!=='unverified-app-observations-not-market-inputs'||r.tradeApproved!==false||r.realOrders!==false||
    !/^[a-f0-9]{32}$/.test(r.originalList?.batchId)||!Array.isArray(ids)||ids.length<1||ids.length>12||
    !validClock||!Array.isArray(r.results)||!ids.every(listId)||new Set(ids).size!==ids.length)return [];
  return ids.filter(i=>r.results.some(v=>v?.isin===i&&v.matchedCurrentList===true));
}
// Compare issuer clocks without assigning a timezone to an unzoned field.
// For a civil timestamp with no offset, use the whole possible UTC interval.
function sgClock(raw,dateAllowed=false){
  if(typeof raw!=='string')return null;
  const a=/^(\d{4}-\d{2}-\d{2})(?:T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,7}))?(Z|[+-]\d{2}:\d{2})?)?$/.exec(raw);
  if(!a||(!a[2]&&!dateAllowed))return null;
  const civil=a[1]+'T'+(a[2]||'00')+':'+(a[3]||'00')+':'+(a[4]||'00')+'.'+(a[5]||'').padEnd(3,'0').slice(0,3)+'Z';
  const t=Date.parse(civil);
  if(!Number.isFinite(t)||new Date(t).toISOString()!==civil)return null;
  const up=Number(/[1-9]/.test((a[5]||'').slice(3)));
  if(!a[6])return {first:t-14*3600000,last:t+12*3600000+up,date:a[1]};
  const z=a[6],hh=z==='Z'?0:Number(z.slice(1,3)),mm=z==='Z'?0:Number(z.slice(4));
  if(z==='-00:00'||mm>59||hh>14||(hh===14&&mm))return null;
  const exact=t-(z[0]==='-'?-1:1)*(60*hh+mm)*60000;
  return {first:exact,last:exact+up,date:day.format(exact)};
}
export function sgTerms(p,rows,isin,n,item=null){
  if(!listId(isin)||p?.Isin!==isin||!Number.isSafeInteger(p.Id)||p.Id<1||p.ExchangeCode!=='CBDE'||![1,65].includes(p.Status)||
    p.AssetNMP!=='XAUUSD'||p.AssetCurrency!=='USD'||p.Currency!=='EUR'||p.TodayBarrierHitDate||
    ![43,45,47].includes(p.ProductClassificationId)||!Array.isArray(rows)||rows.length>512)return null;
  const a=new Map();for(const row of rows){if(!row||typeof row.Name!=='string'||a.has(row.Name))return null;a.set(row.Name,row)}
  const v=k=>a.get(k)?.Value;
  const flags=[v('IsQuanto'),v('Quanto'),p.IsQuanto].filter(x=>x!=null);
  const dir=v('PutOrCall'),b=a.get('BarrierTurboCertificate')??a.get('Barrier'),s=a.get('Strike'),r=a.get('Ratio');
  if(v('Isin')!==isin||!['Call','Put'].includes(dir)||b?.Suffix?.trim()!=='USD'||s?.Suffix?.trim()!=='USD'||r?.Suffix?.trim()!==':1'||
     ![b?.Value,s?.Value,r?.Value].every(positive))return null;
  const side=dir==='Call'?'LONG':'SHORT', fixed=p.ProductClassificationId===43&&v('ClassificationName')==='Classic Turbo-Optionsscheine'&&
    b.Value===s.Value&&typeof p.MaturityDate==='string'&&/^\d{4}-\d{2}-\d{2}T/.test(p.MaturityDate)&&p.MaturityDate.slice(0,10)>day.format(n);
  const confirmed=fixed&&staticAudit(item,isin,'Société Générale',side,1/r.Value,n)&&
    item.fieldRecovery.observations.ko?.value===b.Value&&item.fieldRecovery.observations.strike?.value===s.Value;
  if((!flags.length&&!confirmed)||flags.some(x=>!['false','0','nein','no'].includes(String(x).trim().toLowerCase())))return null;
  if(!confirmed){const updated=sgClock(v('StrikeBarrierUpdateTime'));
    if(!updated||updated.date!==day.format(n)||updated.last>n)return null;}
  const end=p.MaturityDate==null?null:sgClock(p.MaturityDate,true);
  if(p.MaturityDate==null){if(!/Open-End|Unlimited/i.test(String(v('ClassificationName')||'')))return null;}
  else if(!end||end.first<=n)return null;
  if(dir==='Call'?b.Value<s.Value:b.Value>s.Value)return null;
  return {contractClockVersion:2,validBefore:end?.first??null,direction:side,ratio:1/r.Value,strike:s.Value,ko:b.Value,termsBasis:confirmed?'fixed-classic-before-maturity':'dated-issuer',termsDate:confirmed?null:day.format(n)};
}
// Only independently sourced observations in the existing private, verified report.
export function staticAudit(item,id,issuer,side,ratio,n){
  const f=item?.fieldRecovery,url='https://www.comdirect.de/inf/zertifikate/'+id;
  if(item?.isin!==id||item.direction!==side||!['issuer-evidence-complete','analysis-evidence-complete','incomplete'].includes(item.state)||
     item.sourceStatusEvidence?.issuerStatus!==1||item.sourceStatusEvidence.issuerTerminal!==false||item.sourceStatusEvidence.issuerVerified!==true||
     f?.isin!==id||f.source!==url||!['active','conflict'].includes(f.state)||f.inactive!==false||!fresh(clock(f.checkedAt),n,3600000)||
     !Array.isArray(f.unresolvedConflicts)||f.unresolvedConflicts.length||!Array.isArray(f.conflicts))return false;
  for(const k of f.conflicts){const d=f.sourceDecisions?.[k],t=item.timeEvidence?.terms?.[k];
    if(!['ko','strike'].includes(k)||d?.state!=='dated-issuer-selected'||d.primaryValue!==t?.value||d.source!==t?.source||d.dateText!==t?.dateText)return false;}
  return Object.entries({issuer,underlying:'XAU/USD',currency:'EUR',direction:side,ratio,quanto:false}).every(([k,v])=>{
    const o=f.observations?.[k];return o?.source===url&&o.conditionVerified===true&&o.value===v&&fresh(clock(o.reviewedAt),n,3600000)});
}
export function bnpTerms(data,item,id,n){
  const p=data?.result,f=p?.first,c=p?.config,side=item?.direction;
  if(!listId(id)||p?.isin!==id||!['LONG','SHORT'].includes(side)||f?.underlyingISIN!=='USFX00000XAU'||f.currency?.isoCode!=='USD'||
    f.strikeCurrencyIsoCode!=='USD'||p.currency?.isoCode!=='EUR'||!p.issuerCompanyName?.startsWith('BNP Paribas')||
    c?.hasMultipleUnderlying!==false||['isMatured','isKnockedOut','isMaturedOrKnockOut','isCanceled','isEarlyRedeemed','isLifeCycleEnded'].some(k=>c[k]!==false)||
    c.isPublicTradable!==true||p.keyFigures?.maturityDateTimestamp!==-1||
    !((p.derivativeTypeName===('Unlimited '+(side==='LONG'?'Long':'Short'))&&f.strikeAbsolute===f.knockOutAbsolute)||
      (p.derivativeTypeName==='MINI Long'&&p.derivativeTypeId===23&&side==='LONG'&&p.delta===1&&f.knockOutAbsolute>=f.strikeAbsolute))||
    ![f.ratio,f.strikeAbsolute,f.knockOutAbsolute].every(positive)||!staticAudit(item,id,'BNP Paribas',side,f.ratio,n))return null;
  const date=day.format(n).split('-').reverse().join('.'),url='https://derivate.bnpparibas.com/product-details/'+id+'/';
  for(const [k,v] of [['ko',f.knockOutAbsolute],['strike',f.strikeAbsolute]]){const t=item.timeEvidence?.terms?.[k];
    if(t?.source!==url||t.sourceField!=='dated-terms-row'||t.conditionVerified!==true||t.conflict||t.dateText!==date||t.sourceTimeRaw!==date||t.value!==v||!fresh(clock(t.reviewedAt),n,3600000))return null;}
  return {contractClockVersion:2,validBefore:null,direction:side,ratio:f.ratio,strike:f.strikeAbsolute,ko:f.knockOutAbsolute,termsBasis:'dated-issuer',termsDate:day.format(n)};
}
export async function auditItems(read,listAt,n){
  if(!read)return [];
  try{const row=await read('product-audit',key);if(!row||typeof row.payload!=='string'||row.payload.length>500000)return [];
    const p=JSON.parse(row.payload),at=clock(p.sourceAt);
    if(p.format!=='gzip-json-v1'||!fresh(at,n,3600000)||Math.abs(at-row.at*1000)>1||typeof p.data!=='string'||p.data.length>350000||!/^[a-f0-9]{64}$/.test(p.sha256))return [];
    const bytes=Uint8Array.from(atob(p.data),c=>c.charCodeAt(0)),r=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
    let size=0,raw='';const dec=new TextDecoder('utf-8',{fatal:true});for(;;){const v=await r.read();if(v.done)break;size+=v.value.length;if(size>2000000){await r.cancel();return []}raw+=dec.decode(v.value,{stream:true})}raw+=dec.decode();
    if(await hash(raw)!==p.sha256)return [];const a=JSON.parse(raw);
    return a.status==='ok'&&clock(a.listUploadedAt)===clock(listAt)&&clock(a.lastCheckedAt)===at&&Array.isArray(a.items)&&a.items.length<=12&&new Set(a.items.map(i=>i.isin)).size===a.items.length?a.items:[];
  }catch{return []}
}
export async function observeMembers(row,marketFn=liveResearchMarket,provider=limited,n=Date.now(),now=Date.now,read=null,only=null,membership={}){
  const ids=await memberIds(row,n,membership),base=nope('missing-owned-read');
  if(!ids.length)return base;
  const at=JSON.parse(row.payload).originalList.uploadedAt;
  const base2={...base,scope:'handset-membership-model-only',listReferenceAt:at,completeOriginalList:false};
  const hour=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',hour:'numeric',hourCycle:'h23'}).format(n));
  if(hour<8||hour>=22||[0,6].includes(new Date(n).getUTCDay())||['2026-12-24','2026-12-25','2026-12-31','2027-01-01'].includes(day.format(n)))return {...base2,state:'outside-session',items:ids.map(isin=>({isin,state:'identified'}))};
  const origin='https://www.sg-zertifikate.de/EmcWebApi/api/Products/';
  const audit=await auditItems(read,at,n),terms=[],excluded=new Set();

  for(let i=0;i<ids.length;i+=3)terms.push(...await Promise.all(ids.slice(i,i+3).map(async isin=>{
    if(only&&!only.includes(isin))return null;
    const item=audit.find(e=>e.isin===isin);
    if(item?.issuerVenue==='Swiss DOTS (CHF)'&&item.nativeCurrency==='CHF'&&item.sourceStatusEvidence?.issuerVerified===true){excluded.add(isin);return null;}
    if(/^DE000P/.test(isin)&&item?.fieldRecovery?.observations?.issuer?.value==='BNP Paribas'){
      try{return bnpTerms(await provider('https://derivate.bnpparibas.com/apiv2/api/v1/product/header/'+isin+'?_='+Math.floor(n/15000)*15000,{clientid:'0',languageid:'de'}),item,isin,n)}catch{return null}
    }
    if(!/^DE000(?:F[A-H]|S[JQX])/.test(isin))return null;
    try{const p=await provider(origin+isin);if(p?.Isin!==isin||p.ExchangeCode!=='CBDE'||p.Currency!=='EUR'||!Number.isSafeInteger(p.Id)||p.Id<=0)return null;
      return sgTerms(p,await provider(origin+'AllProperties/'+p.Id),isin,n,item)}catch{return null;}
  })));
  const checked=now(),market=terms.some(Boolean)?await marketFn():null,t=now();
  const items=ids.map((isin,i)=>terms[i]?researchValue(isin,{...terms[i],checked},market,t):{isin,state:excluded.has(isin)?'excluded-swiss-dots':'issuer-terms-unconfirmed'});
  return {...base2,termSnapshotVersion:1,state:items.some(r=>r.state==='intrinsic-only')?'modeled':'no-eligible-model',items};
}
export function researchValue(isin,m,market,t){
  if(!listId(isin)||m?.contractClockVersion!==2||(m.validBefore!==null&&(!Number.isSafeInteger(m.validBefore)||m.validBefore<=t))||!Number.isSafeInteger(m?.checked)||!fresh(m.checked,t,15*60000)||day.format(m.checked)!==day.format(t)||
     ![m.ratio,m.ko,m.strike].every(positive)||!['LONG','SHORT'].includes(m.direction)||
     !['fixed-classic-before-maturity','dated-issuer'].includes(m.termsBasis)||
     (m.termsBasis==='dated-issuer'&&m.termsDate!==day.format(t)))return {isin,state:'issuer-terms-unconfirmed'};
  const dates=[clock(market?.goldAt),clock(market?.fxAt),clock(market?.fxEffectiveAt)];
  if(!positive(market?.gold)||!positive(market?.fx)||!dates.every(x=>fresh(x,t,60000))||Math.max(...dates)-Math.min(...dates)>15000)
    return {isin,state:'missing-current-gold-or-fx',researchTerms:m};
  const sign=m.direction==='LONG'?1:-1,price=sign*(market.gold-m.strike)*m.ratio*market.fx;
  if(sign*(market.gold-m.ko)<=0||!positive(price))return {isin,state:'barrier-or-strike-reached'};
  return {isin,state:'intrinsic-only',price,currency:'EUR',termsBasis:m.termsBasis,termsDate:m.termsDate,
    basis:{direction:m.direction,ratio:m.ratio,ko:m.ko,strike:m.strike,gold:market.gold,usdEur:market.fx},
    goldSource:market.goldSource,fxSource:market.fxSource,goldAt:market.goldAt,fxAt:market.fxAt,fxEffectiveAt:market.fxEffectiveAt};
}
async function finishMarket(db,row,old,at,read){
  if(old?.scope!=='handset-membership-model-only'||old.executable!==false||old.realOrders!==false||
     !Array.isArray(old.items)||old.items.length>12||clock(old.listReferenceAt)!==clock(row.uploaded)||
     !fresh(row.old_at,at,20*60000)||at<=row.old_at||(old.marketAttempts||0)>=3||(old.marketCheckAt||0)>=at)return;
  const wanted=old.items.filter(i=>i.state==='missing-current-gold-or-fx').map(i=>i.isin);
  if(!wanted.length||!wanted.every(listId)||new Set(wanted).size!==wanted.length)return;
  const latest=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
  if(latest?.digest!==row.digest)return;
  const ids=await memberIds(latest,Date.now());if(!wanted.every(id=>ids.includes(id)))return;
  const claim={...old,marketCheckAt:at,marketAttempts:(old.marketAttempts||0)+1};
  const update=async(prev,next,state)=>db.prepare('UPDATE bob_classic_morning_research_v1 SET payload=?,state=? WHERE id=1 AND day=? AND batch=? AND at=? AND payload=? AND (SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1)=?')
    .bind(next,state,row.old_day,row.batch,row.old_at,prev,row.digest).run();
  const locked=JSON.stringify(claim);if((await update(row.old_payload,locked,row.old_state)).meta?.changes!==1)return;
  let items;
  if(old.termSnapshotVersion!==1){
    // Version 109 stored eligibility but no terms. Revalidate only the eligible
    // identities once for that existing row; no list or counter is reset.
    if(claim.marketAttempts!==1)return;
    const freshResult=await observeMembers(latest,liveResearchMarket,limited,Date.now(),Date.now,read,wanted);
    items=old.items.map(i=>wanted.includes(i.isin)?freshResult.items.find(j=>j.isin===i.isin)??{isin:i.isin,state:'issuer-terms-unconfirmed'}:i);
  }else{
    if(!old.items.some(i=>wanted.includes(i.isin)&&fresh(i.researchTerms?.checked,Date.now(),15*60000)))return;
    const evidence={};const market=await liveResearchMarket(limited,Date.now,undefined,8,evidence),t=Date.now();claim.marketEvidence=evidence;
    items=old.items.map(i=>wanted.includes(i.isin)?researchValue(i.isin,i.researchTerms,market,t):i);
  }
  const state=items.some(i=>i.state==='intrinsic-only')?'modeled':'no-eligible-model';
  await update(locked,JSON.stringify({...claim,termSnapshotVersion:1,items,state,recordedAt:new Date().toISOString()}),state);
}

// Revisit remaining identities when issuers publish their daily terms later.
export async function completePartial(db,row,old,at,read,observe=observeMembers,market=()=>liveResearchMarket(limited,Date.now,undefined,8)){
  if(old?.state!=='modeled'||old.scope!=='handset-membership-model-only'||old.realOrders!==false||old.executable!==false||
    clock(old.listReferenceAt)!==clock(row.uploaded)||!Array.isArray(old.items)||old.items.length>12||
    !old.items.every(i=>listId(i.isin))||new Set(old.items.map(i=>i.isin)).size!==old.items.length)return;
  const pending=old.items.filter(i=>i.state==='missing-current-gold-or-fx'&&fresh(i.researchTerms?.checked,at,15*60000));
  const justMarket=pending.length>0&&(old.lateMarketAt||0)<(old.lateCheckAt||0);
  const wanted=justMarket?pending.map(i=>i.isin):old.items.filter(i=>['issuer-terms-unconfirmed','missing-current-gold-or-fx'].includes(i.state)).map(i=>i.isin);
  if(!wanted.length||at<=(old.lateMarketAt||0)||at<=(old.lateCheckAt||0)||
    (!justMarket&&(!fresh(row.old_at,at,14*3600000)||at-Math.max(row.old_at,old.lateCheckAt||0)<3600000||(old.lateChecks||0)>=12)))return;
  const src=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
  if(src?.digest!==row.digest)return;
  const ids=await memberIds(src,Date.now());
  if(ids.length!==old.items.length||!old.items.every(i=>ids.includes(i.isin)))return;
  const claim=justMarket?{...old,lateMarketAt:at}:{...old,lateCheckAt:at,lateChecks:(old.lateChecks||0)+1};
  const cas=(a,b)=>db.prepare("UPDATE bob_classic_morning_research_v1 SET payload=? WHERE id=1 AND day=? AND batch=? AND at=? AND state='modeled' AND payload=? AND (SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1)=?")
    .bind(b,row.old_day,row.batch,row.old_at,a,row.digest).run();
  const locked=JSON.stringify(claim);if((await cas(row.old_payload,locked)).meta?.changes!==1)return;
  let result;
  if(justMarket){const m=await market(),t=Date.now();result=pending.map(i=>researchValue(i.isin,i.researchTerms,m,t));}
  else {const r=await observe(src,liveResearchMarket,limited,Date.now(),Date.now,read,wanted);
    if(r.scope!=='handset-membership-model-only'||r.realOrders!==false||r.executable!==false||clock(r.listReferenceAt)!==clock(row.uploaded))return;
    result=r.items;}
  const items=old.items.map(i=>wanted.includes(i.isin)?result.find(j=>j.isin===i.isin)??i:i);
  await cas(locked,JSON.stringify({...claim,items,lateCompletedAt:Date.now()}));
}

// A genuinely newer owner upload must not inherit a previous list's prices
// or be starved by its exhausted automatic retry budget.
export async function newOwnerBatch(db,row,at,read,observe=observeMembers){
  const before=JSON.parse(row.old_payload||'null'),last=before?.ownerRefresh;
  const u=clock(row.uploaded),prev=clock(before?.listReferenceAt);
  if(!before||before.realOrders!==false||before.executable!==false||row.batch===row.old_batch||
     !Number.isFinite(prev)||!(u>prev)||day.format(u)!==row.old_day||row.daily!==3||
     (last?.count||0)>=3||at-Math.max(row.old_at,last?.at||0)<1800000)return;
  const src=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1').first();
  if(src?.digest!==row.digest||!(await memberIds(src,Date.now())).length)return;
  const stamp={count:(last?.count||0)+1,digest:row.digest,at},locked=JSON.stringify({...before,ownerRefresh:stamp});
  const guard=' WHERE id=1 AND day=? AND batch=? AND at=? AND payload=? AND (SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1)=?';
  const bind=[row.old_day,row.old_batch,row.old_at];
  if((await db.prepare('UPDATE bob_classic_morning_research_v1 SET payload=?'+guard).bind(locked,...bind,row.old_payload,row.digest).run()).meta?.changes!==1)return;
  const r=await observe(src,liveResearchMarket,limited,Date.now(),Date.now,read);
  if(r.scope!=='handset-membership-model-only'||r.realOrders!==false||r.executable!==false||clock(r.listReferenceAt)!==u||
     !['modeled','no-eligible-model'].includes(r.state)||!r.items?.length)return;
  const payload=JSON.stringify({...r,ownerRefresh:stamp,recordedAt:new Date().toISOString()});
  await db.prepare('UPDATE bob_classic_morning_research_v1 SET batch=?,at=?,attempts=1,state=?,payload=?'+guard)
    .bind(row.batch,at,r.state,payload,...bind,locked,row.digest).run();
}

// Existing minute trigger; one latest private snapshot, no financial writes.
// Two natural attempts per morning run, at most three per day across batches.
export async function morningValuation(env,at,read=null){
  if(env.CLASSIC_MORNING_RESEARCH!=='1'||!Number.isSafeInteger(at)||at%300000!==0||!fresh(at,Date.now(),60000))return;
  const localDay=day.format(at),hr=t=>Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',hour:'numeric',hourCycle:'h23'}).format(t));
  if(hr(at)<8||hr(at)>=22||[0,6].includes(new Date(at).getUTCDay())||['2026-12-24','2026-12-25','2026-12-31','2027-01-01'].includes(localDay))return;
  const db=env.DB.withSession('first-primary');
  const row=await db.prepare(`SELECT r.digest,json_extract(r.payload,'$.originalList.batchId') batch,
    json_extract(r.payload,'$.originalList.uploadedAt') uploaded,json_extract(r.payload,'$.receivedAt') received,
    s.batch old_batch,s.day old_day,s.at old_at,s.attempts attempts,s.daily daily,s.state old_state, s.payload old_payload
    FROM (SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1) r
    LEFT JOIN bob_classic_morning_research_v1 s ON s.id=1`).first();
  const u=clock(row?.uploaded),received=clock(row?.received),batch=row?.batch;
  if(!/^[a-f0-9]{32}$/.test(batch)||!fresh(u,at,14*3600000)||day.format(u)!==localDay||hr(u)<8||
    !fresh(received,at,14*3600000)||at-received<90000||received<u)return;
  const same=row.old_batch===batch&&row.old_day===localDay;
  if(!same&&row.old_day===localDay&&row.daily===3){await newOwnerBatch(db,row,at,read);return}
  if(same&&row.old_state==='modeled'){
    await completePartial(db,row,JSON.parse(row.old_payload||'null'),at,read);return;
  }
  // Two ordinary checks. Only a verified contract with missing market clocks
  // can consume the unused third DAILY attempt. Never reset counters.
  const recovery=same&&row.attempts===2&&row.daily===2&&row.old_state==='no-eligible-model'&&
    JSON.parse(row.old_payload||'null')?.items?.some(x=>x.state==='missing-current-gold-or-fx')===true;
  if(same&&row.daily>=3&&row.old_state==='no-eligible-model'){
    await finishMarket(db,row,JSON.parse(row.old_payload||'null'),at,read);return;
  }
  if((row.old_day===localDay&&row.daily>=3)||(same&&(row.old_state==='modeled'||(!recovery&&row.attempts>=2)||at-row.old_at<(recovery?300000:900000))))return;
  const old=row.old_at??-1;
  const held=await db.prepare(`INSERT INTO bob_classic_morning_research_v1(id,day,batch,at,attempts,daily,state,payload)
    VALUES(1,?,?,?,?,?,'checking',NULL) ON CONFLICT(id) DO UPDATE SET day=excluded.day,batch=excluded.batch,
    at=excluded.at,attempts=excluded.attempts,daily=excluded.daily,state='checking',payload=NULL
    WHERE bob_classic_morning_research_v1.at=? AND excluded.at>bob_classic_morning_research_v1.at`)
    .bind(localDay,batch,at,same?Math.min(2,row.attempts+1):1,row.old_day===localDay?row.daily+1:1,old).run();
  if(held.meta?.changes!==1)return;
  const source=await db.prepare('SELECT digest,payload FROM bob_handset_runs_v1 WHERE digest=?').bind(row.digest).first();
  const value=await observeMembers(source,liveResearchMarket,limited,Date.now(),Date.now,read);
  await db.prepare('UPDATE bob_classic_morning_research_v1 SET state=?,payload=? WHERE id=1 AND day=? AND batch=? AND at=?')
    .bind(value.state,JSON.stringify({...value,marketClockRetry:recovery===true,recordedAt:new Date().toISOString()}),localDay,batch,at).run();
}
