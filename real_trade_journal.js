(function(){
 const storage='bobRealTradeJournalQueueV1';let queue=[],busy=false;let preparing=false;
 try{queue=JSON.parse(localStorage.getItem(storage)||'[]');if(!Array.isArray(queue))queue=[];}catch(e){}
 const el=id=>document.getElementById(id),time=x=>new Date(x).toLocaleString('de-CH',{timeZone:'Europe/Zurich'});
 function status(text){if(el('realTradeStatus'))el('realTradeStatus').textContent=text;}
 async function request(action,payload){const r=await fetch('/api/real-trades/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout(15000)});if(!r.ok)throw Error('Server antwortet mit '+r.status);return r.json();}
 async function flush(){if(busy||!queue.length)return;busy=true;try{while(queue.length){await request('write',queue[0]);queue.shift();localStorage.setItem(storage,JSON.stringify(queue));}status('Echter Trade: Protokoll mit Server synchronisiert.');}catch(e){status('Protokoll noch nicht synchronisiert: '+e.message+'. Lokale Einträge warten auf erneuten Versuch; Hintergrundaufzeichnung erst nach Serverbestätigung.');}finally{busy=false;}}
 function capture(trade,extra){if(!trade?.tradeId||trade.test)return;const data=JSON.parse(JSON.stringify({trade,timeframe:'15m',event:extra||null}));const last=queue.at(-1);if(JSON.stringify(last)===JSON.stringify(data))return;queue.push(data);try{localStorage.setItem(storage,JSON.stringify(queue));}catch(e){status('Lokale Sicherung fehlgeschlagen; Server-Synchronisierung wird versucht.');}flush();}
 function details(title,value){const d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=title;p.textContent=JSON.stringify(value,null,2);p.style.cssText='white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px';d.append(s,p);return d;}
 const exitSamples=new Map();
 const ruleLabels={'hold-to-last-observation':'Bis letzte Beobachtung halten','positive-peak-break-even':'Einstand nach positivem Höchststand','giveback-50pct-of-observed-positive-peak':'Rückgangsschwelle 50 % des Spitzengewinns','giveback-25pct-of-observed-positive-peak':'Rückgangsschwelle 25 % des Spitzengewinns'};
 const moneyCHF=x=>Number.isFinite(x)?x.toFixed(2)+' CHF':'nicht belegt';
 function compareExitSamples(samples){
  const labels=Object.keys(ruleLabels),totals=new Map(labels.map(k=>[k,0]));let cases=0;
  for(const r of samples){
   if(r?.rankingStatus!=='bounded-observed-marks-only'||r.winnerConfirmed!==false||!Array.isArray(r.observedRanking)||r.observedRanking.length!==labels.length)continue;
   const byRule=new Map(r.observedRanking.map(x=>[x.rule,x]));
   if(byRule.size!==labels.length||!labels.every(k=>Number.isFinite(byRule.get(k)?.markBeforeSaleCostsCHF)&&byRule.get(k)?.executionVerified===false))continue;
   const values=labels.map(k=>totals.get(k)+byRule.get(k).markBeforeSaleCostsCHF);
   if(!values.every(Number.isFinite))continue;
   labels.forEach((k,i)=>totals.set(k,values[i]));cases++;
  }
  if(cases<2)return {cases,rows:[],winnerConfirmed:false};
  const rows=labels.map(rule=>({rule,totalMarkCHF:totals.get(rule)})).sort((a,b)=>b.totalMarkCHF-a.totalMarkCHF||a.rule.localeCompare(b.rule));
  return {cases,rows,winnerConfirmed:false};
 }
 // Additional statistics stay in the browser and use the same paired
 // already-loaded original observations. No selection/tuning or extra query.
 function pairedExitStats(samples){
  const labels=Object.keys(ruleLabels),pairs=new Map(labels.map(k=>[k,[]]));
  for(const r of samples){
   if(r?.rankingStatus!=='bounded-observed-marks-only'||r.winnerConfirmed!==false||!Array.isArray(r.observedRanking)||r.observedRanking.length!==labels.length)continue;
   const by=new Map(r.observedRanking.map(x=>[x.rule,x]));
   if(by.size!==labels.length||!labels.every(k=>Number.isFinite(by.get(k)?.markBeforeSaleCostsCHF)&&by.get(k)?.executionVerified===false))continue;
   const hold=by.get(labels[0]).markBeforeSaleCostsCHF;
   const delta=labels.map(k=>by.get(k).markBeforeSaleCostsCHF-hold);
   if(delta.every(Number.isFinite))labels.forEach((k,i)=>pairs.get(k).push(delta[i]));
  }
  const n=pairs.get(labels[0]).length;
  if(n<5)return {cases:n,rows:[],status:'insufficient-sample',ruleChanged:false};
  const rows=labels.slice(1).map(rule=>{
   const values=pairs.get(rule).sort((a,b)=>a-b),mid=Math.floor(n/2);
   const median=n%2?values[mid]:values[mid-1]/2+values[mid]/2;
   return {rule,medianDeltaCHF:median,better:values.filter(x=>x>.005).length,
    worse:values.filter(x=>x<-.005).length,tied:values.filter(x=>Math.abs(x)<=.005).length,
    minDeltaCHF:values[0],maxDeltaCHF:values[n-1]};
  });
  return {cases:n,rows,status:'descriptive-paired-only',ruleChanged:false};
 }
 // Fee scenario: known purchase liability already includes acquisition fees.
 // Future fees are not supplied by this function, and are never assumed zero.
 function feeScenario(c,fee){
  if(c?.status!=='estimated-before-sale-costs'||c.fxOriginalClockVerified!==true||
     !Number.isFinite(c.beforeSaleCostsCHF)||!Number.isFinite(fee)||fee<0)return null;
  const value=c.beforeSaleCostsCHF-fee;
  return Number.isFinite(value)?value:null;
 }
 function feeBreakEven(c,fee){
  if(feeScenario(c,fee)===null||!Number.isFinite(c.acquisitionTotalCHF)||c.acquisitionTotalCHF<=0||
     !Number.isFinite(c.breakEvenBeforeSaleCostsProduct)||c.breakEvenBeforeSaleCostsProduct<=0)return null;
  const value=c.breakEvenBeforeSaleCostsProduct*(1+fee/c.acquisitionTotalCHF);
  return Number.isFinite(value)?value:null;
 }
 function workflowMinutes(quoteAt){
  if(!Number.isFinite(quoteAt)||quoteAt<=0)return null;
  try{
   const parts=Object.fromEntries(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(new Date(quoteAt)).map(p=>[p.type,p.value]));
   const m=Number(parts.hour)*60+Number(parts.minute);
   return ['Mon','Tue','Wed','Thu','Fri'].includes(parts.weekday)&&Number.isFinite(m)&&m>=480&&m<1320?1320-m:null;
  }catch(_){return null;}
 }
 function localReceiptKey(d){
  const kind=d?.eventKind,id=d?.tradeId,at=d?.generatedAt;
  if(d?.kind!=='trade'||d.test===true||typeof id!=='string'||!id||id.length>100||!Number.isSafeInteger(at)||at<=0||!['product-giveback','profit-protection','trailing-stop','profit-weak','product-profit-gap','intraday-end','data-unavailable','stop-hit','stop-near','ko-risk-critical','ko-risk-warning','ko-hit','reversal','risk-exit','personal-risk'].includes(kind))return null;
  return JSON.stringify([id,at,kind]);
 }
 function receiptLine(message,records,outcome){
  const key=localReceiptKey(message?.data);
  if(!key)return null;
  const record=Array.isArray(records)?records.find(r=>r?.key===key):null;
  const now=Date.now();
  if(record&&Number.isSafeInteger(record.at)&&record.at<=now&&record.at>=message.data.generatedAt&&now-record.at<=7*86400000){
   if(record.state==='clicked')return 'Dieses Gerät: Benachrichtigung angeklickt oder bestätigt · '+time(record.at)+'. Keine Handelsbestätigung.';
   if(record.state==='show-resolved')return 'Dieses Gerät: Browser-Anzeigeaufruf erfolgreich · '+time(record.at)+'. Sichtbarkeit am Android-Bildschirm nicht unabhängig bestätigt.';
  }
  return outcome==='provider-accepted'?'Push-Dienst: angenommen. Für dieses Gerät keine Anzeigequittung verfügbar; kein Nachweis eines Ausfalls.':'Gerätequittung nicht belegt; Versandstatus separat prüfen.';
 }
 async function readLocalReceipts(){
  try{const cache=await caches.open('bob-push-settings'),response=await cache.match('/__bob_local_trade_receipts_v2__');const rows=response?await response.json():[];return Array.isArray(rows)?rows.slice(-32):[];}catch(_){return [];}
 }
 function netFeePanel(t){
  const c=t.acquisitionEvidence;if(c?.status!=='estimated-before-sale-costs'||c.fxOriginalClockVerified!==true||!Number.isFinite(c.beforeSaleCostsCHF))return null;
  const box=document.createElement('details'),title=document.createElement('summary');title.textContent='Verkaufskosten-Szenario (freiwillig, nur dieses Gerät)';box.append(title);
  const label=document.createElement('label'),input=document.createElement('input'),out=document.createElement('p');
  label.textContent='Dokumentierter oder angenommener gesamter Verkaufsaufwand CHF';input.type='number';input.min='0';input.step='0.01';input.placeholder='Unbekannt';label.append(input);box.append(label,out);
  const update=()=>{const value=input.value.trim()===''?null:feeScenario(c,Number(input.value));
   const threshold=value===null?null:feeBreakEven(c,Number(input.value));out.textContent=value===null?'Zukünftige Verkaufskosten unbekannt; kein Nettogewinn bestätigt.':'Bedingter Wert vor Ausführung: '+moneyCHF(value)+(threshold===null?'':' · rechnerischer Geldkurs zur Kostendeckung '+threshold.toFixed(4)+' '+(t.snapshot?.product?.currency||'Produktwährung'))+' · kein bestätigter Nettogewinn, keine Order.';};
  input.addEventListener('input',update);update();return box;
 }
 // Gewinnschutz V3: local advisory only. No new provider, journal, push or
 // broker requests, timers, trade mutations, or automatic model deployment.
 const gainV3=(()=>{
  const version='gain-protection-v3',sources=new Set(['biquote · XAU/USD Broker/MT5','XAUS · datierte XAU/USD-Historie']);
  const finite=Number.isFinite,positive=x=>finite(x)&&x>0,nonnegative=x=>finite(x)&&x>=0;
  const fresh=(at,now,limit)=>positive(at)&&finite(now)&&now>=at&&now-at<=limit;
  const clock=x=>typeof x==='string'&&/(?:Z|[+-]\d\d:\d\d)$/.test(x)?Date.parse(x):null;
  const identity=s=>{const p=s?.product;return s?.tradeId&&p?.simpleSpotTurbo===true&&p.referenceConfirmed===true&&p.direction===s.dir&&['LONG','SHORT'].includes(s.dir)&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(p.isin||'')&&['EUR','CHF'].includes(p.currency)&&positive(p.entry)&&Number.isSafeInteger(p.quantity)&&p.quantity>0?[p.isin,p.direction,p.currency,p.entry,p.quantity]:null;};
  const med=a=>{const xs=[...a].sort((x,y)=>x-y),i=Math.floor(xs.length/2);return xs.length?(xs.length%2?xs[i]:(xs[i-1]+xs[i])/2):null;};
  const mean=a=>a.reduce((x,y)=>x+y,0)/a.length;
  function frame(raw,step,count,now){
   if(!Array.isArray(raw))return null;
   const tail=raw.slice(-count-4);
   if(tail.some(b=>b?.isOpen===false&&positive(b.openTime)&&b.openTime+step>now))return null;
   const bars=tail.filter(b=>b?.isOpen===false).slice(-count);
   if(bars.length!==count||!fresh(bars.at(-1).openTime+step,now,step))return null;
   const source=bars[0].source;
   if(!sources.has(source)||bars.some((b,i)=>b.source!==source||b.instrument!=='XAU/USD'||b.estimated===true||b.providerIsOpen===true||b.derivedFrom!=null||!positive(b.openTime)||b.openTime%step||!['open','high','low','close'].every(k=>positive(b[k]))||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)||(i>0&&b.openTime-bars[i-1].openTime!==step)))return null;
   return {bars,source,at:bars.at(-1).openTime+step};
  }
  const ranges=bars=>bars.slice(1).map((b,i)=>Math.max(b.high-b.low,Math.abs(b.high-bars[i].close),Math.abs(b.low-bars[i].close)));
  const ema=(a,n)=>{let v=a[0];return a.map(x=>(v+=(x-v)*2/(n+1)));};
  function indicators(bars){
   const c=bars.map(b=>b.close),e20=ema(c,20),e50=ema(c,50),e12=ema(c,12),e26=ema(c,26),macd=e12.map((x,i)=>x-e26[i]),signal=ema(macd,9);
   const hist=macd.map((x,i)=>x-signal[i]);const r=ranges(bars),up=[],down=[];
   for(let i=1;i<bars.length;i++){const h=bars[i].high-bars[i-1].high,l=bars[i-1].low-bars[i].low;up.push(h>l&&h>0?h:0);down.push(l>h&&l>0?l:0);}
   // Wilder smoothing. With zero directional movement, DX is zero.
   let tr=0,p=0,m=0;const dx=[];
   for(let i=0;i<r.length;i++){if(i<14){tr+=r[i];p+=up[i];m+=down[i];if(i<13)continue;}else{tr=tr-tr/14+r[i];p=p-p/14+up[i];m=m-m/14+down[i];}
    dx.push(tr>0&&p+m>0?100*Math.abs(p-m)/(p+m):0);}
   let adx=mean(dx.slice(0,14)),older=null;
   for(let i=14;i<dx.length;i++){if(i===dx.length-3)older=adx;adx=(adx*13+dx[i])/14;}
   return {emaSpread:e20.at(-1)-e50.at(-1),hist:hist.at(-1),previousHist:hist.at(-4),adx,olderAdx:older};
  }
  function fibonacci(bars,sign,price){
   // Two candles on either side confirm a pivot. The level is frozen to
   // the latest confirmed directional pair, not moved by the current tick.
   const pivots=[];
   for(let i=2;i<bars.length-2;i++){const b=bars[i],around=bars.slice(i-2,i+3).filter((_,j)=>j!==2);
    if(around.every(x=>x.high<b.high))pivots.push({i,kind:'high',price:b.high});
    if(around.every(x=>x.low>b.low))pivots.push({i,kind:'low',price:b.low});}
   const endKind=sign===1?'high':'low',end=pivots.filter(x=>x.kind===endKind).at(-1);
   const start=end&&pivots.filter(x=>x.kind!==endKind&&x.i<end.i).at(-1);
   if(!start||!end)return null;const span=sign*(end.price-start.price);
   if(!positive(span)||span<mean(ranges(bars))*0.5)return null;
   const retrace=sign*(end.price-price)/span;
   return {retrace,levels:[.382,.5,.618].map(x=>end.price-sign*x*span),warning:retrace>=.382,broken:retrace>=1};
  }
  function technical(s,bundle,now){
   const out={status:'insufficient-original-market-data'};
   const ident=identity(s),spot=bundle?.spots,at=finite(spot?.spot_price_as_of)?spot.spot_price_as_of:clock(spot?.spot_price_as_of),price=spot?.xaus;
   if(!ident||spot?.is_genuine_xauusd_spot!==true||spot.spot_error||!positive(price)||!fresh(at,now,60000))return out;
   const sign=s.dir==='LONG'?1:-1,rows=bundle?.history?.bars_by_tf;
   const one=frame(rows?.['1m'],60000,7,now),five=frame(rows?.['5m'],300000,100,now);
   const shortFive=frame(rows?.['5m'],300000,24,now),fifteen=frame(rows?.['15m'],900000,3,now);
   const current={...out,price,at,ko:null,momentum:null,trend:null,fib:null,accel:null};
   const p=s.product;
   // Stored product terms (may change); never infer an issuer KO or a fill.
   if(positive(p.ko)&&positive(p.goldReference)&&sign*(p.goldReference-p.ko)>0&&finite(clock(p.referenceAt))){
    const distance=sign*(price-p.ko),prior=one&&one.at<=at?sign*(one.bars.at(-3).close-p.ko):null;
    const width=shortFive&&shortFive.at<=at?mean(ranges(shortFive.bars)):null;
    current.ko={distance,pct:100*distance/price,contractAt:clock(p.referenceAt),shrinking:finite(prior)&&distance<prior,
     status:distance<=0?'stored-barrier-crossed':distance<=Math.max(price*.015,positive(width)?1.5*width:0)?'critical':distance<=Math.max(price*.02,positive(width)?2*width:0)?'warning':'above-reference-buffer'};
   }
   if(one&&one.at<=at){
    const c=one.bars.map(b=>b.close),width=mean(ranges(one.bars)),prev=sign*(c[3]-c[0])/3,last=sign*(c[6]-c[3])/3;
    if(positive(width)){current.momentum={previous:prev,current:last,weakening:prev>0&&last<prev-width*.15,opposing:last<0,at:one.at};
     current.accel={delta:last-prev,against:last<0&&last-prev<-.25*width,at:one.at};}
   }
   if(shortFive&&shortFive.at<=at)current.fib=fibonacci(shortFive.bars,sign,price);
   if(five&&fifteen&&one&&five.source===fifteen.source&&five.source===one.source&&Math.max(five.at,fifteen.at,one.at)<=at){
    const i=indicators(five.bars),c=fifteen.bars.map(b=>b.close),structure=sign*(c[2]-c[1])<0&&sign*(c[1]-c[0])<0;
    current.trend={...i,opposing:sign*i.emaSpread<0&&sign*i.hist<0&&structure,
      weakening:sign*i.hist<sign*i.previousHist&&i.olderAdx!==null&&i.adx<i.olderAdx,structure,at:five.at};
   }
   current.status=current.momentum&&current.trend&&current.fib?'original-market-context':'partial-original-market-context';
   return current;
  }
  function quote(t,now){
   const ident=identity(t?.snapshot),q=t?.observedProductProtection;
   if(!ident||t.active!==true||t.snapshot.active!==true||t.snapshot.test===true||t.id!==t.snapshot.tradeId||!q||q.brokerVerified!==false||typeof q.source!=='string'||!q.source||!fresh(q.dataAt,now,90000)||!positive(q.bid)||!positive(q.ask)||q.ask<q.bid)return null;
   // Existing endpoint binds source/ISIN/quantity; verify gross arithmetic too.
   if(!finite(q.profitGross)||Math.abs(q.profitGross-(q.bid-ident[3])*ident[4])>1e-6*Math.max(1,Math.abs(q.profitGross)))return null;
   return {key:JSON.stringify([t.id,...ident,q.source]),at:q.dataAt,bid:q.bid,ask:q.ask,entry:ident[3],quantity:ident[4]};
  }
  function protect(previous,q){
   if(!q)return {status:'no-current-quote',state:previous||null};
   let old=previous?.key===q.key?previous:null;
   const last=old?.points.at(-1);
   if(last&&q.at<last.at)return {status:'out-of-order',state:old};
   if(last&&q.at===last.at&&(q.bid!==last.bid||q.ask!==last.ask))return {status:'conflicting-quote',state:{...old,conflictAt:q.at}};
   if(old?.conflictAt===q.at)return {status:'conflicting-quote',state:old};
   if(last&&(q.at-last.at>180000||old.conflictAt))old=null;
   const points=old?.points||[],distinct=!points.length||q.at>points.at(-1).at;
   const series=distinct?[...points,{at:q.at,bid:q.bid,ask:q.ask}].slice(-8):points;
   const peak=Math.max(q.bid,old?.peak??q.bid),priorSpreads=series.slice(0,-1).map(x=>x.ask-x.bid),spread=q.ask-q.bid,normal=med(priorSpreads);
   const spreadWarning=priorSpreads.length>=3&&spread>Math.max(normal*2,q.bid*.002);
   const width=series.length>=3?Math.max(spread*2,med(series.slice(1).map((x,i)=>Math.abs(x.bid-series[i].bid)))*1.5,q.bid*.001):null;
   let stop=old?.stop??null,ladder=old?.ladder??null,stage=old?.stage??0,hit=old?.hit===true;
   if(stop!==null&&q.bid<=stop)hit=true;
   if(ladder!==null&&q.bid<=ladder)hit=true;
   if(positive(width)&&distinct&&!hit&&!spreadWarning){
    const gain=peak-q.entry,ratio=gain/width,trial=ratio>=6?3:ratio>=4?2:ratio>=2?1:0;
    stage=Math.max(stage,trial);
    if(stage>0){const keep=[0,.25,.5,.65][stage],candidate=Math.min(q.entry+gain*keep,q.bid-width*.5),trail=Math.min(peak-width,q.bid-width*.5);
     if(candidate>q.entry)ladder=Math.max(ladder??0,candidate);
     if(trail>q.entry)stop=Math.max(stop??0,trail);}
   }
   return {status:hit?'observed-model-level-crossed':positive(width)?'observed-model-only':'collecting-distinct-original-quotes',
    state:{key:q.key,points:series,peak,stop,ladder,stage,hit,conflictAt:null},spread,normal,spreadWarning,width};
  }
  function stopCheck(t,e,now,plan){
   const ident=identity(t?.snapshot),q=quote(t,now),current=t?.cachedStopReview;
   const validCurrent=q&&current?.productQuoteAt===q.at;
   const validHistory=!!(e?.kind==='observation'&&e.payload?.planAfter?.tradeId===t?.id&&JSON.stringify(identity(e.payload.planAfter))===JSON.stringify(ident)&&fresh(clock(e.at),now,90000));
   const v=validCurrent?current:validHistory?e.payload.cachedStopReview:null;
   if(!ident||v?.status!=='cached-unverified-stop-comparison'||v.brokerVerified!==false||
    v.activeStopVerified!==false||v.currency!==ident[2]||!positive(v.cachedStop)||!positive(v.modelStop)||!fresh(v.retrievedAt,now,21600000))return null;
   if(plan?.available===true&&plan.currency===ident[2]&&positive(plan.stop))return {cached:v.cachedStop,model:plan.stop,difference:v.cachedStop-plan.stop,retrievedAt:v.retrievedAt,live:false};
   return {cached:v.cachedStop,model:v.modelStop,difference:v.cachedStop-v.modelStop,retrievedAt:v.retrievedAt,live:false};
  }
  function health(t,now,readAt,online,permission,receipts){
   const q=quote(t,now),connected=finite(t?.pushDevices)&&t.pushDevices>0;
   const records=Array.isArray(receipts)?receipts:[];
   const last=records.filter(x=>{try{const k=JSON.parse(x.key);return Array.isArray(k)&&k[0]===t?.id&&fresh(k[1],now,7*86400000)&&fresh(x.at,now,7*86400000)&&x.at>=k[1]&&['clicked','show-resolved'].includes(x.state);}catch(_){return false;}}).sort((a,b)=>b.at-a.at)[0];
   return {data:online!==false&&fresh(readAt,now,90000)&&!!q,online:online!==false,connected,permission:permission||'unknown',receipt:last||null};
  }
  function historyPage(previous,r,before){
   const cache=before?previous:{events:[],review:r.evaluation?.protectionReplay,expected:null,count:0};
   if(!cache||before&&(cache.complete||cache.expected!==before)||!Array.isArray(r.events)||cache.count+r.events.length>2000)return null;
   const selected=r.events.filter(x=>x.kind==='observation').map(e=>({kind:e.kind,seq:e.seq,at:e.at,payload:{productProfitEvidence:e.payload?.productProfitEvidence,acquisitionEvidence:e.payload?.acquisitionEvidence}}));
   return {...cache,events:[...cache.events,...selected],count:cache.count+r.events.length,expected:r.more?r.nextBefore:null,complete:r.more===false};
  }
  function replayPoints(t,events,review,more){
   const s=t?.snapshot,ident=identity(s);
   // Full already-loaded pages only; the existing V2 replay independently
   // rejects excluded data, gaps and missing FX. Never add a journal request.
   if(!ident||t.active!==false||s.active!==false||more||review?.rankingStatus!=='bounded-observed-marks-only'||!Array.isArray(events)||events.length>2000||
      JSON.stringify(s.purchaseIdentity)!==JSON.stringify(ident))return null;
   const seen=new Map(),rows=events.filter(e=>e.kind==='observation').slice().sort((a,b)=>a.seq-b.seq);
   for(const e of rows){const q=e.payload?.productProfitEvidence,a=e.payload?.acquisitionEvidence,at=clock(e.at);
    if(!q||!a||q.status!=='observed-gross-only'||q.brokerVerified!==false||q.tradeId!==t.id||JSON.stringify(q.identity)!==JSON.stringify(ident)||
      JSON.stringify(a.series)!==JSON.stringify([...ident,s.purchase?.totalCHF,s.purchase?.feesCHF,q.source])||a.status!=='estimated-before-sale-costs'||a.fxOriginalClockVerified!==true||
      a.quoteAt!==q.dataAt||!fresh(q.dataAt,at,90000)||!positive(q.bid)||!positive(q.ask)||q.ask<q.bid||!finite(a.beforeSaleCostsCHF)||!q.source)return null;
    const old=seen.get(q.dataAt);
    if(old){if(old.bid!==q.bid||old.ask!==q.ask||old.source!==q.source)return null;continue;}
    seen.set(q.dataAt,{at:q.dataAt,bid:q.bid,ask:q.ask,source:q.source,mark:a.beforeSaleCostsCHF});}
   const points=[...seen.values()].sort((a,b)=>a.at-b.at);
   if(points.length<3||points.length!==review.observations||points.some((p,i)=>i&&(p.source!==points[0].source||p.at-points[i-1].at>180000)))return null;
   const start=clock(s.purchase?.at),end=clock(s.settlement?.soldAt)||clock(s.closedAt)||(finite(s.closedAt)?s.closedAt:null);
   if(!positive(start)||!positive(end)||end<=start||points[0].at<start||points.at(-1).at>end)return null;
   return {points,quantity:ident[4],entry:ident[3],start,end};
  }
  function partial(replay,fee){
   if(!replay||!nonnegative(fee)||replay.quantity<2)return null;
   const {points,quantity}=replay,last=points.at(-1),units=Math.floor(quantity/2),first=points.slice(0,-1).find(p=>p.mark*units/quantity>fee);
   if(!first)return {status:'no-observed-trigger'};
   const f=units/quantity,hold=last.mark-fee,split=f*first.mark+(1-f)*last.mark-2*fee;
   return finite(hold)&&finite(split)?{status:'observed-marks-fee-scenario',units,firstAt:first.at,lastAt:last.at,hold,split,delta:split-hold}:null;
  }
  function replayLadder(replay){
   if(!replay)return null;
   let state=null,exit=null;
   for(const p of replay.points){const result=protect(state,{...p,key:p.source,entry:replay.entry,quantity:replay.quantity});state=result.state;if(state?.hit){exit=p;break;}}
   const last=replay.points.at(-1),later=exit?replay.points.filter(p=>p.at>exit.at).map(p=>p.mark):[];
   return {rule:'local-v3-combined-ladder-trail',delta:(exit||last).mark-last.mark,exitAt:exit?.at??null,possibleMissedUpside:later.length?Math.max(0,Math.max(...later)-exit.mark):null,possibleAvoidedDrawdown:later.length?Math.max(0,exit.mark-Math.min(...later)):null,observations:replay.points.length,start:replay.start,end:replay.end};
  }
  function learning(cases){
   const ordered=[...cases].filter(x=>finite(x?.delta)&&positive(x.start)&&positive(x.end)&&x.end>x.start).sort((a,b)=>a.start-b.start);
   // Non-overlapping, chronological trade cases only. No rule changes and no
   // retrospective choice of the better subgroup or executable returns.
   const valid=[];for(const x of ordered)if(!valid.length||x.start>valid.at(-1).end)valid.push(x);
   if(valid.length<10)return {cases:valid.length,status:'insufficient-chronological-cases',ruleChanged:false};
   const k=Math.floor(valid.length/2),summary=v=>({n:v.length,median:med(v.map(x=>x.delta)),positive:v.filter(x=>x.delta>.005).length,negative:v.filter(x=>x.delta<-.005).length});
   return {cases:valid.length,status:'chronological-shadow-only',earlier:summary(valid.slice(0,k)),later:summary(valid.slice(k)),ruleChanged:false};
  }
  return {version,identity,frame,technical,quote,protect,stopCheck,health,historyPage,replayPoints,partial,replayLadder,learning};
 })();
 const gainV3States=new Map(),gainV3StopHistory=new Map(),gainV3Cases=new Map(),gainV3Pages=new Map();
 let gainV3Receipts=[];
 const v3number=x=>Number.isFinite(x)?x.toFixed(4):'nicht belegt';
 function gainV3Lines(t,bundle,now,readAt,online,permission,plan){
  const h=gainV3.health(t,now,readAt,online,permission,gainV3Receipts);
  const tech=h.data?gainV3.technical(t.snapshot,bundle,now):{};
  const q=h.data?gainV3.quote(t,now):null,p=gainV3.protect(gainV3States.get(t.id),q);
  if(p.state)gainV3States.set(t.id,p.state);
  while(gainV3States.size>8)gainV3States.delete(gainV3States.keys().next().value);
  const stop=h.data?gainV3.stopCheck(t,gainV3StopHistory.get(t.id),now,plan):null;
  const model=p.state,modelHit=p.status==='observed-model-level-crossed',red=h.data&&(modelHit||['critical','stored-barrier-crossed'].includes(tech.ko?.status)||tech.trend?.opposing);
  const yellow=h.data&&(tech.momentum?.weakening||tech.accel?.against||tech.fib?.warning||tech.trend?.weakening||tech.ko?.shrinking||tech.ko?.status==='warning'||p.spreadWarning);
  const quality=!h.data||!tech.momentum||!tech.trend||!tech.fib||!tech.ko||p.status!=='observed-model-only'||(model?.points?.length??0)<4||!h.connected||h.permission==='denied';
  const severity=!h.data?'GRAU – Datenabdeckung eingeschränkt':red?'ROT – Modell-Risikohinweis':yellow?'GELB – Beobachtung verschlechtert':quality?'GRAU – Teilnachweise fehlen':'GRÜN – aktuell kein V3-Warnmerkmal; kein Sicherheitsnachweis';
  const text=[
   severity+' · ausschliesslich lokale Modellhinweise; V2-Hintergrundwarnungen unverändert.',
   'Momentum: '+(tech.momentum?(tech.momentum.weakening?'nachlassend':tech.momentum.opposing?'gegen Handelsrichtung':'keine Abschwächung nach diesem Modell'):'Original-1m-Serie fehlt'),
   'Beschleunigung: '+(tech.accel?(tech.accel.against?'zunehmende Gegenbewegung':'keine Modell-Eskalation'):'nicht belegt'),
   'Trend: '+(tech.trend?(tech.trend.opposing?'EMA/MACD/15m-Struktur gegen Position':tech.trend.weakening?'MACD und ADX schwächen sich ab':'keine kombinierte Gegenbewegung'):'100 lückenlose Original-5m-Kerzen und 1m/15m erforderlich'),
   'Fibonacci: '+(tech.fib?'Rücklauf '+(100*tech.fib.retrace).toFixed(1)+' % der bestätigten 5m-Schwungstrecke; 38,2/50/61,8 %: '+tech.fib.levels.map(v3number).join(' / ')+' USD/oz':'Original-Schwung nicht belegt'),
   'KO: '+(tech.ko?v3number(tech.ko.distance)+' USD/oz Abstand zur gespeicherten Barriere ('+tech.ko.pct.toFixed(2)+' %), Stand Produktreferenz '+time(tech.ko.contractAt)+(tech.ko.shrinking?' · Abstand sinkt':'')+'; '+tech.ko.status+'. Aktuelle Vertragsbedingungen nicht bestätigt.':'kein aktueller Vergleich zur gespeicherten KO-Barriere'),
   'Spread: '+(finiteV3(p.spread)?v3number(p.spread)+(p.spreadWarning?' · auffällig gegenüber eigener Kursserie':' · keine bestätigte Liquidität'):'Originalwert fehlt'),
   'Trailing-Modell: '+(q&&p.status==='observed-model-only'&&finiteV3(model?.stop)?v3number(model.stop)+' '+t.snapshot.product.currency:'kein aktueller ungetroffener Modellwert')+(modelHit&&q?' · Modellmarke im Geldkurs beobachtet erreicht, keine Ausführung':''),
   'Gewinntreppe: '+(q&&p.status==='observed-model-only'&&finiteV3(model?.ladder)?'Stufe '+model.stage+' · '+v3number(model.ladder)+' '+t.snapshot.product.currency:'wartet auf ausreichende Original-Kursserie / positive Bruttobewegung')+' · Verkaufsgebühren nicht enthalten.',
   'Broker-Stopp: '+(stop?'letzter zwischengespeicherter Vergleich '+v3number(stop.cached)+' vs. Modell '+v3number(stop.model)+'; Differenz '+v3number(stop.difference)+' · Abruf '+time(stop.retrievedAt)+'; kein aktuell bestätigter Brokerstatus.':'nicht aktuell belegt; vorhandenen Stopp bei DEGIRO selbst prüfen.'),
   'Handy: '+(h.online?'Browser online (kein Servernachweis)':'Browser offline')+' · '+(h.connected?'registriertes Trade-Gerät vorhanden':'Trade-Gerät nicht bestätigt')+' · Browser-Berechtigung '+h.permission+' · '+(h.receipt?'letzte lokale Browserquittung '+time(h.receipt.at)+' ('+h.receipt.state+')':'keine lokale Quittung belegt')+'. Keine native Android-Empfangsbestätigung.'
  ];
  return text;
 }
 const finiteV3=Number.isFinite;
 function renderGainV3(root,trades,plan){
  const section=document.createElement('section'),head=document.createElement('h3');section.id='bobGainProtectionV3';section.className='card';head.textContent='Gewinnschutz V3 · lokale Modellanalyse';section.append(head);
  const active=trades.filter(t=>t.active&&!t.snapshot?.test&&!t.snapshot?.recordOnly),now=Date.now();
  for(const key of gainV3States.keys())if(!active.some(t=>t.id===key))gainV3States.delete(key);
  if(!active.length){const p=document.createElement('p');p.textContent='Wartet auf belegten aktiven Trade. Keine neue Hintergrundüberwachung oder Order.';section.append(p);}
  const online=typeof navigator==='undefined'?undefined:navigator.onLine,permission=typeof Notification==='undefined'?'unbekannt':Notification.permission;
  for(const t of active.slice(0,8)){const d=document.createElement('details'),title=document.createElement('summary');d.open=true;title.textContent=t.snapshot.product?.isin||'Produktidentität offen';d.append(title);
   const current=window.BobTradeSync?.current?.(),lines=gainV3Lines(t,window.liveBundleCache,now,latestReadAt,online,permission,current?.tradeId===t.id?plan:null);
   lines.forEach((line,i)=>{const p=document.createElement('p');p.textContent=line;if(i===0){p.setAttribute('role','status');p.style.fontWeight='600';p.style.color=line.startsWith('ROT')?'#b91c1c':line.startsWith('GELB')?'#a16207':line.startsWith('GRÜN')?'#15803d':'';}d.append(p);});section.append(d);}
  if(active.length>8){const p=document.createElement('p');p.textContent='Lokale V3-Ansicht auf acht Trades begrenzt; weitere Serverüberwachung hier nicht bewertet.';section.append(p);}
  // Prefer the existing Mein Trade view, outside its collapsed purchase form.
  const visible=el('bob-view-trade'),old=el('bobGainProtectionV3');
  if(old&&old!==section)old.remove();
  (visible||root).append(section);
 }
 function v3History(t,r,root,before){
  if(!t)return;
  if(t.active){const e=r.events?.find(e=>e.kind==='observation');if(e)gainV3StopHistory.set(t.id,e);while(gainV3StopHistory.size>8)gainV3StopHistory.delete(gainV3StopHistory.keys().next().value);}
  if(t.active)return;
  // Reuse pages the user has already opened via the existing older-events
  // button; never fetch them on our own. Keep only bounded observation fields.
  const cache=gainV3.historyPage(gainV3Pages.get(t.id),r,before);
  if(cache)gainV3Pages.set(t.id,cache);else gainV3Pages.delete(t.id);
  while(gainV3Pages.size>4)gainV3Pages.delete(gainV3Pages.keys().next().value);
  const replay=cache?.complete?gainV3.replayPoints(t,cache.events,cache.review,false):null,sample=gainV3.replayLadder(replay);
  if(sample)gainV3Cases.set(t.id,sample);else gainV3Cases.delete(t.id);
  while(gainV3Cases.size>100)gainV3Cases.delete(gainV3Cases.keys().next().value);
  const box=document.createElement('details'),title=document.createElement('summary'),note=document.createElement('p');box.setAttribute('data-v3-history','');root.querySelector('[data-v3-history]')?.remove();title.textContent='V3 · Teilgewinn und historischer Schattenvergleich';box.append(title,note);
  note.textContent=sample?'Beobachtete V3-Modellmarke gegenüber letzter Beobachtung: '+moneyCHF(sample.delta)+' Differenz vor Verkaufskosten.'+(sample.exitAt?' Modellmarke erstmals erreicht '+time(sample.exitAt)+'; danach mögliche weitere Aufwärtsbewegung '+moneyCHF(sample.possibleMissedUpside)+', möglicher Rückgang '+moneyCHF(sample.possibleAvoidedDrawdown)+'.':' Keine beobachtete Modellmarke erreicht.')+' Kein hypothetischer Fill.':'Keine vollständige, geeignete Originalserie in den bereits geladenen Seiten (maximal 2’000 Einträge); keine Vergleichszahl.';
  if(replay){const label=document.createElement('label'),input=document.createElement('input'),out=document.createElement('p');label.textContent='Angenommene Kosten je Verkauf (CHF, einschliesslich aller zusätzlichen Kosten)';input.type='number';input.min='0';input.step='.01';input.placeholder='Unbekannt';label.append(input);box.append(label,out);
   const update=()=>{const result=input.value.trim()!==''?gainV3.partial(replay,Number(input.value)):null;
    out.textContent=result?.status==='observed-marks-fee-scenario'?'Beobachtungs-Szenario: '+result.units+' Stück zur ersten beobachteten Marke, deren anteiliger Wert die angenommene Verkaufsgebühr übersteigt, Rest zur letzten Marke. Teilverkauf '+moneyCHF(result.split)+' vs. Halten '+moneyCHF(result.hold)+' · Differenz '+moneyCHF(result.delta)+'. Keine Ausführung, Gebührenannahme.':result?.status==='no-observed-trigger'?'Keine geeignete erste Marke für diese Kostenannahme.':'Stückzahl, Originaldaten oder vollständige Kostenannahme fehlen.';};
   input.addEventListener('input',update);update();}
  const learning=gainV3.learning(gainV3Cases.values()),p=document.createElement('p');
  p.textContent=learning.status==='chronological-shadow-only'?'Zeitgetrennter Schattenvergleich: '+learning.earlier.n+' frühere Fälle Median '+moneyCHF(learning.earlier.median)+'; '+learning.later.n+' spätere Fälle Median '+moneyCHF(learning.later.median)+'. Keine automatische Regeländerung, kein unabhängiger Profitnachweis.':'Mindestens zehn nicht überlappende, bereits geöffnete vollständige Fälle nötig ('+learning.cases+' vorhanden). Keine Regeländerung.';
  box.append(p);root.append(box);
 }
 function reviewProtection(r){
  if(!r)return [];
  const lines=['Ausstiegsvergleich · ausschliesslich beobachtete Referenzwerte, vor unbekannten Verkaufskosten. Keine simulierte oder echte Ausführung.'];
  if(!r.strategyComparisons?.length)return [...lines,'Zu wenige oder lückenhafte Originaldaten; kein historischer Gewinner belegbar.'];
  for(const row of r.strategyComparisons){
   lines.push((ruleLabels[row.rule]||row.rule)+': '+moneyCHF(row.comparisonMarkBeforeSaleCostsCHF)+(row.comparisonBasis==='first-observed-crossing'?' · beobachtete Schwellenüberschreitung':' · letzte Beobachtung, kein Ausstieg')+(Number.isFinite(row.retrospectiveSaleFeeScenarioCHF)?' · nach dokumentierter historischer Verkaufsgebühr als Rückblick-Szenario: '+moneyCHF(row.retrospectiveSaleFeeScenarioCHF):''));
  }
  if(r.observedRanking?.length){const first=r.observedRanking.filter(x=>x.rank===1).map(x=>ruleLabels[x.rule]||x.rule);lines.push('Höchste beobachtete Vergleichsmarke: '+first.join(' / ')+'. Kein Vorteil im Echtgeldhandel bestätigt.');}
  else lines.push('Rangfolge nicht freigegeben: Originaldaten oder Wechselkurs-Nachweis unvollständig.');
  const t=r.recommendationTiming;
  if(t)lines.push('Erste mit Originalwert zuordenbare Ausstiegswarnung · '+time(t.generatedAt)+' · Referenz '+moneyCHF(t.referenceMarkBeforeSaleCostsCHF)+' · vorheriger beobachteter Rückgang '+moneyCHF(t.priorGivebackCHF)+' · danach mögliche weitere Aufwärtsbewegung '+moneyCHF(t.possibleEarlierExitCostCHF)+' · danach beobachteter möglicher Rückgang '+moneyCHF(t.possibleFurtherLossCHF)+'. Kein Nachweis eines zu frühen oder zu späten Verkaufs.');
  else lines.push('Keine exakt zuordenbare Ausstiegsempfehlung mit gleichzeitigem Originalwert belegt.');
  return lines;
 }
 function refreshExitComparison(){
  const node=el('bobExitSampleComparison');if(!node)return;
  const r=compareExitSamples(exitSamples.values());node.replaceChildren();
  const p=document.createElement('p');p.textContent=r.cases<2?'Vergleich über mehrere Fälle: mindestens zwei vergleichbare, in dieser Sitzung geöffnete Originalserien benötigt.':'Vergleich über '+r.cases+' bereits geöffnete, gemeinsam auswertbare Fälle · Summe beobachteter CHF-Referenzwerte vor Verkaufskosten, kein ausgeführter Gewinn und kein allgemeiner Strategievorteil.';node.append(p);
  for(const row of r.rows){const q=document.createElement('p');q.textContent=ruleLabels[row.rule]+': '+moneyCHF(row.totalMarkCHF);node.append(q);}
  const stats=pairedExitStats(exitSamples.values()),note=document.createElement('p');
  note.textContent=stats.cases<5?'Paarvergleich: mindestens fünf geeignete geöffnete Fälle für beschreibende Streuung nötig.':'Paarvergleich je Fall gegen Halten: Median und Streuung beobachteter Werte, keine unabhängige Validierung und keine automatische Regeländerung.';node.append(note);
  for(const row of stats.rows){const q=document.createElement('p');q.textContent=ruleLabels[row.rule]+': Median-Abweichung '+moneyCHF(row.medianDeltaCHF)+' · '+row.better+' höher / '+row.tied+' gleich / '+row.worse+' tiefer · Bereich '+moneyCHF(row.minDeltaCHF)+' bis '+moneyCHF(row.maxDeltaCHF);node.append(q);}
 }
 function activeProtectionLines(t){
  const r=t.exitProtectionEvidence,c=t.acquisitionEvidence,q=t.observedProductProtection,lines=[];
  if(r?.status==='observed-model-only'){
   lines.push('Modell-Gewinnschutz: '+(r.earlyOpposition?'kurze Gegenbewegung, kein bestätigter Trendwechsel. ':'')+'Modell-Stopp '+(Number.isFinite(r.modelStopGold)?r.modelStopGold.toFixed(2)+' USD/oz':'nicht belegt')+' · 5m-Spanne aus zwei Original-True-Ranges '+(Number.isFinite(r.meanTrueRangeGold)?r.meanTrueRangeGold.toFixed(2)+' USD/oz':'nicht belegt')+' · kein Broker-Stopp.');
   if(r.trendProtection)lines.push('Trendkontext: '+({'aligned-trend':'vier native Zeitebenen in Handelsrichtung; Schutzmarke bleibt erhalten','broad-opposition':'vier native Zeitebenen gegen die Position; engeres Schutzmodell','short-opposition':'kurze Gegenbewegung; kein bestätigter Trendwechsel','mixed-or-unverified':'gemischt oder längere native Zeitebenen nicht belegt'}[r.trendProtection]||'nicht belegt')+'.');
  }else lines.push('Volatilitätsbasierte Modell-Empfehlung: aktuelle Originaldaten noch nicht vollständig.');
  if(c?.status==='estimated-before-sale-costs'){
   lines.push('Offener Trade · Geldkurs-Referenz vor Verkaufskosten: '+moneyCHF(c.beforeSaleCostsCHF)+' · Kauf-Gesamtbelastung '+moneyCHF(c.acquisitionTotalCHF)+' (Kaufkosten enthalten '+moneyCHF(c.acquisitionFeesCHF)+') · beobachteter Geldkurs-Erlös '+moneyCHF(c.indicativeBidProceedsCHF)+' · Spread '+moneyCHF(c.spreadCHF)+' (im Geldkurs bereits berücksichtigt) · weitere Verkaufskosten unbekannt.'+(c.fxOriginalClockVerified===false?' Original-FX-Zeit nicht bestätigt.':''));
  }
  if(q?.brokerVerified===false&&Number.isFinite(q.bid)&&Number.isFinite(q.ask)&&q.ask>=q.bid&&Number.isFinite(q.dataAt)){
   const cur=t.snapshot?.product?.currency||'Produktwährung';
   lines.push('Original beobachteter Anbieter-Geldkurs '+q.bid.toFixed(4)+' '+cur+' · Brief '+q.ask.toFixed(4)+' '+cur+' · Quellzeit '+time(q.dataAt)+' · Brutto '+(Number.isFinite(q.profitGross)?q.profitGross.toFixed(2):'nicht belegt')+' '+cur+' · Höchststand '+(Number.isFinite(q.peakGross)?q.peakGross.toFixed(2):'nicht belegt')+' '+cur+' · Rückgang '+(Number.isFinite(q.givebackGross)?q.givebackGross.toFixed(2):'nicht belegt')+' '+cur+'. Kein bestätigter DEGIRO-Ausführungskurs.');
  }
  if(c?.status==='estimated-before-sale-costs'&&Number.isFinite(c.exitFeeBudgetBeforeLossCHF))lines.push('Verbleibender rechnerischer Spielraum für weitere Verkaufskosten: '+moneyCHF(c.exitFeeBudgetBeforeLossCHF)+' · beobachteter Höchststand vor Verkaufskosten '+moneyCHF(c.peakBeforeSaleCostsCHF)+' · Rückgang '+moneyCHF(c.givebackBeforeSaleCostsCHF)+'. Kein gesicherter Nettogewinn.');
  if(c?.status==='estimated-before-sale-costs'&&Number.isFinite(c.breakEvenBeforeSaleCostsProduct)){
   lines.push('Kostendeckung vor weiteren Verkaufskosten: rechnerischer Produkt-Geldkurs '+c.breakEvenBeforeSaleCostsProduct.toFixed(4)+' '+(t.snapshot?.product?.currency||'Produktwährung')+' · '+(Number.isFinite(c.beforeSaleCostsCHF)&&c.beforeSaleCostsCHF<=0?'beobachteter Erlös deckt Kaufbelastung nicht vollständig':'kein gesicherter Nettogewinn'));
  }
  const minutes=workflowMinutes(q?.dataAt??r?.dataAt);
  if(minutes!==null)lines.push('Zum Originaldatenzeitpunkt noch '+minutes+' Min. bis zum regulären Ende von Bobs Überwachungsfenster 22:00 (Zürich). Tatsächliche Produkt-Handelszeiten können abweichen; kein Börsenzeiten-Nachweis.');
  return lines;
 }
 function reviewLines(e){
  if(!e)return [];
  const lines=['Trade-Auswertung'];
  if(Number.isFinite(e.realizedNetCHF))lines.push('Netto laut erfasster Abrechnung: '+e.realizedNetCHF.toFixed(2)+' CHF');
  else if(Number.isFinite(e.realizedNetProduct))lines.push('Netto laut erfasster Ausführung: '+e.realizedNetProduct.toFixed(2)+' '+(e.currency||''));
  else lines.push('Nettoergebnis offen: Abrechnung unvollständig.');
  if(e.windowNote)lines.push(e.windowNote);
  if(e.trace)lines.push(e.trace.observations+' Beobachtungen innerhalb der Haltedauer · '+e.trace.recommendations+' Empfehlungen · '+e.trace.adverseObservations+' Gegenrichtungs-Signale · '+e.trace.stopLoosenings+' Stopp-Lockerungen. Keine bestätigte Broker-Ausführung.');
  if(e.modelObservations)lines.push(e.modelObservations+' berechnete Produktwerte · größte beobachtete Bewegung ab Einstieg: '+e.modelMaePct+' % bis +'+e.modelMfePct+' %. Modellverlauf, keine ausführbaren Kurse.');
  for(const f of e.findings||[])lines.push((f.status==='observed'?'Beobachtet: ':'Nicht belegt: ')+f.text+(f.evidenceAt?' · '+new Date(f.evidenceAt).toLocaleString('de-CH',{timeZone:'Europe/Zurich'}):''));
  if(e.protectionReplay)lines.push(...reviewProtection(e.protectionReplay));
  lines.push(...(e.lessons||[]));
  if(e.learning)lines.push(e.learning.note+' Der bestehende Vorwärtstest prüft Referenzstrategien; ein Produkt-Nettovorteil ist damit noch nicht belegt.');
  return lines;
 }
 function renderEvaluation(e){const box=document.createElement('section');for(const line of reviewLines(e)){const p=document.createElement('p');p.textContent=line;box.append(p);}return box;}
 function renderStopReview(review,id){
  const box=document.createElement('details'),head=document.createElement('summary');
  head.textContent='Stopp-Wirkung · Vorschlag → Brokerbestätigung';box.append(head);
  const note=document.createElement('p');note.textContent='Die Bestätigung dokumentiert deine Angabe. Sie setzt keinen Stopp bei DEGIRO und beendet keinen Trade in Bob.';box.append(note);
  if(review.truncated){const p=document.createElement('p');p.textContent='Ansicht gekürzt; weitere Einträge bleiben im Journal.';box.append(p);}
  if(!review.rows?.length){const p=document.createElement('p');p.textContent='Noch kein auswertbarer Stopp-Vorschlag gespeichert.';box.append(p);}
  for(const row of review.rows||[]){
   const item=document.createElement('details'),title=document.createElement('summary');
   title.textContent=time(row.at)+' · Stopp '+(Number.isFinite(row.productStop)?'≈ '+row.productStop.toFixed(4)+' '+row.currency:row.goldStop.toFixed(2)+' USD/oz · damaliger Produktwert nicht belegt');
   item.append(title);
   const context=document.createElement('p');context.textContent=Number.isFinite(row.productPrice)?'Produktkurs beim Vorschlag: ≈ '+row.productPrice.toFixed(4)+' '+row.currency+' · Quellzeit '+time(row.sourceAt)+' · FX '+time(row.fxAt)+' · berechnet':'Für diesen älteren Vorschlag fehlt ein gleichzeitig gespeicherter Produktkurs.';item.append(context);
   for(const action of row.confirmations||[]){const p=document.createElement('p');p.textContent=(action.action==='set'?'Bei DEGIRO gesetzt':'Ausgeführt')+' laut Nutzer · '+action.price+' '+action.currency+' · '+time(action.at)+' · '+Math.round(action.reactionSeconds)+' Sekunden nach Vorschlag'+(Number.isFinite(action.differenceFromProposal)?' · Abweichung zum Modell-Stopp '+action.differenceFromProposal.toFixed(4)+' '+action.currency:'');item.append(p);}
   const form=document.createElement('form'),action=document.createElement('select');
   action.setAttribute('aria-label','Stopp-Status');
   for(const [v,label] of [['set','Bei DEGIRO gesetzt'],['filled','Bei DEGIRO ausgeführt']]){const o=document.createElement('option');o.value=v;o.textContent=label;action.append(o);}
   const price=document.createElement('input');price.type='number';price.step='any';price.min='0.000001';price.required=true;price.placeholder='Tatsächlicher Produktkurs';price.setAttribute('aria-label','Bestätigter Stopp- oder Ausführungskurs');
   const at=document.createElement('input');at.type='datetime-local';at.step='1';at.required=true;at.setAttribute('aria-label','Brokerzeit (Schweizer Zeit)');
   const label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.required=true;label.append(check,document.createTextNode(' Ich bestätige diese Angaben aus DEGIRO.'));
   const button=document.createElement('button');button.type='submit';button.textContent='Bestätigung dokumentieren';const result=document.createElement('p');
   const timeLabel=document.createElement('label');timeLabel.textContent='Brokerzeit (Schweizer Zeit)';timeLabel.append(at);form.append(action,price,timeLabel,label,button,result);
   form.onsubmit=async e=>{e.preventDefault();button.disabled=true;try{
    const currency=row.currency||latestTrades.find(t=>t.id===id)?.snapshot.product?.currency||'EUR';
    await request('write',{stopConfirmation:{tradeId:id,recommendationSeq:row.seq,action:action.value,price:Number(price.value),currency,localAt:at.value.trim(),timezone:'Europe/Zurich',userConfirmed:check.checked}});
    result.textContent='Gespeichert als Nutzerbestätigung. Keine Order ausgelöst.';button.textContent='Dokumentiert';
   }catch(err){result.textContent=err.message;button.disabled=false;}};
   item.append(form);box.append(item);
  }
  return box;
 }
 async function history(id,root,before){try{const r=await request('read',{tradeId:id,before});if(!before){root.replaceChildren();if(r.evaluation){root.append(renderEvaluation(r.evaluation));if(r.evaluation.protectionReplay){exitSamples.set(id,r.evaluation.protectionReplay);}else exitSamples.delete(id);refreshExitComparison();}if(r.stopReview)root.append(renderStopReview(r.stopReview,id));}try{v3History(r.trades?.find(t=>t.id===id),r,root,before);}catch(_){const p=document.createElement('p');p.textContent='V3-Vergleich nicht verfügbar; Originaljournal bleibt erhalten.';root.append(p);}const receipts=await readLocalReceipts();gainV3Receipts=receipts;for(const e of r.events){if(e.kind==='push-delivery'){const line=receiptLine(e.payload?.message,receipts,e.payload?.outcome);if(line){const p=document.createElement('p');p.textContent=line;root.append(p);}}root.append(details(time(e.at)+' · '+({'observation':'Markt und Empfehlungen','trade-opened':'Beginn der Aufzeichnung','trade-updated':'Trade-Plan aktualisiert','trade-closed-in-bob':'In Bob beendet','push-delivery':'Push-Versand','browser-event':'App-Ereignis','observation-error':'Aufzeichnungslücke'}[e.kind]||e.kind),e.payload));}if(r.more){const b=document.createElement('button');b.textContent='Ältere Einträge laden';b.onclick=()=>{b.remove();history(id,root,r.nextBefore);};root.append(b);}if(!r.events.length&&!r.evaluation&&!r.stopReview)root.textContent='Noch keine Einträge.';}catch(e){root.textContent='Verlauf nicht abrufbar: '+e.message;}}
 function executionForm(t){
 const currency=t.snapshot.product?.currency||'EUR',entryKey='entry'+currency,exitKey='exit'+currency,feesKey='fees'+currency;
 const form=document.createElement('form'),heading=document.createElement('p'),fields={};heading.textContent='Tatsächliche Ausführung in '+currency+' erfassen (Gesamtverkauf; Teilverkäufe hier noch nicht abbildbar).';form.append(heading);
 for(const [key,label] of Object.entries({[entryKey]:'Kaufkurs je Stück', [exitKey]:'Verkaufskurs je Stück',quantity:'Stückzahl',[feesKey]:'Gesamte Gebühren und Kosten in '+currency})){const l=document.createElement('label'),i=document.createElement('input');l.textContent=label;i.type='number';i.step='any';i.min=key===feesKey?'0':'0.000001';i.required=true;i.value=t.snapshot.actualExecution?.[key]??({[entryKey]:t.snapshot.product?.entry,quantity:t.snapshot.product?.quantity}[key]??'');l.append(i);form.append(l);fields[key]=i;}
 const extra={},saved=t.snapshot.settlement||{},box=document.createElement('details'),summary=document.createElement('summary');summary.textContent='DEGIRO-Abrechnung und Ausstiegsgrund';box.append(summary);
 for(const [key,label] of Object.entries({purchaseTransactionId:'Kauf-Order-ID',saleTransactionId:'Verkauf-Order-ID',purchasedAt:'Kaufzeit mit Zeitzone',soldAt:'Verkaufszeit mit Zeitzone',purchaseTotalCHF:'Gesamtbelastung Kauf CHF',saleTotalCHF:'Gesamterlös Verkauf CHF',purchaseFeesCHF:'Kaufkosten CHF',saleFeesCHF:'Verkaufskosten CHF',purchaseFX:'Kauf-Wechselkurs EUR/CHF',saleFX:'Verkauf-Wechselkurs EUR/CHF'})){const l=document.createElement('label'),i=document.createElement('input');l.textContent=label;i.type=/CHF|FX/.test(key)?'number':'text';i.step='any';i.value=saved[key]??'';l.append(i);box.append(l);extra[key]=i;}
 const rl=document.createElement('label'),reason=document.createElement('select');rl.textContent='Ausstiegsgrund';for(const [v,label] of [['stop-loss-user-confirmed','Stop-Loss · vom Nutzer bestätigt'],['manual','Manueller Verkauf'],['other','Anderer Ausstieg']]){const o=document.createElement('option');o.value=v;o.textContent=label;reason.append(o);}reason.value=saved.exitReason||'other';rl.append(reason);box.append(rl);if(currency==='EUR')form.append(box);
 const result=document.createElement('p');if(saved.netCHF!==undefined)result.textContent='Ergebnis nach Kosten: '+(saved.netCHF>=0?'+':'')+saved.netCHF.toFixed(2)+' CHF · Verkauf '+(saved.soldAt?time(saved.soldAt):(saved.saleExecutedLocal||'Zeit nicht belegt'));form.prepend(result);
 const b=document.createElement('button'),note=document.createElement('p');b.type='submit';b.textContent='Ausführung speichern';form.append(b,note);
 form.onsubmit=async e=>{e.preventDefault();b.disabled=true;try{const actualExecution=Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,Number(v.value)]));const settlement=Object.values(extra).some(i=>i.value.trim())?{...Object.fromEntries(Object.entries(extra).map(([k,i])=>[k,/CHF|FX/.test(k)?Number(i.value):i.value.trim()])),exitReason:reason.value}:undefined;await request('write',{trade:{...t.snapshot,actualExecution,...(settlement?{settlement}:{})},timeframe:'15m'});if(settlement){result.textContent='Ergebnis nach Kosten: '+(settlement.saleTotalCHF-settlement.purchaseTotalCHF).toFixed(2)+' CHF · Verkauf '+time(settlement.soldAt);}note.textContent='Gespeichert · Ergebnis nach eingetragenen Kosten: '+((actualExecution[exitKey]-actualExecution[entryKey])*actualExecution.quantity-actualExecution[feesKey]).toFixed(2)+' '+currency+'. Angaben nicht mit DEGIRO abgeglichen.';}catch(err){note.textContent='Nicht gespeichert: '+err.message;}finally{b.disabled=false;}};return form;
 }
 async function load(){await flush();try{const r=await request('read',{}),root=el('realTradeList');root.replaceChildren();const comparison=document.createElement('section');comparison.id='bobExitSampleComparison';root.append(comparison);refreshExitComparison();if(r.automaticMonitor){const p=document.createElement('p');p.textContent='Automatischer Überwachungsstart: '+r.automaticMonitor.message+(r.automaticMonitor.checkedAt?' · Stand '+time(r.automaticMonitor.checkedAt):'');root.append(p);}for(const t of r.trades){const d=document.createElement('details'),s=document.createElement('summary'),body=document.createElement('div');s.textContent=time(t.openedAt)+' · '+(t.snapshot.product?.isin||'Goldreferenz ohne Produktdaten')+' · '+t.snapshot.dir+' · '+(t.snapshot.consumed?'Kaufbeleg · abgeschlossener Trade':t.snapshot.recordOnly?'Kauf erfasst · Überwachung offen':t.active?'aktiv':'in Bob beendet');d.append(s,details('Erfasster Trade und Produktwerte',t.snapshot));if(t.monitorTiming){const p=document.createElement('p');p.textContent='Überwachungsbeginn: '+time(t.monitorTiming.startedAt)+' · '+Math.round(t.monitorTiming.delaySeconds/60)+' Minuten nach Kauf'+(t.monitorTiming.timezoneAssumed?' (Belegzeit als Schweizer Ortszeit angenommen)':'');d.append(p);}if(t.active){const note=document.createElement('p');note.textContent=t.pushDevices>0?'Server-Push: '+t.pushDevices+' registrierte Geräte mit diesem Trade verbunden. Empfang am Handy erst durch Test bestätigt.':'Serverüberwachung aktiv. Kein Gerät für diesen Trade verbunden: Auf dem Handy Trade-Push einschalten und Gerät registrieren.';d.append(note);for(const line of activeProtectionLines(t)){const p=document.createElement('p');p.textContent=line;d.append(p);}const fee=netFeePanel(t);if(fee)d.append(fee);}if(!t.active&&!t.snapshot.recordOnly)d.append(executionForm(t));d.append(body);d.addEventListener('toggle',()=>{if(d.open&&!body.childNodes.length)history(t.id,body);});root.append(d);}if(!r.trades.length)root.textContent='Noch kein echter Trade protokolliert. Nach deinem Kauf den Trade unter „Mein Trade“ erfassen und aktivieren.';}catch(e){status('Echte Trades nicht abrufbar: '+e.message);}}


 let latestReadAt=0;
 let latestTrades=[],emailState='E-Mail-Eingang wird automatisch geprüft.',workflowError='',loadingPurchases=false;
 function workflowState(trades,current,plan){
  const active=trades.find(t=>t.active&&t.id===current?.tradeId)||trades.find(t=>t.active);
  const pending=trades.find(t=>t.snapshot.recordOnly&&!t.snapshot.consumed);
  const closed=trades.find(t=>!t.active&&!t.snapshot.recordOnly&&(t.snapshot.exitReceipt||t.snapshot.actualExecution||t.snapshot.settlement||t.snapshot.terminalEvidence?.kind==='issuer-terminal'));
  const chosen=active||pending||closed;
  const same=chosen&&chosen.id===current?.tradeId;
  const validPlan=!!(same&&current?.active&&plan?.available);
  return {chosen,active,pending,closed:!active&&!pending?closed:null,validPlan,
   steps:[!!chosen,!!(chosen?.snapshot.product?.referenceConfirmed||validPlan),validPlan,
    !!active,!!(active&&active.pushDevices>0),!!(!active&&!pending&&closed),!!(!active&&!pending&&closed&&(Number.isFinite(closed.evaluation?.realizedNetCHF)||Number.isFinite(closed.evaluation?.realizedNetProduct)||Number.isFinite(closed.snapshot.settlement?.netCHF)))]};
 }
 function manualDegiroHandoff(state,plan){
  const section=document.createElement('section');section.id='bobManualDegiroHandoff';section.className='card';
  const heading=document.createElement('h4');heading.textContent='DEGIRO · manuelle Handelsübergabe';section.append(heading);
  function line(text){const p=document.createElement('p');p.textContent=text;section.append(p);}
  function copyButton(label,value,parent=section){
   const b=document.createElement('button');b.type='button';b.textContent=label;parent.append(b);
   b.onclick=async()=>{try{
     if(!navigator.clipboard?.writeText)throw Error('not available');
     await navigator.clipboard.writeText(String(value));b.textContent='✓ Kopiert';
   }catch(_){b.textContent='Kopieren nicht möglich · Wert oben markieren';}};
  }
  const link=document.createElement('a');link.href='https://www.degiro.ch/';link.rel='noopener noreferrer';
  link.target='_blank';link.textContent='DEGIRO-Webseite manuell öffnen';
  const trade=state.active;
  if(!trade){
   line('Vor einem Kauf: Bob berechnet das Produkt und den Einsatz. Du prüfst ISIN, tatsächlichen Briefkurs, Orderart, Menge und Gebühren in DEGIRO und bestätigst selbst.');
   const d=document.createElement('details'),summary=document.createElement('summary'),result=document.createElement('p'),b=document.createElement('button');
   summary.textContent='Kaufentwurf aus dem Formular · ungeprüft';b.type='button';b.textContent='Entwurfswerte anzeigen';
   b.onclick=()=>{
    const field=k=>document.querySelector('[data-exit="'+k+'"]')?.value?.trim()||'';
    const isin=field('isin').toUpperCase(),qty=Number(field('quantity')),price=Number(field('entry')),dir=field('direction');
    if(!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(isin)||!Number.isSafeInteger(qty)||qty<=0||
       !Number.isFinite(price)||price<=0||!['LONG','SHORT'].includes(dir)){
     result.textContent='ISIN, Richtung, ganze Stückzahl und Produktpreis im Formular vervollständigen. Keine Handelsfreigabe.';return;
    }
    result.replaceChildren();
    const text=document.createElement('p');
    text.textContent='Entwurf: '+isin+' · '+dir+' · '+qty+' Stück · '+price+
     ' EUR (unbestätigt, kein aktueller Brief-/Ausführungskurs). Selbst bei DEGIRO überprüfen.';
    result.append(text);
    copyButton('ISIN kopieren',isin,result);
    copyButton('Stückzahl kopieren',qty,result);
    copyButton('Produktpreis kopieren · unbestätigt',price,result);
   };
   d.append(summary,b,result);section.append(d,link);return section;
  }
  const p=trade.snapshot?.product||{},qty=Number(p.quantity),receipt=trade.snapshot?.purchase||{};
  const hasReceipt=typeof receipt.transactionId==='string'&&receipt.transactionId.length>0&&
    (typeof receipt.at==='string'&&receipt.at.length>0||typeof receipt.executedLocal==='string'&&receipt.executedLocal.length>0);
  if(!hasReceipt){
   line('Bobs aktive Überwachung ist noch kein belegter DEGIRO-Kauf. Ohne eindeutige Ausführungsquittung keine Verkaufsvorbereitung. Kaufbeleg ergänzen.');
   return section;
  }
  line('Kaufbeleg im Tradejournal vorhanden. Bob überwacht die Position; Stop-Änderung und Verkauf sind bei DEGIRO manuell auszuführen.');
  if(!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(p.isin||'')||!Number.isSafeInteger(qty)||qty<=0){
   line('Bestätigte Produkt-ISIN oder Stückzahl fehlt. Kein Verkaufsentwurf.');return section;
  }
  line('Bestand: '+p.isin+' · '+qty+' Stück · '+(trade.snapshot.dir||'')+'.');
  copyButton('ISIN kopieren',p.isin);copyButton('Stückzahl kopieren',qty);
  const stop=document.createElement('details'),sh=document.createElement('summary'),sp=document.createElement('p');
  sh.textContent='Stopp-Loss nachziehen · manuell';
  sp.textContent=state.validPlan&&Number.isFinite(plan?.stop)
   ?'Bobs errechneter Produkt-Stopp ≈ '+plan.stop.toFixed(4)+' '+(plan.currency||'EUR')+
     '. Erst bisherigen Broker-Stopp prüfen; niemals lockern. Keine bestätigte DEGIRO-Order.'
   :'Produkt-Stopp nicht vollständig belegt. Keine Broker-Stoppänderung aus einem Modellkurs.';
  stop.append(sh,sp);
  const sale=document.createElement('details'),sellHead=document.createElement('summary'),info=document.createElement('p');
  sellHead.textContent='Ausstieg bei Stop, Ziel oder Trendumkehr · manuell';
  info.textContent='In DEGIRO die ISIN '+p.isin+' prüfen. Für einen vollständigen Ausstieg '+qty+
   ' bestätigte Stück verkaufen. Offene Stop-/Verkaufsorders, Handelsplatz, Geldkurs und Gebühren selbst prüfen. '+
   'Teilverkäufe können im derzeitigen Bob-Journal noch nicht als verbleibende Position automatisch abgeglichen werden. '+
   'Nach tatsächlicher Ausführung gleicht Bob die vorhandenen Brokerbelege automatisch ab. Fehlende Nachweise bleiben offen.';
  sale.append(sellHead,info);section.append(stop,sale,link);
  return section;
 }
 function renderWorkflow(){
  const root=el('tradeWorkflow');if(!root)return;
  const current=window.BobTradeSync?.current(),plan=window.BobTradeSync?.plan?.();
  const state=workflowState(latestTrades,current,plan),labels=['Kauf erkannt und gespeichert','Produkt- und Referenzdaten ergänzt','Stop-Loss und Ziel berechnet','Hintergrundüberwachung eingerichtet','Trade-Push mit Gerät verbunden','Abschluss erkannt · Überwachung beendet','Ergebnis und Verlauf dokumentiert'];
  root.replaceChildren();const h=document.createElement('h3');h.textContent='Dein Trade · Schritt für Schritt';root.append(h);
  const list=document.createElement('ol');list.style.paddingLeft='26px';
  labels.forEach((label,i)=>{const li=document.createElement('li');li.style.cssText='padding:6px 0;'+(state.steps[i]?'color:#15803d;font-weight:600':'');li.textContent=(state.steps[i]?'✓ Erledigt · ':'○ Offen · ')+label;list.append(li);});root.append(list);
  const note=document.createElement('p');note.setAttribute('role','status');
  note.textContent=workflowError||(!state.chosen?emailState:state.closed?(state.closed.snapshot.terminalEvidence?.kind==='issuer-terminal'?'Produktende vom Emittenten bestätigt. Überwachung beendet; tatsächliche Abrechnung wird nachgeführt, sobald belegt.':'Verkauf dokumentiert. Kosten und Nettoergebnis nur, soweit belegt.'):state.active?'Serverüberwachung eingerichtet. Ein grüner Push-Haken bestätigt die Geräteverbindung, nicht den Empfang jeder Nachricht.':'Kauf gespeichert. Der Server prüft Produkt- und Marktdaten und startet die Überwachung automatisch. Fehlende Nachweise bleiben sichtbar.');root.append(note);
  if(state.closed){const snap=state.closed.snapshot,p=snap.product||{},sale=snap.exitReceipt;const result=document.createElement('p');if(Number.isFinite(snap.settlement?.netCHF))result.textContent='Netto laut abgeglichener Abrechnung: '+snap.settlement.netCHF.toFixed(2)+' CHF';else if(snap.actualExecution?.netCHF!==undefined)result.textContent='Ergebnis nach erfassten Kosten: '+Number(snap.actualExecution.netCHF).toFixed(2)+' CHF';else if(snap.actualExecution?.netEUR!==undefined)result.textContent='Ergebnis nach erfassten Kosten: '+Number(snap.actualExecution.netEUR).toFixed(2)+' EUR';else if((p.currency||'EUR')==='EUR'&&sale&&Number.isFinite(p.entry)&&Number.isFinite(sale.priceEur))result.textContent='Ergebnis vor Kosten: '+((sale.priceEur-p.entry)*sale.quantity).toFixed(2)+' EUR · Nettoergebnis wartet auf vollständige Gebühren/Abrechnung.';else result.textContent='Abrechnung noch offen · kein bestätigter Nettoverlust oder -gewinn. Verlauf unter Lernen → Echter Trade.';root.append(result);}
  if(state.chosen){const identity=document.createElement('p');identity.textContent=state.chosen.snapshot.product?.isin||'';root.append(identity);}
  if(state.validPlan){
   for(const [key,label] of [['stop','Stop-Loss'],['target','Ziel']]){
    const line=document.createElement('p'),b=document.createElement('button');line.textContent=label+': ≈ '+plan[key].toFixed(4)+' '+plan.currency+' pro Stück (berechnet) ';b.type='button';b.textContent=label+' kopieren';
    b.onclick=async()=>{try{await navigator.clipboard.writeText(plan[key].toFixed(4).replace('.',','));b.textContent='✓ Kopiert';}catch(_){b.textContent='Kopieren nicht möglich · Wert oben markieren';}};line.append(b);root.append(line);
   }
   const note=document.createElement('p');note.textContent='Stop bei DEGIRO selbst eintragen. Bob kann die Übernahme beim Broker nicht bestätigen.';root.append(note);
  }
  try{renderGainV3(root,latestTrades,plan);}catch(_){const p=document.createElement('p');p.textContent='V3-Modellanzeige nicht verfügbar; bestehende Überwachung bleibt unverändert.';root.append(p);}
  if(!state.closed)root.append(manualDegiroHandoff(state,plan));
  if(!state.closed){const b=document.createElement('button');b.type='button';b.textContent=!state.chosen?'Ausführungsbeleg hinzufügen':state.active?'Trade und Push-Status ansehen':'Fehlenden Nachweis ansehen';b.onclick=()=>{const target=!state.chosen?el('bobTradeUpload'):state.active?el('stopPanel'):el('bobExitEstimate');for(let n=target;n;n=n.parentElement)if(n.tagName==='DETAILS')n.open=true;target?.scrollIntoView({behavior:'smooth',block:'start'});};root.append(b);}
 }
 async function importMailPurchase(){
  if(latestTrades.some(t=>t.active||t.snapshot.recordOnly&&!t.snapshot.consumed))return;
  const response=await fetch('/api/trade-email/read',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}',signal:AbortSignal.timeout(15000)});
  if(!response.ok)throw Error('E-Mail-Prüfung: HTTP '+response.status);
  const data=await response.json(),items=data.items||[],today=new Date().toLocaleDateString('en-CA',{timeZone:'Europe/Zurich'});
  const day=r=>r.executedAt?new Date(r.executedAt).toLocaleDateString('en-CA',{timeZone:'Europe/Zurich'}):r.executedLocal?.slice(0,10).split('.').reverse().join('-');
  const candidates=items.filter(x=>x.messageId&&x.result?.status==='pending-review'&&x.result.side==='BUY'&&day(x.result)===today);
  emailState=data.configured?'Warte auf eine eindeutige Kaufbestätigung. Alternativ Ausführungsbeleg hinzufügen.':'E-Mail-Empfang noch nicht verbunden. Bitte den Ausführungsbeleg hinzufügen.';
  if(candidates.length!==1){if(candidates.length>1)emailState='Mehrere Käufe erkannt. Bitte den gewünschten Trade auswählen; Bob überschreibt keine Position.';return;}
  const item=candidates[0],r=item.result;
  if(latestTrades.some(t=>t.snapshot.product?.isin===r.isin&&t.snapshot.product?.entry===r.priceEur&&t.snapshot.product?.quantity===r.quantity))return;
  const q=await fetch('/api/degiro/enrich?isin='+encodeURIComponent(r.isin),{signal:AbortSignal.timeout(65000)});if(!q.ok)throw Error('Produktdaten für Kauf-Mail noch nicht erreichbar');
  const quote=await q.json(),fields=window.BobExitEstimate.issuerTradeFields(quote,r.isin);
  if(fields.currency==='CHF')throw Error('CHF-Kauf über das Formular in CHF erfassen; EUR-Mailkurs nicht als CHF übernehmen');
  if(quote.productVerified!==true||!['LONG','SHORT'].includes(fields.direction))throw Error('Produktrichtung der Kauf-Mail noch nicht bestätigt');
  await request('write',{emailReceiptId:item.messageId,direction:fields.direction});
  emailState='Kauf aus E-Mail gespeichert. Produktprüfung folgt automatisch.';
 }
 function purchasePanel(){
  const parent=el('bobExitEstimate'),existing=el('bobPurchaseRecord'),viewNow=el('bob-view-trade');if(existing){if(viewNow&&viewNow.lastElementChild!==existing)viewNow.append(existing);return;}if(!parent)return;
  const box=document.createElement('details');box.id='bobPurchaseRecord';box.className='card';
  box.innerHTML='<summary>Gespeicherte Käufe und Überwachungsdetails</summary><div id="tradeWorkflow"></div><h3>Bestätigten Kauf geräteübergreifend speichern</h3><p>Kaufkurs, Stückzahl und Richtung werden aus dem Formular oben übernommen. Die Speicherung benötigt keine Gold-/FX-Referenz. Stopp-, Ziel- und KO-Überwachung bleiben bis zur vollständigen Einrichtung offen.</p><form id="purchaseForm"><label>DEGIRO-Transaktions-ID<input id="purchaseTx" required maxlength="80"></label><label>Kaufzeit mit Zeitzone<input id="purchaseAt" required placeholder="2026-10-14T10:54:59+02:00"></label><label>Gesamtgebühren CHF<input id="purchaseFees" type="number" min="0" step="0.01" required></label><label>Gesamtbelastung CHF<input id="purchaseTotal" type="number" min="0" step="0.01" required></label><button type="submit">Bestätigten Kauf auf Server speichern</button></form><p id="purchaseStatus" role="status"></p><button id="purchaseReload">Gespeicherte Käufe laden</button><div id="purchaseList"></div>';
  const view=el('bob-view-trade');
  if(view)view.append(box);else parent.after(box);
  box.querySelector('h3').textContent='Dein gespeicherter Kauf';
  box.querySelector('p').textContent='Kauf gespeichert → Daten automatisch prüfen → Überwachung automatisch starten.';
  const manual=document.createElement('details'),label=document.createElement('summary');label.textContent='Weiteren Kauf manuell erfassen';manual.append(label,el('purchaseForm'));box.append(manual);
  el('purchaseReload').textContent='Käufe aktualisieren';
  const review=document.createElement('button');review.textContent='Datenprüfung öffnen';review.onclick=()=>{for(let n=parent;n;n=n.parentElement)if(n.tagName==='DETAILS')n.open=true;parent.scrollIntoView({behavior:'smooth',block:'start'});};el('purchaseList').after(review);
  el('purchaseForm').onsubmit=async event=>{event.preventDefault();const b=event.submitter;b.disabled=true;
   try{const field=k=>parent.querySelector('[data-exit="'+k+'"]').value;
    const trade={recordOnly:true,active:false,dir:field('direction'),product:{isin:field('isin').trim().toUpperCase(),currency:field('currency')||'EUR',entry:Number(field('entry')),quantity:Number(field('quantity'))},purchase:{transactionId:el('purchaseTx').value.trim(),at:el('purchaseAt').value.trim(),feesCHF:Number(el('purchaseFees').value),totalCHF:Number(el('purchaseTotal').value)}};
    await request('write',{trade});el('purchaseStatus').textContent='Kauf auf dem Server gespeichert. Auf anderen Geräten abrufbar. Überwachung noch offen.';await loadPurchases();
   }catch(e){el('purchaseStatus').textContent='Nicht gespeichert: '+e.message;}finally{b.disabled=false;}
  };
  el('purchaseReload').onclick=loadPurchases;loadPurchases();
 }
 async function loadPurchases(){
  const root=el('purchaseList'),current=window.BobTradeSync?.current?.();
  if(loadingPurchases||(!root&&!(current?.active&&!current.test)))return;
  loadingPurchases=true;
  try{
   let r=await request('read',{});
   if(!Array.isArray(r.trades))throw Error('Tradejournal unvollständig');
   latestTrades=r.trades;latestReadAt=Date.now();workflowError='';
   if(latestTrades.some(t=>t.active))gainV3Receipts=await readLocalReceipts();
   // Apply authoritative closures before mail lookup, rendering, or stale queue writes.
   reconcileClosed(r.trades);
   if(!root){await flush();return;}
   if(!r.trades.some(t=>t.active||t.snapshot.recordOnly&&!t.snapshot.consumed)){
    try{await importMailPurchase();r=await request('read',{});latestTrades=r.trades;latestReadAt=Date.now();reconcileClosed(r.trades);}
    catch(err){workflowError=err.message;}
   }
   renderWorkflow();await flush();if(queue.length||busy)return;root.replaceChildren();
   const active=r.trades.filter(t=>t.active&&!t.snapshot.recordOnly);
   if(active.length===1&&window.BobTradeSync?.restore(active[0].snapshot)){el('purchaseStatus').textContent='Überwachung vom Server übernommen · Stopp und Ziel werden automatisch aktualisiert.';return;}
   for(const t of r.trades.filter(t=>t.snapshot.recordOnly&&!t.snapshot.consumed)){
    const p=t.snapshot.product,e=t.snapshot.purchase,line=document.createElement('p'),b=document.createElement('button');
    line.textContent=p.isin+' · '+t.snapshot.dir+' · '+p.quantity+' Stück zu '+p.entry+' '+(p.currency||'EUR')+' · '+(e.at?time(e.at):e.executedLocal+' (Quellenzeit)')+' · Kauf gespeichert, Überwachung offen. ';
    b.textContent='Kauf vorbereiten · Daten automatisch laden';b.onclick=()=>preparePurchase(t);line.append(b);root.append(line);
   }
   if(!root.childNodes.length)root.textContent='Noch kein gespeicherter Kauf. E-Mail-Eingang unten prüfen oder Kauf manuell erfassen.';
   const pending=r.trades.filter(t=>t.snapshot.recordOnly&&!t.snapshot.consumed),field=k=>document.querySelector('[data-exit="'+k+'"]');
   if(pending.length===1&&!r.trades.some(t=>t.active)&&!window.BobTradeSync?.current()?.active&&['isin','entry','quantity','direction'].every(k=>field(k)&&((k==='direction'&&!field('isin').value.trim())||!field(k).value.trim()||String(field(k).value).trim()===String(k==='direction'?pending[0].snapshot.dir:pending[0].snapshot.product[k])||String(field(k).value).trim()===String(k==='direction'?window.BobTradeSync?.current()?.dir:window.BobTradeSync?.current()?.product?.[k]))))await preparePurchase(pending[0]);
  }catch(e){workflowError='Serverkäufe nicht abrufbar: '+e.message;if(el('purchaseStatus'))el('purchaseStatus').textContent=workflowError;}finally{loadingPurchases=false;renderWorkflow();}
 }
 function reconcileClosed(trades){
  const closed=new Map(trades.filter(t=>!t.active&&!t.snapshot.recordOnly).map(t=>[t.id,t.snapshot]));
  const current=window.BobTradeSync?.current(),snapshot=closed.get(current?.tradeId);
  if(snapshot&&window.BobTradeSync?.close({...snapshot,active:false})&&el('purchaseStatus'))el('purchaseStatus').textContent=snapshot.terminalEvidence?.kind==='issuer-terminal'?'Produktende bestätigt · Trade automatisch geschlossen. Abrechnung noch offen. Verlauf unter Lernen → Echter Trade.':'Trade automatisch geschlossen · Trade-Push und Überwachung beendet. Verlauf unter Lernen → Echter Trade.';
  // An old device may have queued plan updates. Keep their evidence in the
  // closed journal without trying to reopen the position and blocking sync.
  queue=queue.map(item=>item.trade?.active&&closed.has(item.trade.tradeId)?{
   ...item,trade:{...closed.get(item.trade.tradeId),active:false},
   event:{...item.event,staleClientTrade:item.trade}
  }:item);
  try{localStorage.setItem(storage,JSON.stringify(queue));}catch(e){status('Lokale Sicherung nicht verfügbar; Serverabschluss bleibt gültig.');}
 }
 async function preparePurchase(t){
  if(preparing)return;
  const p=t.snapshot.product,e=t.snapshot.purchase;
  for(const [k,v] of Object.entries({isin:p.isin,currency:p.currency||'EUR',entry:p.entry,quantity:p.quantity,direction:t.snapshot.dir})){
   const input=document.querySelector('[data-exit="'+k+'"]');if(!input)return;input.value=v;input.dispatchEvent(new Event('input',{bubbles:true}));
  }
  el('purchaseTx').value=e.transactionId;el('purchaseAt').value=e.at||'';el('purchaseFees').value=e.feesCHF??'';el('purchaseTotal').value=e.totalCHF??'';
  el('purchaseStatus').textContent='Kauf übernommen. Produkt- und Gold-/FX-Daten werden automatisch ergänzt …';
  preparing=true;
  try{if(!window.BobExitEstimate?.automaticTradeReference)throw Error('Bitte nach dem vollständigen Laden erneut versuchen.');const values=await window.BobExitEstimate.automaticTradeReference();
   if(!values)throw Error(document.querySelector('[data-exit-output]')?.textContent||'Produkt- oder zeitlich passende Referenzdaten fehlen noch. Automatischer Wiederholungsversuch folgt.');
   if((values.currency||'EUR')!==(p.currency||'EUR')||values.isin!==p.isin||Number(values.entry)!==p.entry||Number(values.quantity)!==p.quantity||values.direction!==t.snapshot.dir)throw Error('Kaufdaten wurden während der Prüfung geändert.');
   if(typeof window.loadData==='function')await window.loadData(true);
   const activation=await window.activateProductTrade(values,t);
   if(!window.BobTradeSync?.current()?.active)throw Error(activation);
   await flush();
   el('purchaseStatus').textContent=queue.length?'Überwachung lokal vorbereitet; Serverspeicherung wird erneut versucht.':'Überwachung automatisch gestartet und gespeichert · Stopp und Ziel in '+(p.currency||'EUR')+' pro Stück (geschätzt).';
  }catch(err){workflowError='Datenabruf noch offen: '+err.message;el('purchaseStatus').textContent=workflowError;}finally{preparing=false;}
 }
 window.BobRealTrades={gainV3,reviewLines,reviewProtection,compareExitSamples,pairedExitStats,feeScenario,feeBreakEven,workflowMinutes,localReceiptKey,receiptLine,activeProtectionLines,knownPurchases:()=>latestTrades,monitorStatus:()=>({fresh:Date.now()-latestReadAt<90000,at:latestReadAt,pending:latestTrades.filter(t=>t.snapshot.recordOnly&&!t.snapshot.consumed).length,active:latestTrades.find(t=>t.active&&t.id===window.BobTradeSync?.current()?.tradeId)}),capture,load,reconcileClosed,workflowState,renderWorkflow,refreshClosure:loadPurchases};
 document.addEventListener('DOMContentLoaded',()=>{el('realTradeLoad')?.addEventListener('click',load);purchasePanel();if(window.BobTradeSync?.current?.()?.active)loadPurchases();else flush();});
 document.addEventListener('click',e=>{if(e.target.closest?.('[data-view="learning"]'))load();purchasePanel();});
 if(typeof navigator!=='undefined'&&navigator.serviceWorker)navigator.serviceWorker.addEventListener('message',event=>{if(event.data?.type==='BOB_PUSH_CLICK'&&event.data.data?.kind==='trade'){location.hash='trade';loadPurchases();}});
 const refresh=()=>{if(!preparing)loadPurchases();if(!window.BobTradeSync?.current?.()?.active&&!loadingPurchases)flush();};
 window.addEventListener('online',refresh);
 window.addEventListener('offline',()=>renderWorkflow());
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
 setInterval(refresh,30000);
})();
