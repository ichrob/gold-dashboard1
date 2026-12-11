export default async () => {
  // Bob Rueckwaertsanalyst v1.0.0. Private, bounded, no Render/order/ledger calls.
  const VERSION='backward-analyst-v1.0.0', MIN=60000, HOUR=60*MIN;
  const now=Date.now(), tz='Europe/Zurich';
  const parts=t=>Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit',weekday:'short',hour:'2-digit',hourCycle:'h23'}).formatToParts(t).map(x=>[x.type,x.value]));
  const local=parts(now), day=[local.year,local.month,local.day].join('-');
  if(['Sat','Sun'].includes(local.weekday)||+local.hour<8||+local.hour>=22||['2026-12-24','2026-12-25','2026-12-31','2027-01-01'].includes(day))return {version:VERSION,status:'outside-research-session'};
  const path='/accounts/'+accountId+'/d1/database/d9c090b0-2aef-49e7-bbcc-047645a8338f/query';
  let reads=0,writes=0;
  const q=async(sql,params=[])=>{const r=await cloudflare.request({method:'POST',path,body:{sql,params}});const a=r.result[0];if(!a.success)throw Error('D1 query failed');reads+=a.meta.rows_read||0;writes+=a.meta.rows_written||0;return a.results};
  const key=day+'T'+local.hour, ring='slot-'+(Math.floor(now/HOUR)%168);
  const LEARN='backward-learning-v1', STEP=30*MIN, CANDIDATES=['ema-macd-15','ema-15','macd-15','momentum-15','ema-macd-30'], BASE=CANDIDATES[0];
  const dayKey='day-'+(Math.floor(Date.parse(day+'T00:00:00Z')/86400000)%120);
  const learningRows=await q("SELECT key,payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning' AND key IN (?, 'latest')",[dayKey]);
  const parseRow=(key)=>{try{return JSON.parse(learningRows.find(r=>r.key===key)?.payload??'null')}catch{return null}};
  const savedDay=parseRow(dayKey), prevLearning=parseRow('latest');
  const currentDay=savedDay?.schema===LEARN&&savedDay.day===day?savedDay:{schema:LEARN,day,slots:[],lastHour:null};
  let learningSummary=null;
  const V2='backward-learning-v2', V2N='backward-analyst-learning-v2';
  const v2Rows=await q("SELECT key,payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning-v2' AND key IN (?, 'latest')",[dayKey]);
  const readV2=k=>{try{return JSON.parse(v2Rows.find(x=>x.key===k)?.payload??'null')}catch{return null}};
  const priorV2=readV2('latest'), oldV2=readV2(dayKey);
  let v2Summary=null,v2Primary=null;

  const cached=(await q("SELECT payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key=?",[ring]))[0];
  if(cached){const c=JSON.parse(cached.payload);if(c.hourKey===key&&c.version===VERSION&&c.status==='evaluated'&&currentDay.lastHour===key&&prevLearning?.hourKey===key&&currentDay.snapshotVersion===1&&priorV2?.hourKey===key&&oldV2?.lastHour===key&&priorV2?.openReceipt?.schema==='v2-decision-receipt-v1'&&priorV2?.operationalEvidence?.schema==='v2-hourly-proof-v1'&&priorV2?.otcModelEvidence?.schema==='owner-otc-model-v1')return {status:'already-recorded',hourKey:key,summary:c.summary,learning:prevLearning,learningV2:priorV2,reads,writes};}
  const head=(await q("SELECT latest,revision,digest FROM bob_candle_d1_head_v1 WHERE source_key='biquote/1m'"))[0];
  const product=(await q("SELECT day,at,state,payload FROM bob_classic_morning_research_v1 WHERE id=1"))[0];
  const iso=t=>Number.isFinite(t)?new Date(t).toISOString():null;
  const num=x=>typeof x==='number'&&Number.isFinite(x)&&x>0;
  const t=x=>typeof x==='string'?Date.parse(x):NaN;
  const round=x=>Math.round(x*10000)/10000;
  const end=Math.min((head?.latest??0)+MIN,Math.floor((now-2*MIN)/MIN)*MIN);
  let start=Math.floor(now/HOUR)*HOUR;while(+parts(start).hour>8)start-=HOUR;
  let report={version:VERSION,hourKey:key,status:'source-gap',observedAt:iso(now),end:iso(end),day,realOrders:false,booking:false,renderCalls:0,source:'biquote/1m D1 immutable revisions',sourceRevision:head?.revision??null,sourceDigest:head?.digest??null,assumptions:{fx:'fixed snapshot exchange rate, not historical FX',halfSpread:0.005,slippageEachSide:0.0005,feeEurEachSide:1,illustrativeCapitalEur:1000,quotes:'no historical DEGIRO bid/ask; net only under assumed costs',hindsight:'not a historical executable order',rule:'EMA20 vs EMA50 and MACD12/26 vs signal9; completed candle plus at most 2-minute publication delay, then next open; 15-minute fixed hold; independent overlapping observations; no inference of live profitability'}};
  if(head&&now-end<=10*MIN&&end>start){
    const lo=start-220*MIN;
    const raw=await q("SELECT open_time,d1_first_seen_ms,digest,payload FROM bob_candle_d1_revision_v1 WHERE source_key='biquote/1m' AND open_time>=? AND open_time<? AND d1_first_seen_ms IS NOT NULL ORDER BY open_time,d1_first_seen_ms,digest LIMIT 4000",[lo,end]);
    const m=new Map();
    for(const r of raw){
      if(m.has(r.open_time)||r.d1_first_seen_ms<r.open_time+MIN||r.d1_first_seen_ms>r.open_time+3*MIN||r.d1_first_seen_ms>now)continue;
      const p=JSON.parse(r.payload);
      if(p.instrument!=='XAU/USD'||p.openTime!==r.open_time||p.isOpen!==false||![p.open,p.high,p.low,p.close].every(num)||p.low>Math.min(p.open,p.close)||p.high<Math.max(p.open,p.close))continue;
      m.set(r.open_time,{...p,at:r.open_time,seen:r.d1_first_seen_ms,digest:r.digest});
    }
    report.candleEvidence={count:m.size,revisionRows:raw.length,capped:raw.length===4000,first:iso(Math.min(...m.keys())),last:iso(Math.max(...m.keys())),firstDigest:m.get(Math.min(...m.keys()))?.digest,lastDigest:m.get(Math.max(...m.keys()))?.digest};
    // As-of signals are generated only from consecutively available, completed candles.
    const signals=new Map(), learningSignals=new Map();let e20,e50,e12,e26,sig,n=0,prev;
    const ema=(a,b,k)=>a===undefined?b:a+(b-a)*2/(k+1);
    for(const c of [...m.values()].sort((a,b)=>a.at-b.at)){
      if(prev!==c.at-MIN){e20=e50=e12=e26=sig=undefined;n=0;}
      prev=c.at;n++;
      e20=ema(e20,c.close,20);e50=ema(e50,c.close,50);e12=ema(e12,c.close,12);e26=ema(e26,c.close,26);const macd=e12-e26;sig=ema(sig,macd,9);
      // Earliest entry is next open strictly after the 3-minute observation cutoff.
      if(n>=200){
        const dir=(a,b)=>a>b?'LONG':a<b?'SHORT':'WAIT', trend=dir(e20,e50), impulse=dir(macd,sig);
        const prior=m.get(c.at-15*MIN), momentum=prior?dir(c.close,prior.close):'WAIT';
        const both=trend===impulse?trend:'WAIT';
        signals.set(c.at+4*MIN,both);
        learningSignals.set(c.at+4*MIN,{trend,impulse,both,momentum});
      }
    }
    let list=null;try{list=JSON.parse(product?.payload??'null')}catch{}
    const validList=product?.day===day&&list?.scope==='handset-membership-model-only'&&list.realOrders===false&&list.executable===false&&t(list.listReferenceAt)<=now&&Array.isArray(list.items)&&list.items.length<=12;
    const snapshotAt=validList?Math.max(product.at,t(list.recordedAt)||0,list.lateCompletedAt||0,list.ownerRefresh?.at||0):NaN;
    const products=validList&&snapshotAt<=now?list.items.filter(i=>i.state==='intrinsic-only'&&i.currency==='EUR'&&i.termsBasis==='dated-issuer'&&i.termsDate===day&&['LONG','SHORT'].includes(i.basis?.direction)&&[i.basis.ko,i.basis.strike,i.basis.ratio,i.basis.usdEur].every(num)&&i.basis.usdEur<2&&Number.isFinite(t(i.goldAt))&&Number.isFinite(t(i.fxAt))&&Number.isFinite(t(i.fxEffectiveAt))&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=snapshotAt&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))-Math.min(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=15000):[];
    report.productEvidence={listReferenceAt:validList?list.listReferenceAt:null,snapshotAvailableAt:iso(snapshotAt),listed:validList?list.items.length:0,modelEligible:products.length,excluded:validList?list.items.filter(i=>!products.includes(i)).map(i=>({isin:i.isin,state:i.state})):[],completeOriginalList:false};
    // Frozen, non-overlapping 30-minute research opportunities. Never book or alter signals.
    // Every candidate shares an identical slot and pre-observed representative contract per direction.
    if(raw.length!==4000&&(currentDay.lastHour!==key||prevLearning?.hourKey!==key||currentDay.snapshotVersion!==1)){
      // Snapshot evidence is recorded on observation, never reconstructed from a later refresh.
      currentDay.snapshots=Array.isArray(currentDay.snapshots)?currentDay.snapshots:[];currentDay.snapshotVersion=1;
      if(!currentDay.snapshots.some(x=>x.hourKey===key))currentDay.snapshots.push({hourKey:key,knownAt:now,sourceAt:iso(snapshotAt),products:products.map(p=>({isin:p.isin,basis:p.basis}))});
      if(currentDay.snapshots.length>14)throw Error('learning snapshot budget');
      const done=new Set(currentDay.slots.map(s=>s.at)); const slots=[];
      for(let at=Math.ceil(start/STEP)*STEP;at+STEP<=end;at+=STEP){
        if(done.has(at))continue;
        const entry=m.get(at), feature=learningSignals.get(at), cs=[];
        for(let j=0;j<30;j++){const c=m.get(at+j*MIN);if(c)cs.push(c)}
        const row={at, sides:{}};
        const known=currentDay.snapshots.filter(x=>x.knownAt<at).at(-1);
        for(const side of ['LONG','SHORT']){
          const sign=side==='LONG'?1:-1;
          if(!feature||cs.length!==30||!entry){row.sides[side]={state:'source-gap'};continue;}
          if(!known){row.sides[side]={state:'product-not-yet-known'};continue;}
          // Lexicographic identity selection is fixed before observing any outcome.
          const product=known.products.filter(p=>p.basis.direction===side).sort((a,b)=>a.isin.localeCompare(b.isin)).find(p=>{
            const b=p.basis;
            if(!(sign*(entry.open-b.strike)>0&&sign*(entry.open-b.ko)>0))return false;
            for(let k=Math.floor(known.knownAt/MIN)*MIN;k<at;k+=MIN){const c=m.get(k);if(!c|| (sign===1?c.low<=b.ko:c.high>=b.ko))return false;}
            return true;
          });
          if(!product){row.sides[side]={state:'no-eligible-product'};continue;}
          const b=product.basis, price=g=>Math.max(0,sign*(g-b.strike)*b.ratio*b.usdEur);
          const hit=c=>sign===1?c.low<=b.ko:c.high>=b.ko;
          const a=price(entry.open);
          const net=(exit,stress)=>{const f=0.0055*stress,fee=1*stress,ask=a*(1+f),bid=exit*(1-f),qty=Math.floor((1000-fee)/ask);return qty>0?round(qty*(bid-ask)-2*fee):null;};
          const defs=[[feature.both,15],[feature.trend,15],[feature.impulse,15],[feature.momentum,15],[feature.both,30]];
          // No entry for a contrary or neutral signal; all candidates keep the common opportunity denominator.
          const results=defs.map(([direction,hold])=>{
            if(direction!==side)return {entered:false,net:0,stress:0,ko:false};
            const ko=cs.slice(0,hold).some(hit),exit=ko?0:price(cs[hold-1].close);return {entered:true,net:net(exit,1),stress:net(exit,2),ko};
          });
          if(results.some(r=>r.net===null||r.stress===null)){row.sides[side]={state:'model-size-gap'};continue;}
          row.sides[side]={state:'paired',isin:product.isin,snapshotAt:known.knownAt,firstDigest:entry.digest,lastDigest:cs.at(-1).digest,results};
        }
        slots.push(row);
      }
      currentDay.slots=currentDay.slots.concat(slots).sort((a,b)=>a.at-b.at);
      currentDay.lastHour=key;
      if(currentDay.slots.length>28)throw Error('learning daily slot budget');
      const dailyPayload=JSON.stringify(currentDay);
      if(dailyPayload.length>100000||reads>12000)throw Error('learning daily budget');
      // Each fixed slot is retained exactly once. Daily ring bounds storage to 120 calendar days.
      await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst-learning',?,?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at",[dayKey,now/1000,dailyPayload]);
      const records=(await q("SELECT key,payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning' AND key LIKE 'day-%' LIMIT 120")).map(r=>{try{return JSON.parse(r.payload)}catch{return null}}).filter(r=>r?.schema===LEARN&&Array.isArray(r.slots)&&r.day<day&&r.day>='2026-12-10').sort((a,b)=>a.day.localeCompare(b.day));
      const sum=(arr,idx)=>{const rows=arr.flatMap(x=>x.rows);const trades=rows.filter(r=>r.results[idx].entered);return {slots:rows.length,trades:trades.length,wins:trades.filter(r=>r.results[idx].net>0).length,losses:trades.filter(r=>r.results[idx].net<0).length,ko:trades.filter(r=>r.results[idx].ko).length,meanNet:rows.length?round(rows.reduce((n,r)=>n+r.results[idx].net,0)/rows.length):null,meanStress:rows.length?round(rows.reduce((n,r)=>n+r.results[idx].stress,0)/rows.length):null};};
      const enough=arr=>arr.length>=10&&arr.reduce((n,x)=>n+x.rows.length,0)>=100;
      const firstSufficient=arr=>{const x=[];for(const a of arr){x.push(a);if(enough(x))break}return x};
      const sides={};
      for(const side of ['LONG','SHORT']){
        const days=records.map(r=>({day:r.day,rows:r.slots.map(x=>x.sides[side]).filter(x=>x?.state==='paired'&&Array.isArray(x.results)&&x.results.length===CANDIDATES.length)})).filter(x=>x.rows.length>=4);
        const previous=prevLearning?.schema===LEARN?prevLearning.sides?.[side]:null;
        let frozen=previous?.frozen??null, final=previous?.final??null;
        const dev=firstSufficient(days.filter(x=>!frozen||x.day<=frozen.developmentEnd));
        const devStats=CANDIDATES.map((id,idx)=>({id,...sum(dev,idx)}));
        if(!frozen&&enough(dev)){
          const base=devStats[0],best=devStats.slice(1).filter(x=>x.trades>=30&&x.meanStress>0&&x.meanStress>base.meanStress).sort((a,b)=>b.meanStress-a.meanStress||a.id.localeCompare(b.id))[0]??base;
          frozen={selected:best.id,freezeDay:day,developmentStart:dev[0].day,developmentEnd:dev.at(-1).day,developmentDays:dev.length,development:devStats};
        }
        const hold=frozen?firstSufficient(days.filter(x=>x.day>frozen.freezeDay)):[];
        const idx=frozen?CANDIDATES.indexOf(frozen.selected):-1;
        if(!final&&frozen&&idx>=0&&enough(hold)){
          const chosen=sum(hold,idx),base=sum(hold,0);
          const deltas=hold.map(x=>x.rows.reduce((n,r)=>n+r.results[idx].stress-r.results[0].stress,0)/x.rows.length);
          const mean=deltas.reduce((a,b)=>a+b,0)/deltas.length;
          const sd=Math.sqrt(deltas.reduce((a,b)=>a+(b-mean)**2,0)/(deltas.length-1));
          const lower=mean-2.3*sd/Math.sqrt(deltas.length);
          const profitable=chosen.trades>=30&&chosen.meanStress>0&&idx!==0&&chosen.meanStress>base.meanStress&&lower>0;
          final={status:profitable?'historically-superior-model-candidate':'no-validated-superiority',selected:frozen.selected,holdoutStart:hold[0].day,holdoutEnd:hold.at(-1).day,holdoutDays:hold.length,selectedStats:chosen,baselineStats:base,meanDailyStressDifference:round(mean),conservativeLowerBound:round(lower),realTradingApproved:false};
        }
        const live=currentDay.slots.map(x=>x.sides[side]);
        sides[side]={phase:final?'holdout-complete':frozen?'holdout':'development',developmentDays:dev.length,developmentSlots:dev.reduce((n,x)=>n+x.rows.length,0),holdoutDays:hold.length,holdoutSlots:hold.reduce((n,x)=>n+x.rows.length,0),todayPaired:live.filter(x=>x.state==='paired').length,todayBlocked:live.filter(x=>x.state!=='paired').length,frozen,final};
      }
      learningSummary={schema:LEARN,hourKey:key,observedAt:iso(now),day,inputSnapshots:currentDay.snapshots.length,scope:'independent fixed 30-minute research slots; 15/30-minute holds; model-only',candidates:CANDIDATES,baseline:BASE,thresholds:{developmentDays:10,developmentSlots:100,holdoutDays:10,holdoutSlots:100,minimumTrades:30},costs:'0.5% half-spread + 5bp slippage each side, 1 EUR per order; doubled-cost stress; fixed FX; no actual broker quotes',modelOnly:true,realOrders:false,booking:false,renderCalls:0,sides};
      await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst-learning','latest',?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at",[now/1000,JSON.stringify(learningSummary)]);
      const back=(await q("SELECT payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning' AND key='latest'"))[0];
      if(back?.payload!==JSON.stringify(learningSummary))throw Error('learning readback mismatch');
    }
    v2Primary={m,rawLength:raw.length};
    const windows=[15,30,60,120,300].map(n=>({label:String(n)+'m',start:end-n*MIN})).concat({label:'session',start});
    report.windows=windows.map(w=>{
      if(w.start<start)return {label:w.label,status:'before-session'};
      const cs=[];for(let k=w.start;k<end;k+=MIN){const c=m.get(k);if(c)cs.push(c)}
      const expected=(end-w.start)/MIN;
      if(raw.length===4000||cs.length!==expected)return {label:w.label,status:'candle-gap',expected,available:cs.length};
      const items=products.map(i=>{
        const b=i.basis,sign=b.direction==='LONG'?1:-1;
        const price=g=>Math.max(0,sign*(g-b.strike)*b.ratio*b.usdEur);
        const knocked=c=>sign===1?c.low<=b.ko:c.high>=b.ko;
        const pnl=(entry,exit)=>{const ask=entry*1.0055,bid=exit*0.9945,qty=Math.floor(999/ask);return qty>0?qty*(bid-ask)-2:null};
        // Hindsight extrema candidates: lowest/highest prior entry opening and later closing, using current terms as a scenario.
        let best=null,lowest=null,terminated=false,worst=null,highest=null;
        for(const c of cs){
          if(terminated)break;
          const a=price(c.open),hit=knocked(c),z=hit?0:price(c.close);
          if(a>0&&sign*(c.open-b.ko)>0){if(!lowest||a<lowest.price)lowest={at:c.at,price:a};if(!highest||a>highest.price)highest={at:c.at,price:a};}
          if(lowest){const net=pnl(lowest.price,z);if(net!==null&&(!best||net>best.net))best={entryAt:iso(lowest.at),exitAt:iso(c.at+MIN),entry:round(lowest.price),exit:round(z),net};}
          if(highest){const net=pnl(highest.price,z);if(net!==null&&(!worst||net<worst.net))worst={entryAt:iso(highest.at),exitAt:iso(c.at+MIN),net};}
          if(hit)terminated=true;
        }
        // Causal strategy only after the observed product snapshot, never future terms.
        let count=0,wins=0,losses=0,flat=0,sum=0,ko=0,wait=0,blocked=0,missingSignal=0,active=true;
        // Do not resurrect a contract if prior post-snapshot barrier or data gap exists.
        for(let k=Math.floor(snapshotAt/MIN)*MIN;k<w.start;k+=MIN){const prior=m.get(k);if(!prior||knocked(prior)){active=false;break;}}
        for(let j=0;j<cs.length;j++){
          if(j>0&&knocked(cs[j-1])){active=false;break;}
          if(j+14>=cs.length)break;
          const c=cs[j];if(c.at<=snapshotAt||!active){blocked++;continue;}
          const d=signals.get(c.at);if(!d){missingSignal++;continue;}if(d!==b.direction){wait++;continue;}
          const a=price(c.open);if(!a||sign*(c.open-b.ko)<=0)continue;
          const hit=cs.slice(j,j+15).some(knocked);const z=hit?0:price(cs[j+14].close),net=pnl(a,z);if(net===null)continue;
          count++;sum+=net;if(hit)ko++;if(net>0)wins++;else if(net<0)losses++;else flat++;
        }
        return {isin:i.isin,direction:b.direction,model:'intrinsic-only constant FX; not broker quote',hindsight:{best:best?{...best,net:round(best.net)}:null,worst:worst?{...worst,net:round(worst.net)}:null,koDuringWindow:terminated},causal:{count,wins,losses,flat,ko,wait,blocked,missingSignal,meanNetEur:count?round(sum/count):null,warning:'overlapping research observations; not portfolio P&L or historical execution'}};
      });
      return {label:w.label,status:items.length?'evaluated':'product-gap',expected,available:cs.length,underlyingMovePct:round(100*(cs.at(-1).close/cs[0].open-1)),items};
    });
    const main=report.windows.find(w=>w.label==='60m');
    report.status=main?.status==='evaluated'?'evaluated':main?.status??'source-gap';
    report.summary={window60m:main?.status,availableMinutes:main?.available??0,eligibleProducts:products.length,causalObservations:main?.items?.reduce((a,i)=>a+i.causal.count,0)??0,lossObservations:main?.items?.reduce((a,i)=>a+i.causal.losses,0)??0,quoteEvidence:'model-only',assessedWindows:report.windows.filter(w=>w.status==='evaluated').length};
  }
  // V2 is a separate preregistered research cohort. Never retune V1 or book trades.
  async function researchV2(){
    if(priorV2?.hourKey===key&&oldV2?.lastHour===key&&priorV2?.operationalEvidence?.schema==='v2-hourly-proof-v1'&&priorV2?.otcModelEvidence?.schema==='owner-otc-model-v1')return priorV2;
    const ARMS=['ema-macd-15','ema-adx-dmi','macd-rsi','bollinger-break','fibonacci-trend','momentum-15','regime-adaptive','ema-macd-delay5','ema-macd-hold30','ema-macd-stop-take'];
    const REGIMES=['uptrend','downtrend','sideways','high-volatility'];
    const data=oldV2?.schema===V2&&oldV2.day===day?oldV2:{schema:V2,day,slots:[],snapshots:[]};
    const OWNER_MODEL='owner-screenshot-otc-model';
    const isOwnerModel=p=>p?.modelEvidence===OWNER_MODEL;
    const validOwnerModels=()=>Array.isArray(data.otcModels)?data.otcModels.filter(p=>p.modelEvidence===OWNER_MODEL&&p.day===day&&p.knownAt<=now&&p.validUntil>now&&p.researchOnly===true&&p.realOrders===false):[];
    const mergeOwner=(products,at)=>{const out=[...products];for(const p of validOwnerModels())if(p.knownAt<at&&!out.some(x=>x.isin===p.isin))out.push(p);return out;};
    // Only previously retained V1 observations of exact terms may seed V2.
    for(const snap of currentDay.snapshots??[])if(!data.snapshots.some(x=>x.knownAt===snap.knownAt)&&snap.knownAt<=now&&Array.isArray(snap.products)&&snap.products.length<=12)data.snapshots.push({...snap,products:mergeOwner(snap.products,snap.knownAt)});
    // If the original gold path failed, still retain a verified terms observation, never retroactively date it.
    if(!data.snapshots.some(s=>s.hourKey===key)){
      let packet=null;try{packet=JSON.parse(product?.payload??'null')}catch{}
      const valid=product?.day===day&&packet?.scope==='handset-membership-model-only'&&packet.realOrders===false&&packet.executable===false&&t(packet.listReferenceAt)<=now&&Array.isArray(packet.items)&&packet.items.length<=12;
      const available=valid?Math.max(product.at,t(packet.recordedAt)||0,packet.lateCompletedAt||0,packet.ownerRefresh?.at||0):NaN;
      const pp=valid&&available<=now?packet.items.filter(i=>i.state==='intrinsic-only'&&i.currency==='EUR'&&i.termsBasis==='dated-issuer'&&i.termsDate===day&&['LONG','SHORT'].includes(i.basis?.direction)&&[i.basis.ko,i.basis.strike,i.basis.ratio,i.basis.usdEur].every(num)&&i.basis.usdEur<2&&[t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt)].every(Number.isFinite)&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=available&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))-Math.min(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=15000).map(i=>({isin:i.isin,basis:i.basis})):[];
      data.snapshots.push({hourKey:key,knownAt:now,sourceAt:iso(available),products:mergeOwner(pp,now)});
    }
    data.snapshots.sort((a,b)=>a.knownAt-b.knownAt);
    if(data.snapshots.length>16)throw Error('V2 snapshot budget');
    // A private Classic receipt binds the dated issuer contract to the exact
    // original spot/FX pair actually used by a committed simulation minute.
    let longAnchor=null;
    try{
      const packet=JSON.parse(product?.payload??'null'),a=packet?.learningLongPair,r=packet?.modelTermsRecovery;
      const sha=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
      if(product.day===day&&packet.scope==='handset-membership-model-only'&&packet.executable===false&&packet.realOrders===false&&
         a?.schema==='classic-live-long-pair-v1'&&sha(a.receipt)&&a.receipt===r?.receipt&&sha(a.key)&&a.key===r.key&&
         sha(a.inputSha)&&sha(a.ledgerSha)&&a.fxSource==='BiQuote EUR/USD'&&num(a.gold)&&num(a.usdEur)&&a.usdEur<2&&
         ['https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz','https://xaus.com/api/v1/spot?compact=1','https://api.gold-api.com/price/XAU','https://api.gold-api.com/price/XAU/USD'].includes(a.goldSource)&&
         [a.observedAt,a.minute,a.fxAt,a.goldAt].every(Number.isSafeInteger)&&a.minute%MIN===0&&a.observedAt>=a.minute&&
         a.observedAt<a.minute+MIN&&a.observedAt<=now&&a.minute>=start&&t(packet.listReferenceAt)<=a.observedAt&&
         [a.fxAt,a.goldAt].every(x=>x<=a.observedAt&&a.observedAt-x<=MIN)&&Math.abs(a.fxAt-a.goldAt)<=15000&&
         Array.isArray(a.ids)&&a.ids.length===1){
        const isin=a.ids[0],v=r.terms?.[isin];
        if(/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(isin)&&packet.items?.some(i=>i.isin===isin&&i.state!=='excluded-swiss-dots')&&
           v?.contractClockVersion===2&&v.validBefore===null&&v.direction==='LONG'&&v.currency==='EUR'&&v.underlying==='XAU/USD'&&
           v.termsBasis==='dated-issuer'&&v.termsDate===day&&Number.isSafeInteger(v.checked)&&v.checked>=start&&v.checked<=Math.min(a.fxAt,a.goldAt)&&
           [v.ko,v.strike,v.ratio].every(num)&&v.ko>=v.strike&&a.gold>v.ko){
          longAnchor={isin,knownAt:a.observedAt,barrierFrom:v.checked,basis:{direction:'LONG',ko:v.ko,strike:v.strike,ratio:v.ratio,usdEur:a.usdEur,gold:a.gold}};
        }
      }
    }catch{/* Missing or malformed provenance leaves the regular selection in charge. */}
    const withLong=(known,at)=>{
      if(!longAnchor||longAnchor.knownAt>=at||known?.products.some(p=>p.isin===longAnchor.isin))return known;
      return {...known,knownAt:known?.knownAt??longAnchor.knownAt,products:[...(known?.products??[]),longAnchor]};
    };
    const end2=Math.floor((now-2*MIN)/MIN)*MIN;
    const primary=v2Primary?.rawLength<4000?v2Primary.m:new Map();
    // Owner explicitly allows OTC for product research; this does not alter verified-issuer or trade gates.
    // A screenshot model is anchored to an independently archived Gold minute, never a made-up issuer/FX quote.
    const ownerEvidence=await q("SELECT key,at,payload FROM bob_status_views_v1 WHERE name='backward-short-handset-evidence' ORDER BY at DESC LIMIT 4");
    data.otcModels=validOwnerModels();
    const rejected=[];let ownerList=null;try{ownerList=JSON.parse(product?.payload??'null')}catch{}
    const admitOwnerEvidence=row=>{
      if(data.otcModels.some(x=>x.evidenceKey===row.key))return false;
      let e;try{e=JSON.parse(row.payload)}catch{return false;}
      if(data.otcModels.some(x=>x.isin===e?.isin))return false;
      const at=t(e?.quoteDisplayedAt),received=t(e?.recordedAt),c=e?.contractDisplay,bar=primary.get(at);
      const sourceValid=(e?.schema==='owner-screenshot-short-proof-v1'&&e.source==='user-supplied DEGIRO screenshots'&&Array.isArray(e.originalEvidence)&&e.originalEvidence.length===2&&e.originalEvidence.every(x=>typeof x==='string'&&x.startsWith('libfile_')))||(e?.schema==='authorized-handset-short-proof-v1'&&e.source==='authorized normal DEGIRO handset observation'&&Array.isArray(e.originalEvidence)&&e.originalEvidence.length===3&&e.originalEvidence.slice(0,2).every(x=>typeof x==='string'&&x.startsWith('libfile_'))&&/^[a-f0-9]{64}$/.test(e.originalEvidence[2]));
      const valid=sourceValid&&e.scope==='displayed historical observation, research/calibration only'&&e.realOrders===false&&e.tradeApproved===false&&e.booking===false&&e.currency==='EUR'&&c?.type==='Gold Turbo Classic Put'&&c.direction==='SHORT'&&c.venue==='Societe Generale OTC'&&c.ratioDisplay==='10'&&num(c.barrierUSD)&&c.barrierUSD===c.strikeUSD&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(e.isin)&&product?.day===day&&ownerList?.items?.some(i=>i.isin===e.isin&&i.state!=='excluded-swiss-dots')&&num(e.bid)&&num(e.ask)&&e.ask>=e.bid&&(e.ask-e.bid)/e.bid<=.02&&e.quoteTimePrecision==='minute'&&Number.isFinite(at)&&at%MIN===0&&Number.isFinite(received)&&received>=at&&received<=now&&Math.abs(received-row.at*1000)<=1&&now-at<=30*MIN&&day===parts(at).year+'-'+parts(at).month+'-'+parts(at).day;
      // No source interpolation or late candle for this anchor; quote minute's range is an uncertainty band, not an exact spot.
      if(!valid||!bar||bar.seen>now||bar.high>=c.barrierUSD){rejected.push({key:row.key,state:'missing-or-invalid-anchor'});return false;}
      const expiry=/^\d{2}\/\d{2}\/\d{4}$/.test(c.evaluationDateDisplay)?Date.parse(c.evaluationDateDisplay.split('/').reverse().join('-')+'T00:00:00Z'):NaN;
      if(!(expiry>now)){rejected.push({key:row.key,state:'expiry-unconfirmed'});return false;}
      const midpoint=(e.bid+e.ask)/2,anchorGold=(bar.low+bar.high)/2,ratio=.1,coeff=midpoint/((c.strikeUSD-anchorGold)*ratio);
      const loCoeff=e.bid/((c.strikeUSD-bar.low)*ratio),hiCoeff=e.ask/((c.strikeUSD-bar.high)*ratio);
      if(![coeff,loCoeff,hiCoeff].every(x=>Number.isFinite(x)&&x>=.65&&x<=1.35)||(hiCoeff-loCoeff)/coeff>.08){rejected.push({key:row.key,state:'anchor-uncertainty-too-high'});return false;}
      const validUntil=Math.min(start+14*HOUR,expiry,at+14*HOUR);
      const m={isin:e.isin,day,evidenceKey:row.key,anchorSource:e.source,knownAt:now,anchorAt:at,validUntil,modelEvidence:OWNER_MODEL,researchOnly:true,realOrders:false,issuerTermsVerified:false,brokerVenueObserved:true,ownerAllowsOtc:true,executionVerified:false,basis:{direction:'SHORT',ko:c.barrierUSD,strike:c.strikeUSD,ratio,usdEur:coeff,gold:anchorGold},calibration:{quoteMinute:iso(at),bid:e.bid,ask:e.ask,anchorGold,anchorLow:bar.low,anchorHigh:bar.high,coefficient:coeff,coefficientLow:loCoeff,coefficientHigh:hiCoeff,goldDigest:bar.digest,firstSeen:iso(bar.seen),scope:'fitted effective coefficient; not observed FX or issuer terms'}};
      data.otcModels.push(m);
      const latest=data.snapshots.at(-1);if(latest&&!latest.products.some(p=>p.isin===m.isin))data.snapshots.push({hourKey:key,knownAt:now,sourceAt:iso(received),products:[...latest.products,m]});
      return true;
    };
    for(const row of ownerEvidence)admitOwnerEvidence(row);
    // On subsequent days, reuse a genuine normal handset read, not a fabricated screenshot.
    // The prior owner image is only an identity/terms template; new displayed prices and clocks must come from the actual read.
    if(!data.otcModels.length){
      try{
        const templates=ownerEvidence.map(row=>{try{return JSON.parse(row.payload)}catch{return null}}).filter(e=>e?.schema==='owner-screenshot-short-proof-v1'&&e.source==='user-supplied DEGIRO screenshots'&&e.tradeApproved===false&&e.realOrders===false&&e.contractDisplay?.type==='Gold Turbo Classic Put'&&e.contractDisplay?.direction==='SHORT'&&e.contractDisplay?.venue==='Societe Generale OTC'&&Array.isArray(e.originalEvidence)&&e.originalEvidence.length===2);
        // One bounded read of existing normal receipts. A later unrelated or malformed run cannot hide an earlier fresh matching receipt.
        const rows=templates.length?await q("SELECT digest,payload FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 4"):[];
        for(const row of rows){
          if(data.otcModels.length)break;
          try{
            if(row&&typeof row.payload==='string'&&row.payload.length<=250000&&/^[a-f0-9]{64}$/.test(row.digest)){
              const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(row.payload))),b=>b.toString(16).padStart(2,'0')).join('');
              const r=JSON.parse(row.payload),rt=t(r.receivedAt),lt=t(r.originalList?.uploadedAt);
              if(h===row.digest&&r.scope==='unverified-app-observations-not-market-inputs'&&r.realOrders===false&&r.tradeApproved===false&&Array.isArray(r.isins)&&Array.isArray(r.results)&&Number.isFinite(rt)&&rt<=now&&now-rt<=30*MIN&&Number.isFinite(lt)&&lt<=rt&&day===parts(lt).year+'-'+parts(lt).month+'-'+parts(lt).day){
                const localMinute=new Intl.DateTimeFormat('en-GB',{timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
                const decimal=x=>typeof x==='string'&&/^\d+(?:[,.]\d+)?$/.test(x)?Number(x.replace(',','.')):NaN;
                for(const temp of templates){
                  const item=r.results.find(i=>i.isin===temp.isin&&i.matchedCurrentList===true&&r.isins.includes(i.isin)),o=item?.observation,f=o?.fields,obs=t(o?.observedAt);
                  const c=temp.contractDisplay;
                  if(!item||!f||o.source!=='DEGIRO-App'||o.tradeApproved!==false||o.executable!==false||!Number.isFinite(obs)||obs<lt||obs>rt||rt-obs>10*MIN||day!==parts(obs).year+'-'+parts(obs).month+'-'+parts(obs).day||String(f.Handelsplatz).toUpperCase()!=='SOCIETE GENERALE OTC'||f['Währung']!=='EUR'||decimal(f['KO-Schwelle'])!==c.barrierUSD||decimal(f.Basispreis)!==c.strikeUSD||String(f.Bv)!==c.ratioDisplay)continue;
                  const pp=Object.fromEntries(localMinute.formatToParts(obs).map(x=>[x.type,x.value])),display=pp.day+'/'+pp.month+'/'+pp.year+' '+pp.hour+':'+pp.minute;
                  if(f.Anzeigezeit!==display)continue;
                  const bid=decimal(f.Geld),ask=decimal(f.Brief);
                  if(!num(bid)||!num(ask)||ask<bid||(ask-bid)/bid>.02)continue;
                  const evidence={schema:'authorized-handset-short-proof-v1',isin:temp.isin,source:'authorized normal DEGIRO handset observation',quoteDisplayedAt:iso(Math.floor(obs/MIN)*MIN),recordedAt:iso(rt),quoteTimePrecision:'minute',currency:'EUR',bid,ask,contractDisplay:c,originalEvidence:[...temp.originalEvidence,row.digest],scope:'displayed historical observation, research/calibration only',tradeApproved:false,realOrders:false,booking:false};
                  if(admitOwnerEvidence({key:'handset-'+row.digest,at:rt/1000,payload:JSON.stringify(evidence)}))break;
                }
              }
            }
          }catch{/* malformed receipt cannot hide another bounded original */}
        }
      }catch{/* missing read is not permission to reconstruct it */}
    }
    data.snapshots.sort((a,b)=>a.knownAt-b.knownAt);
    if(data.snapshots.length>16||data.otcModels.length>4)throw Error('owner-model snapshot budget');
    const otcModelEvidence={schema:'owner-otc-model-v1',venuePolicy:'owner allows OTC product research',models:data.otcModels.map(m=>({isin:m.isin,knownAt:iso(m.knownAt),validUntil:iso(m.validUntil),calibration:m.calibration,anchorSource:m.anchorSource??'user-supplied DEGIRO screenshots',issuerTermsVerified:false,executionVerified:false})),rejected,realOrders:false};

    const parseSource=(rows,causal)=>{const map=new Map();for(const r of rows){
      if(map.has(r.open_time)||r.d1_first_seen_ms<r.open_time+MIN||r.d1_first_seen_ms>now||(causal&&r.d1_first_seen_ms>r.open_time+3*MIN))continue;
      let p;try{p=JSON.parse(r.payload)}catch{continue}
      if(p.instrument!=='XAU/USD'||p.openTime!==r.open_time||p.isOpen!==false||![p.open,p.high,p.low,p.close].every(num)||p.low>Math.min(p.open,p.close)||p.high<Math.max(p.open,p.close))continue;
      map.set(r.open_time,{...p,at:r.open_time,digest:r.digest,seen:r.d1_first_seen_ms});
    }return map};
    // Indicators use a contiguous causal signal history ending before the entry clock.
    const features=series=>{
      const out=new Map(), bars=[], atrs=[];let last,ema20,ema50,ema12,ema26,macdSignal,atr,upDm,downDm,adx,gain,loss,n=0;
      const ema=(a,b,k)=>a===undefined?b:a+(b-a)*2/(k+1), w=(a,b)=>a===undefined?b:(13*a+b)/14, dir=(a,b)=>a>b?'LONG':a<b?'SHORT':'WAIT';
      for(const c of [...series.values()].sort((a,b)=>a.at-b.at)){
        if(!last||last.at+MIN!==c.at){bars.length=atrs.length=0;ema20=ema50=ema12=ema26=macdSignal=atr=upDm=downDm=adx=gain=loss=undefined;n=0;last=null;}
        const tr=last?Math.max(c.high-c.low,Math.abs(c.high-last.close),Math.abs(c.low-last.close)):c.high-c.low;
        const up=last?c.high-last.high:0,down=last?last.low-c.low:0,change=last?c.close-last.close:0;
        atr=w(atr,tr);upDm=w(upDm,up>0&&up>down?up:0);downDm=w(downDm,down>0&&down>up?down:0);gain=w(gain,Math.max(0,change));loss=w(loss,Math.max(0,-change));
        const dmi=dir(upDm,downDm),dx=upDm+downDm>0?100*Math.abs(upDm-downDm)/(upDm+downDm):0;adx=w(adx,dx);
        ema20=ema(ema20,c.close,20);ema50=ema(ema50,c.close,50);ema12=ema(ema12,c.close,12);ema26=ema(ema26,c.close,26);const macd=ema12-ema26;macdSignal=ema(macdSignal,macd,9);
        n++;
        if(n>=200&&bars.length>=60&&atrs.length>=60){
          const trend=dir(ema20,ema50),impulse=dir(macd,macdSignal),both=trend===impulse?trend:'WAIT',rsi=gain+loss>0?100*gain/(gain+loss):50;
          const a20=bars.slice(-20).map(x=>x.close),mu=a20.reduce((a,b)=>a+b,0)/20,sd=Math.sqrt(a20.reduce((a,b)=>a+(b-mu)**2,0)/20);
          const bb=sd>0?(c.close>mu+2*sd?'LONG':c.close<mu-2*sd?'SHORT':'WAIT'):'WAIT',high=Math.max(...bars.map(x=>x.high)),low=Math.min(...bars.map(x=>x.low));
          const fib=high>low&&(c.close-low)/(high-low)>=.382&&(c.close-low)/(high-low)<=.618?trend:'WAIT';
          const med=[...atrs].sort((a,b)=>a-b)[30],vol=med>0?atr/med:1;
          const regime=vol>=1.5?'high-volatility':adx>=25&&dmi===trend?(trend==='LONG'?'uptrend':trend==='SHORT'?'downtrend':'sideways'):'sideways';
          out.set(c.at+4*MIN,{both,trend,impulse,adx,dmi,rsi,bb,fib,momentum:dir(c.close,bars.at(-15).close),regime,vol});
        }
        bars.push(c);if(bars.length>60)bars.shift();atrs.push(atr);if(atrs.length>60)atrs.shift();last=c;
      }return out;
    };
    const pf=features(primary);
    const slots=new Map(data.slots.map(x=>[x.at,x]));
    const hasWindow=(series,at)=>{for(let j=0;j<30;j++)if(!series.has(at+j*MIN))return false;return true};
    const missingLast=[];for(let at=Math.max(start,end2-60*MIN);at<end2;at+=MIN)if(!primary.has(at))missingLast.push(at);
    // Query existing independent archival provider only when primary continuity has a gap.
    const needsBackup=missingLast.length>0||[...Array(Math.max(0,Math.floor((end2-start)/STEP))).keys()].some(i=>{const at=start+i*STEP,o=slots.get(at);return (!o||o.source==='gap')&&data.snapshots.some(s=>s.knownAt<at)&&(!pf.has(at)||!hasWindow(primary,at))});
    let altCausal=new Map(),altDescriptive=new Map(),af=new Map(),backupRead=false;
    if(needsBackup&&reads<9000){
      const rr=await q("SELECT open_time,d1_first_seen_ms,digest,payload FROM bob_candle_d1_revision_v1 WHERE source_key='xaus/1m' AND open_time>=? AND open_time<? AND d1_first_seen_ms IS NOT NULL ORDER BY open_time,d1_first_seen_ms,digest LIMIT 4000",[start-220*MIN,end2]);backupRead=true;
      if(rr.length<4000){altCausal=parseSource(rr,true);altDescriptive=parseSource(rr,false);af=features(altCausal)}
    }
    // Estimates are retrospective close-only interpolation, never fabricated OHLC or causal input.
    const recovery={primaryMissing60m:missingLast.length,backupRead,originalBackupCloses:[],estimatedCloses:[],unresolved:0};
    for(const at of missingLast){
      const real=altDescriptive.get(at);
      if(real){if(recovery.originalBackupCloses.length<60)recovery.originalBackupCloses.push({at,close:real.close,firstSeen:real.seen,source:'xaus/1m',causalEligible:altCausal.has(at)});continue}
      let left=null,right=null;for(let j=1;j<=4;j++){if(!left&&primary.has(at-j*MIN))left=primary.get(at-j*MIN);if(!right&&primary.has(at+j*MIN))right=primary.get(at+j*MIN);}
      if(left&&right&&(right.at-left.at)/MIN<=4){recovery.estimatedCloses.push({at,close:round(left.close+(right.close-left.close)*(at-left.at)/(right.at-left.at)),source:'retrospective-linear-estimate',causalEligible:false});}
      else recovery.unresolved++;
    }
    const model=(series,at,b,hold,stop=false)=>{
      const sign=b.direction==='LONG'?1:-1, price=g=>Math.max(0,sign*(g-b.strike)*b.ratio*b.usdEur), ko=c=>sign===1?c.low<=b.ko:c.high>=b.ko;
      const c=series.get(at);if(!c||!(sign*(c.open-b.strike)>0&&sign*(c.open-b.ko)>0))return null;
      const a=price(c.open),pnl=(z,stress)=>{const f=.0055*stress,fee=stress,ask=a*(1+f),bid=z*(1-f),qty=Math.floor((1000-fee)/ask);return qty>0?round(qty*(bid-ask)-2*fee):null};
      let z=null,hit=false,exit='time';
      for(let j=0;j<hold;j++){
        const x=series.get(at+j*MIN);if(!x)return null;
        // Conservative within-bar ambiguity: KO takes precedence; stop before target.
        if(ko(x)){z=0;hit=true;exit='ko';break;}
        if(stop){const low=price(sign===1?x.low:x.high),high=price(sign===1?x.high:x.low);
          if(low<=a*.98){z=Math.min(a*.98,price(x.open));exit='stop';break;}
          if(high>=a*1.04){z=a*1.04;exit='target';break;}}
        if(j===hold-1)z=price(x.close);
      }
      const n=pnl(z,1),s=pnl(z,2);return n===null||s===null?null:{e:1,n,s,k:hit?1:0,exit};
    };
    const wait=()=>({e:0,n:0,s:0,k:0,exit:'wait'});
    const armDefs=f=>{
      const adx=f.adx>=25&&f.trend===f.dmi?f.trend:'WAIT',rsi=f.impulse==='LONG'&&f.rsi>=50&&f.rsi<=70?'LONG':f.impulse==='SHORT'&&f.rsi<=50&&f.rsi>=30?'SHORT':'WAIT';
      const adapt=['uptrend','downtrend'].includes(f.regime)?adx:'WAIT';
      return [[f.both,0,15,false],[adx,0,15,false],[rsi,0,15,false],[f.bb,0,15,false],[f.fib,0,15,false],[f.momentum,0,15,false],[adapt,0,15,false],[f.both,5,15,false],[f.both,0,30,false],[f.both,0,15,true]];
    };
    // A separate receipt for the currently open slot: proves the ten decision paths
    // on available original data without pretending that exits or completed cases exist.
    const openAt=Math.floor(end2/STEP)*STEP, openKnown=withLong(data.snapshots.filter(x=>x.knownAt<openAt).at(-1),openAt);
    const openSource=pf.has(openAt)&&primary.has(openAt)?'biquote/1m':af.has(openAt)&&altCausal.has(openAt)?'xaus/1m':null;
    const openSeries=openSource==='biquote/1m'?primary:altCausal, openFeatures=(openSource==='biquote/1m'?pf:af).get(openAt), openC=openSeries.get(openAt);
    const openReceipt={schema:'v2-decision-receipt-v1',observedAt:iso(now),slotStart:iso(openAt),plannedEnd:iso(openAt+STEP),scope:'as-of original historical signal evaluation; open window, not completed outcome',source:openSource,regime:openFeatures?.regime??null,realOrders:false,booking:false,arms:[]};
    for(const side of ['LONG','SHORT']){
      const sign=side==='LONG'?1:-1;
      let eligible=null;
      if(openKnown&&openC&&openFeatures)eligible=openKnown.products.filter(p=>p.basis.direction===side&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(p.isin)).sort((a,b)=>Number(isOwnerModel(a))-Number(isOwnerModel(b))||a.isin.localeCompare(b.isin)).find(p=>{
        const b=p.basis;if(isOwnerModel(p)&&(openSource!=='biquote/1m'||p.validUntil<=openAt||p.knownAt>=openAt))return false;if(!(sign*(openC.open-b.strike)>0&&sign*(openC.open-b.ko)>0))return false;
        for(let k=Math.floor((isOwnerModel(p)?p.anchorAt:(p.barrierFrom??openKnown.knownAt))/MIN)*MIN;k<openAt;k+=MIN){const c=openSeries.get(k);if(!c||(sign===1?c.low<=b.ko:c.high>=b.ko))return false;}return true;
      });
      const decisions=openFeatures?armDefs(openFeatures):[];
      const states=ARMS.map((arm,i)=>({arm,signal:decisions[i]?.[0]??null,state:!openFeatures||!openC?'source-gap':!openKnown?'product-not-yet-known':!eligible?'no-eligible-product':decisions[i][0]!==side?'wait':decisions[i][1]?'delay-condition-open':'model-entry-condition'}));
      openReceipt.arms.push({side,indicatorPathsComputed:decisions.length,eligibleProduct:eligible?.isin??null,modelEvidence:eligible?(isOwnerModel(eligible)?OWNER_MODEL:'issuer-terms-model'):null,productKnownAt:eligible?iso(eligible.knownAt??openKnown.knownAt):null,states});
    }

    for(let at=Math.ceil(start/STEP)*STEP;at+STEP<=end2;at+=STEP){
      const existing=slots.get(at);if(existing&&existing.source!=='gap')continue;
      const known=withLong(data.snapshots.filter(x=>x.knownAt<at).at(-1),at);
      const source=pf.has(at)&&hasWindow(primary,at)?'biquote/1m':af.has(at)&&hasWindow(altCausal,at)?'xaus/1m':'gap';
      const series=source==='biquote/1m'?primary:altCausal, fs=source==='biquote/1m'?pf:af;
      const f=fs.get(at), row={at,source,regime:f?.regime??null,sides:{}};
      for(const side of ['LONG','SHORT']){
        if(!known){row.sides[side]={state:'product-not-yet-known'};continue;}
        if(!f||source==='gap'){row.sides[side]={state:'source-gap'};continue;}
        const sign=side==='LONG'?1:-1, entry=series.get(at);
        const eligible=known.products.filter(p=>p.basis.direction===side&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(p.isin)).filter(p=>{
          const b=p.basis;if(isOwnerModel(p)&&(source!=='biquote/1m'||p.validUntil<at+STEP||p.knownAt>=at))return false;if(!(sign*(entry.open-b.strike)>0&&sign*(entry.open-b.ko)>0))return false;
          for(let k=Math.floor((isOwnerModel(p)?p.anchorAt:(p.barrierFrom??known.knownAt))/MIN)*MIN;k<at;k+=MIN){const c=series.get(k);if(!c||(sign===1?c.low<=b.ko:c.high>=b.ko))return false;}return true;
        }).sort((a,b)=>Number(isOwnerModel(a))-Number(isOwnerModel(b))||a.isin.localeCompare(b.isin));
        if(!eligible.length){row.sides[side]={state:'no-eligible-product'};continue;}
        const p=eligible[0],b=p.basis,benchmark=model(series,at,b,15);
        if(!benchmark){row.sides[side]={state:'model-size-gap'};continue;}
        const defs=armDefs(f);
        let invalid=false;
        const results=defs.map(([d,delay,hold,stop])=>{
          if(d!==side)return wait();
          if(delay&&(fs.get(at+delay*MIN)?.both!==side||Array.from({length:delay},(_,i)=>series.get(at+i*MIN)).some(c=>!c||(sign===1?c.low<=b.ko:c.high>=b.ko))))return {...wait(),exit:'delay-blocked'};
          const x=model(series,at+delay*MIN,b,hold,stop);if(!x){invalid=true;return wait()}return x;
        });
        if(invalid){row.sides[side]={state:'model-size-gap'};continue;}
        // Same clock/signal, two observed contracts, one factor: barrier distance.
        const ranked=eligible.filter(z=>isOwnerModel(z)===isOwnerModel(p)).map(z=>({p:z,d:Math.abs(entry.open-z.basis.ko)/entry.open,leverage:entry.open/Math.abs(entry.open-z.basis.strike)})).sort((a,b)=>a.d-b.d||a.p.isin.localeCompare(b.p.isin));
        let risk=null;if(ranked.length>=2&&ranked[0].d<ranked.at(-1).d&&f.both===side){
          const near=ranked[0],far=ranked.at(-1),a=model(series,at,near.p.basis,15),z=model(series,at,far.p.basis,15);
          if(a&&z)risk={near:{distancePct:round(100*near.d),leverageProxy:round(near.leverage),...a},far:{distancePct:round(100*far.d),leverageProxy:round(far.leverage),...z}};
        }
        row.sides[side]={state:'paired',isin:p.isin,modelEvidence:isOwnerModel(p)?OWNER_MODEL:'issuer-terms-model',knownAt:p.knownAt??known.knownAt,firstDigest:entry.digest,lastDigest:series.get(at+29*MIN).digest,results,benchmark,risk};
      }
      slots.set(at,row);
    }
    data.slots=[...slots.values()].sort((a,b)=>a.at-b.at);data.lastHour=key;data.recovery=recovery;data.openReceipt=openReceipt;
    // Same-hour migration/repair may improve a receipt, but never create duplicate hourly evidence.
    const hourEpoch=Math.floor(now/HOUR);
    const oldHours=Array.isArray(data.hourReceipts)?data.hourReceipts:[];
    const hourProof={fullPair:true,hourEpoch,hourKey:key,observedAt:iso(now),source:openReceipt.source,regime:openReceipt.regime,recoveryMissing:recovery.primaryMissing60m,unresolved:recovery.unresolved,sides:{}};
    for(const side of ['LONG','SHORT']){
      const d=openReceipt.arms.find(x=>x.side===side);
      // Exactly two adjacent, completed half-hours. Never carry a partial receipt forward.
      const expected=[openAt-HOUR,openAt-STEP];
      const closed=expected.map(at=>slots.get(at)?.sides?.[side]);
      const complete=expected.every((at,i)=>{
        const x=closed[i];
        return at>=start&&at+STEP<=end2&&x?.state==='paired'&&
          Number.isSafeInteger(x.knownAt)&&x.knownAt>=start&&x.knownAt<at&&
          x.modelEvidence===d?.modelEvidence&&[OWNER_MODEL,'issuer-terms-model'].includes(x.modelEvidence)&&
          Array.isArray(x.results)&&x.results.length===ARMS.length&&
          x.results.every(r=>Number.isFinite(r?.n)&&Number.isFinite(r?.s)&&[0,1].includes(r?.e));
      });
      const modelClosedTimes=complete?expected:[];
      const closedTimes=complete&&d.modelEvidence==='issuer-terms-model'?expected:[];
      const indicators=d?.indicatorPathsComputed??0, researchProductKnown=typeof d?.eligibleProduct==='string', productKnown=researchProductKnown&&d.modelEvidence!==OWNER_MODEL;
      hourProof.sides[side]={indicators,productKnown,researchProductKnown,modelEvidence:d?.modelEvidence??null,modelClosedTimes,researchStatus:indicators===ARMS.length&&researchProductKnown&&modelClosedTimes.length>0&&recovery.unresolved===0?'complete':!researchProductKnown?'product-gap':'waiting-slot',closedTimes,allArms:closedTimes.length>0?ARMS.length:0,
        status:indicators===ARMS.length&&productKnown&&closedTimes.length>0&&recovery.unresolved===0?'complete':indicators!==ARMS.length||recovery.unresolved>0?'source-gap':!productKnown?'product-gap':'waiting-slot'};
    }
    data.hourReceipts=oldHours.filter(x=>x.hourEpoch!==hourEpoch).concat(hourProof).sort((a,b)=>a.hourEpoch-b.hourEpoch);
    if(data.hourReceipts.length>14)throw Error('hour proof budget');
    const operationalEvidence={schema:'v2-hourly-proof-v1',requiredConsecutiveHours:3,observedAt:iso(now),hoursRecorded:data.hourReceipts.length,sides:{}};
    for(const side of ['LONG','SHORT']){
      const count=model=>{
        let n=0;
        for(const h of [...data.hourReceipts].reverse()){
          const receipt=h.sides?.[side],times=model?receipt?.modelClosedTimes:receipt?.closedTimes;
          const end=openAt-n*HOUR;
          if(h.hourEpoch!==hourEpoch-n||h.fullPair!==true||
             (model?receipt?.researchStatus:receipt?.status)!=='complete'||
             receipt.modelEvidence!==hourProof.sides[side].modelEvidence||
             times?.length!==2||times[0]!==end-HOUR||times[1]!==end-STEP)break;
          n++;
        }
        return n;
      };
      const streak=count(false),modelStreak=count(true);
      operationalEvidence.sides[side]={current:hourProof.sides[side],consecutiveCompleteHours:streak,status:streak>=3?'three-hour-verified':'not-yet-verified',researchModelConsecutiveHours:modelStreak,researchModelStatus:modelStreak>=3?'three-hour-model-verified':'not-yet-verified'};
    }
    operationalEvidence.allDirectionsVerified=Object.values(operationalEvidence.sides).every(x=>x.status==='three-hour-verified');
    operationalEvidence.researchModelAllDirectionsVerified=Object.values(operationalEvidence.sides).every(x=>x.researchModelStatus==='three-hour-model-verified');
    operationalEvidence.realOrders=false;operationalEvidence.booking=false;
    const daily=JSON.stringify(data);if(data.slots.length>28||daily.length>100000||reads>12000)throw Error('V2 daily budget');
    await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst-learning-v2',?,?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at",[dayKey,now/1000,daily]);
    const records=(await q("SELECT key,payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning-v2' AND key LIKE 'day-%' LIMIT 120")).map(r=>{try{return JSON.parse(r.payload)}catch{return null}}).filter(r=>r?.schema===V2&&Array.isArray(r.slots)&&r.day<day&&r.day>='2026-12-10').sort((a,b)=>a.day.localeCompare(b.day));
    const enough=a=>a.length>=10&&a.reduce((n,x)=>n+x.rows.length,0)>=100;
    const take=a=>{const z=[];for(const d of a){z.push(d);if(enough(z))break}return z};
    const stats=(a,i)=>{const rows=a.flatMap(d=>d.rows),results=rows.map(r=>r.results[i]),trades=results.filter(x=>x.e);return {slots:rows.length,trades:trades.length,wins:trades.filter(x=>x.n>0).length,losses:trades.filter(x=>x.n<0).length,ko:trades.filter(x=>x.k).length,meanNet:rows.length?round(results.reduce((n,x)=>n+x.n,0)/rows.length):null,meanStress:rows.length?round(results.reduce((n,x)=>n+x.s,0)/rows.length):null,missedProfit:rows.filter(r=>r.results[i].exit==='wait'&&r.benchmark.s>0).length,avoidedLoss:rows.filter(r=>r.results[i].exit==='wait'&&r.benchmark.s<0).length}};
    const lower=(days,i)=>{const d=days.map(x=>x.rows.reduce((a,r)=>a+r.results[i].s-r.results[0].s,0)/x.rows.length),mean=d.reduce((a,b)=>a+b,0)/d.length,sd=Math.sqrt(d.reduce((a,b)=>a+(b-mean)**2,0)/(d.length-1));return round(mean-2.3*sd/Math.sqrt(d.length))};
    const cohorts={};
    for(const side of ['LONG','SHORT'])for(const regime of REGIMES){
      const id=side+'/'+regime,prior=priorV2?.schema===V2?priorV2.cohorts?.[id]:null;
      let cycleStart=prior?.cycleStart??'2026-12-10',frozen=prior?.frozen??null,final=prior?.final??null,history=prior?.history??[],drift=prior?.drift??null;
      // A completed negative test or confirmed drift starts a new, fresh cohort only on a later day.
      const resetDay=drift?.status==='degraded'?drift.detectedDay:final?.status==='no-validated-superiority'?final.reportDay:null;
      if(resetDay&&day>resetDay){history=history.concat({cycleStart,frozen:frozen?{arm:frozen.arm,freezeDay:frozen.freezeDay,devEnd:frozen.devEnd}:null,final,drift}).slice(-4);cycleStart=day;frozen=final=drift=null;}
      const days=records.filter(r=>r.day>=cycleStart).map(r=>({day:r.day,rows:r.slots.filter(x=>x.regime===regime&&x.sides[side]?.state==='paired').map(x=>x.sides[side]).filter(x=>x.results?.length===ARMS.length&&x.benchmark&&!isOwnerModel(x))})).filter(x=>x.rows.length>=2);
      const dev=take(days.filter(x=>!frozen||x.day<=frozen.devEnd)),ds=ARMS.map((arm,i)=>({arm,...stats(dev,i)}));
      if(!frozen&&enough(dev)){const best=ds.slice(1).filter(x=>x.trades>=30&&x.meanStress>0&&x.meanStress>ds[0].meanStress).sort((a,b)=>b.meanStress-a.meanStress||a.arm.localeCompare(b.arm))[0]??ds[0];frozen={arm:best.arm,freezeDay:day,devEnd:dev.at(-1).day,development:ds};}
      const i=frozen?ARMS.indexOf(frozen.arm):-1,hold=frozen?take(days.filter(x=>x.day>frozen.freezeDay)):[];
      if(!final&&i>=0&&enough(hold)){const selected=stats(hold,i),baseline=stats(hold,0),bound=lower(hold,i),pass=i!==0&&selected.trades>=30&&selected.meanStress>0&&selected.meanStress>baseline.meanStress&&bound>0;
        final={status:pass?'historically-superior-model-candidate':'no-validated-superiority',arm:frozen.arm,reportDay:day,holdoutEnd:hold.at(-1).day,holdoutDays:hold.length,selected,baseline,conservativeDailyDifferenceLowerBound:bound,realTradingApproved:false};}
      if(final?.status==='historically-superior-model-candidate'&&i>=0){
        const monitor=days.filter(x=>x.day>final.reportDay).slice(-10),a=stats(monitor,i),b=stats(monitor,0);
        if(monitor.length>=5&&a.slots>=40){const bad=a.meanStress<=0||a.meanStress<b.meanStress;drift={status:bad?'degraded':'stable-in-recent-model-sample',sampleDays:monitor.length,selected:a,baseline:b,detectedDay:bad?day:null};}
      }
      const live=data.slots.filter(x=>x.regime===regime&&x.sides[side]?.state==='paired').map(x=>x.sides[side]).filter(x=>!isOwnerModel(x));
      cohorts[id]={cycleStart,phase:final?'holdout-complete':frozen?'holdout':'development',devDays:dev.length,devSlots:dev.reduce((n,x)=>n+x.rows.length,0),holdoutDays:hold.length,holdoutSlots:hold.reduce((n,x)=>n+x.rows.length,0),todayPaired:live.length,frozen,final,drift,history};
    }
    const today={};
    for(const side of ['LONG','SHORT']){
      const r=data.slots.map(x=>x.sides[side]),valid=r.filter(x=>x.state==='paired'),risk=valid.filter(x=>x.risk).map(x=>x.risk),reasons={};
      for(const z of r)reasons[z.state]=(reasons[z.state]??0)+1;
      today[side]={states:reasons,strictPaired:valid.filter(x=>!isOwnerModel(x)).length,ownerModelPaired:valid.filter(isOwnerModel).length,ownerModelArms:ARMS.map((arm,i)=>({arm,...stats([{rows:valid.filter(isOwnerModel)}],i)})),arms:ARMS.map((arm,i)=>({arm,...stats([{rows:valid.filter(x=>!isOwnerModel(x))}],i)})),risk:{paired:risk.length,nearMeanStress:risk.length?round(risk.reduce((a,x)=>a+x.near.s,0)/risk.length):null,farMeanStress:risk.length?round(risk.reduce((a,x)=>a+x.far.s,0)/risk.length):null,nearKo:risk.filter(x=>x.near.k).length,farKo:risk.filter(x=>x.far.k).length}};
    }
    const ownerResearch={scope:'separate owner-clock quote-anchored SHORT model research; never qualifies issuer/early-warning gates',regimes:{}};
    for(const regime of REGIMES){
      const historical=records.map(r=>({day:r.day,rows:r.slots.filter(x=>x.regime===regime&&x.sides.SHORT?.state==='paired'&&isOwnerModel(x.sides.SHORT)).map(x=>x.sides.SHORT)})).filter(x=>x.rows.length);
      const current=data.slots.filter(x=>x.regime===regime&&x.sides.SHORT?.state==='paired'&&isOwnerModel(x.sides.SHORT)).map(x=>x.sides.SHORT);
      const all=historical.concat({day,rows:current});
      ownerResearch.regimes[regime]={days:all.filter(x=>x.rows.length).length,slots:all.reduce((n,x)=>n+x.rows.length,0),arms:ARMS.map((arm,i)=>({arm,...stats(all,i)})),researchPromotion:false};
    }
    const result={schema:V2,hourKey:key,day,observedAt:iso(now),arms:ARMS,regimes:REGIMES,modelOnly:true,realOrders:false,booking:false,renderCalls:0,costs:'same V1 cost model and doubled stress; constant FX; no original bid/ask',uncertainty:'research only; no prediction or live approval; per-regime chronological holdout 100+100 and >=10 days each',today,cohorts,recovery:{primaryMissing60m:recovery.primaryMissing60m,backupRead,originalBackupCloses:recovery.originalBackupCloses.length,estimatedCloses:recovery.estimatedCloses.length,unresolved:recovery.unresolved,estimatedNeverUsedForSignals:true},snapshotCount:data.snapshots.length,openReceipt,operationalEvidence,otcModelEvidence,ownerResearch};
    const packed=JSON.stringify(result);if(packed.length>100000)throw Error('V2 summary budget');
    await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst-learning-v2','latest',?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at",[now/1000,packed]);
    const readback=(await q("SELECT payload FROM bob_status_views_v1 WHERE name='backward-analyst-learning-v2' AND key='latest'"))[0];
    if(readback?.payload!==packed)throw Error('V2 readback mismatch');
    return result;
  }
  v2Summary=await researchV2();
  report.summary??={window60m:'source-gap',eligibleProducts:0,quoteEvidence:'none'};
  report.d1ReadRows=reads;
  const payload=JSON.stringify(report);
  if(payload.length>100000||reads>15000)throw Error('research budget exceeded');
  // One isolated rotating hourly record (168 slots = 7 days) plus one latest pointer.
  // Idempotent on completed hour; no production simulation writes.
  await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst',?,?,?),('backward-analyst','latest',?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at AND (json_extract(bob_status_views_v1.payload,'$.hourKey')<>? OR json_extract(bob_status_views_v1.payload,'$.status')<>'evaluated')",[ring,now/1000,payload,now/1000,payload,key]);
  const saved=(await q("SELECT at,payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key=?",[ring]))[0];
  if(saved?.payload!==payload){const existing=JSON.parse(saved?.payload||'null');if(existing?.hourKey===key&&existing.status==='evaluated')return {status:'already-recorded',hourKey:key,summary:existing.summary,learning:learningSummary??prevLearning,learningV2:v2Summary,reads,writes};throw Error('research readback mismatch');}
  return {status:report.status,version:VERSION,storedAt:iso(now),hourKey:key,summary:report.summary,productEvidence:report.productEvidence,candleEvidence:report.candleEvidence,window60m:report.windows?.find(w=>w.label==='60m'),learning:learningSummary??prevLearning,learningV2:v2Summary,d1:{reads,writes},readbackVerified:true};
}
