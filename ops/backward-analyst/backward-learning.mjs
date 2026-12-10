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
  const cached=(await q("SELECT payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key=?",[ring]))[0];
  if(cached){const c=JSON.parse(cached.payload);if(c.hourKey===key&&c.version===VERSION&&c.status==='evaluated'&&currentDay.lastHour===key&&prevLearning?.hourKey===key&&currentDay.snapshotVersion===1)return {status:'already-recorded',hourKey:key,summary:c.summary,learning:prevLearning,reads,writes};}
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
  report.summary??={window60m:'source-gap',eligibleProducts:0,quoteEvidence:'none'};
  report.d1ReadRows=reads;
  const payload=JSON.stringify(report);
  if(payload.length>100000||reads>15000)throw Error('research budget exceeded');
  // One isolated rotating hourly record (168 slots = 7 days) plus one latest pointer.
  // Idempotent on completed hour; no production simulation writes.
  await q("INSERT INTO bob_status_views_v1(name,key,at,payload) VALUES('backward-analyst',?,?,?),('backward-analyst','latest',?,?) ON CONFLICT(name,key) DO UPDATE SET at=excluded.at,payload=excluded.payload WHERE excluded.at>bob_status_views_v1.at AND (json_extract(bob_status_views_v1.payload,'$.hourKey')<>? OR json_extract(bob_status_views_v1.payload,'$.status')<>'evaluated')",[ring,now/1000,payload,now/1000,payload,key]);
  const saved=(await q("SELECT at,payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key=?",[ring]))[0];
  if(saved?.payload!==payload){const existing=JSON.parse(saved?.payload||'null');if(existing?.hourKey===key&&existing.status==='evaluated')return {status:'already-recorded',hourKey:key,summary:existing.summary,learning:learningSummary??prevLearning,reads,writes};throw Error('research readback mismatch');}
  return {status:report.status,version:VERSION,storedAt:iso(now),hourKey:key,summary:report.summary,productEvidence:report.productEvidence,candleEvidence:report.candleEvidence,window60m:report.windows?.find(w=>w.label==='60m'),learning:learningSummary??prevLearning,d1:{reads,writes},readbackVerified:true};
}
