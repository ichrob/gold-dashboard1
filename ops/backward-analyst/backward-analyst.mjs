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
  const cached=(await q("SELECT payload FROM bob_status_views_v1 WHERE name='backward-analyst' AND key=?",[ring]))[0];
  if(cached){const c=JSON.parse(cached.payload);if(c.hourKey===key&&c.version===VERSION&&c.status==='evaluated')return {status:'already-recorded',hourKey:key,summary:c.summary,reads,writes};}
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
    const signals=new Map();let e20,e50,e12,e26,sig,n=0,prev;
    const ema=(a,b,k)=>a===undefined?b:a+(b-a)*2/(k+1);
    for(const c of [...m.values()].sort((a,b)=>a.at-b.at)){
      if(prev!==c.at-MIN){e20=e50=e12=e26=sig=undefined;n=0;}
      prev=c.at;n++;
      e20=ema(e20,c.close,20);e50=ema(e50,c.close,50);e12=ema(e12,c.close,12);e26=ema(e26,c.close,26);const macd=e12-e26;sig=ema(sig,macd,9);
      // Earliest entry is next open strictly after the 3-minute observation cutoff.
      if(n>=200)signals.set(c.at+4*MIN,e20>e50&&macd>sig?'LONG':e20<e50&&macd<sig?'SHORT':'WAIT');
    }
    let list=null;try{list=JSON.parse(product?.payload??'null')}catch{}
    const validList=product?.day===day&&list?.scope==='handset-membership-model-only'&&list.realOrders===false&&list.executable===false&&t(list.listReferenceAt)<=now&&Array.isArray(list.items)&&list.items.length<=12;
    const snapshotAt=validList?Math.max(product.at,t(list.recordedAt)||0,list.lateCompletedAt||0,list.ownerRefresh?.at||0):NaN;
    const products=validList&&snapshotAt<=now?list.items.filter(i=>i.state==='intrinsic-only'&&i.currency==='EUR'&&i.termsBasis==='dated-issuer'&&i.termsDate===day&&['LONG','SHORT'].includes(i.basis?.direction)&&[i.basis.ko,i.basis.strike,i.basis.ratio,i.basis.usdEur].every(num)&&i.basis.usdEur<2&&Number.isFinite(t(i.goldAt))&&Number.isFinite(t(i.fxAt))&&Number.isFinite(t(i.fxEffectiveAt))&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=snapshotAt&&Math.max(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))-Math.min(t(i.goldAt),t(i.fxAt),t(i.fxEffectiveAt))<=15000):[];
    report.productEvidence={listReferenceAt:validList?list.listReferenceAt:null,snapshotAvailableAt:iso(snapshotAt),listed:validList?list.items.length:0,modelEligible:products.length,excluded:validList?list.items.filter(i=>!products.includes(i)).map(i=>({isin:i.isin,state:i.state})):[],completeOriginalList:false};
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
  if(saved?.payload!==payload){const existing=JSON.parse(saved?.payload||'null');if(existing?.hourKey===key&&existing.status==='evaluated')return {status:'already-recorded',hourKey:key,summary:existing.summary,reads,writes};throw Error('research readback mismatch');}
  return {status:report.status,version:VERSION,storedAt:iso(now),hourKey:key,summary:report.summary,productEvidence:report.productEvidence,candleEvidence:report.candleEvidence,window60m:report.windows?.find(w=>w.label==='60m'),d1:{reads,writes},readbackVerified:true};
}
