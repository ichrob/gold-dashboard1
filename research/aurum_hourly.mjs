// Research-only external entry for #2583. No broker, orders, D1, Render or new timer.
// Standalone for the existing hourly observer. Remove "export default " for Cloudflare MCP.
// Bundled sections pinned to research/aurum-external-v1 @ 4cd061d8. See sibling tests.
export default async () => {
'use strict';
const model='aurum-observed-pilot-1', hour=3600000, maxPages=44;
const safe={model,action:'WAIT',calibrated:false,productionEligible:false,liveForecastVerified:false,
  spotSourceVerified:false,sourceRightsVerified:false,realOrders:false,holdoutPermitted:false};
const ensure=(ok,why)=>{if(!ok)throw Error(why)};
const enc=new TextEncoder(), decode=b=>new TextDecoder('utf-8',{fatal:true}).decode(b);
const hash=async x=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
  typeof x==='string'?enc.encode(x):x)),b=>b.toString(16).padStart(2,'0')).join('');
async function zip(b,inflate=false){
  const stream=new Blob([b]).stream().pipeThrough(inflate?new DecompressionStream('gzip'):new CompressionStream('gzip'));
  const reader=stream.getReader(), chunks=[];let n=0;
  for(;;){const {value,done}=await reader.read();if(done)break;
    n+=value.length;if(n>524288){await reader.cancel();throw Error('size_limit')}chunks.push(value)}
  return new Uint8Array(await new Blob(chunks).arrayBuffer());
}
// BEGIN original shadow primitives
const VERSION="aurum-shadow-v1", MIN=60000, DAY=86400000, HORIZONS=[1,5,15,30,60,120,300], HOLDS=[30,60,120,300], MAX_SESSION=2000, MAX_RECORDS=12000, MAX_NEIGHBORS=48, MIN_DAYS=20;
const ACTIONS=[{"side":"LONG","mode":"NOW"},{"side":"LONG","mode":"WAIT5"},{"side":"LONG","mode":"WAIT10"},{"side":"LONG","mode":"WAIT15"},{"side":"LONG","mode":"PULLBACK"},{"side":"LONG","mode":"BREAKOUT"},{"side":"SHORT","mode":"NOW"},{"side":"SHORT","mode":"WAIT5"},{"side":"SHORT","mode":"WAIT10"},{"side":"SHORT","mode":"WAIT15"},{"side":"SHORT","mode":"PULLBACK"},{"side":"SHORT","mode":"BREAKOUT"},{"side":"NONE","mode":"NO_TRADE"}];
function validateSession(raw,source) {
  if(!Array.isArray(raw)||raw.length<61||raw.length>MAX_SESSION||typeof source!=="string"||!source||source.length>100) throw Error("bounded single-source session required");
  for(let i=0;i<raw.length;i++){
    const b=raw[i],t=b?.openTime;
    if(b?.instrument!=="XAU/USD"||b.source!==source||b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||!Number.isSafeInteger(t)||t<0||t%MIN!==0||!Number.isSafeInteger(b.availableAt)||b.availableAt<t+MIN||b.availableAt>t+2*MIN||![b.open,b.high,b.low,b.close].every(p=>typeof p==="number"&&Number.isFinite(p)&&p>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)||i>0&&t!==raw[i-1].openTime+MIN)throw Error("invalid original/revision timing, mixed source, OHLC or gap");
  }
}

function state(raw,i){
  const c=raw[i].close;
  let atr=0;
  for(let j=i-13;j<=i;j++){const b=raw[j],p=raw[j-1].close;atr+=Math.max(b.high-b.low,Math.abs(b.high-p),Math.abs(b.low-p))/14;}
  if(!(atr>0))return null;
  const returns=[1,5,15,30,60].map(k=>Math.tanh((c-raw[i-k].close)/(atr*Math.sqrt(k))));
  const range=raw.slice(i-29,i+1);
  const low=Math.min(...range.map(b=>b.low)), high=Math.max(...range.map(b=>b.high));
  const location=high>low?2*(c-low)/(high-low)-1:0;
  let traveled=0;for(let j=i-29;j<=i;j++)traveled+=Math.abs(raw[j].close-raw[j-1].close);
  const efficiency=traveled?Math.abs(c-raw[i-30].close)/traveled:0;
  const phase=(raw[i].openTime%DAY)/DAY*2*Math.PI;
  return {atr,vector:[...returns,location,efficiency,Math.tanh(1000*atr/c),Math.sin(phase)*.25,Math.cos(phase)*.25],maturity:Math.abs(returns[3])>.85&&Math.abs(returns[0])<.2?"POSSIBLE_EXHAUSTION":efficiency>.55?"DIRECTIONAL":"UNCERTAIN"};
}

function simulate(raw,i,atr,action,hold,costBps){
  if(action.side==="NONE")return {net:0,entered:false,exit:"no_trade",mae:0,mfe:0};
  const d=action.side==="LONG"?1:-1,anchor=raw[i].close;
  let entry=i+3, end=i+2+hold;
  if(action.mode.startsWith("WAIT"))entry+=Number(action.mode.slice(4));
  if(action.mode==="PULLBACK"||action.mode==="BREAKOUT"){
    entry=-1;
    for(let j=i+2;j<=i+16;j++){
      const displacement=d*(raw[j].close-anchor)/atr;
      if(action.mode==="PULLBACK"?displacement<=-.5:displacement>=.5){entry=j+3;break;}
    }
  }
  // Same decision-to-terminal horizon for paired alternatives; a delayed trade
  // cannot use a longer future window. No entry means zero return, not a win.
  if(entry<0||entry>end)return {net:0,entered:false,exit:"unfilled",mae:0,mfe:0};
  const p=raw[entry].open,stop=p-d*atr,target=p+d*2*atr;
  let exit=raw[end].close,reason="time",mae=0,mfe=0;
  for(let j=entry;j<=end;j++){
    const b=raw[j],adverse=d===1?b.low:b.high,favorable=d===1?b.high:b.low;
    if(d*(adverse-stop)<=0){
      // Do not count unknown favorable excursion inside ambiguous stop bar.
      exit=d===1?Math.min(stop,b.open):Math.max(stop,b.open);
      mae=Math.min(mae,d*(exit-p)/p*10000);reason="stop";break;
    }
    mae=Math.min(mae,d*(adverse-p)/p*10000);
    if(d*(favorable-target)>=0){exit=target;mfe=Math.max(mfe,d*(target-p)/p*10000);reason="target";break;}
    mfe=Math.max(mfe,d*(favorable-p)/p*10000);
  }
  return {net:d*(exit-p)/p*10000-costBps*(1+exit/p),entered:true,exit:reason,mae,mfe};
}


// END original shadow primitives
// BEGIN original exit primitives
const MAX_HOLD=300, POLICIES=["EXIT_NOW","HOLD_FIXED","HOLD_TRAIL","HOLD_INVALIDATE"];
function validateInput(raw,opts){
  const {source,asOf,entryIndex,reviewIndex,holdMinutes,side,risk,costBps,slippageBps}=opts;
  if(!Array.isArray(raw)||raw.length<61||raw.length>2000||typeof source!=="string"||!source||!Number.isSafeInteger(asOf))throw Error("invalid bounded input");
  if(!["LONG","SHORT"].includes(side)||!Number.isFinite(risk)||risk<=0||![costBps,slippageBps].every(x=>Number.isFinite(x)&&x>=0&&x<=100))throw Error("invalid risk or costs");
  if(!Number.isSafeInteger(entryIndex)||entryIndex<0||!Number.isSafeInteger(reviewIndex)||reviewIndex<entryIndex||!Number.isSafeInteger(holdMinutes)||holdMinutes<30||holdMinutes>MAX_HOLD||reviewIndex+3>entryIndex+holdMinutes-1||entryIndex+holdMinutes>raw.length)throw Error("invalid study indices");
  for(let i=0;i<raw.length;i++){
    const b=raw[i],t=b?.openTime;
    if(b?.instrument!=="XAU/USD"||b.source!==source||b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||!Number.isSafeInteger(t)||t<0||t%MIN||!Number.isSafeInteger(b.availableAt)||b.availableAt<t+MIN||b.availableAt>t+2*MIN||b.availableAt>asOf||![b.open,b.high,b.low,b.close].every(v=>Number.isFinite(v)&&typeof v==="number"&&v>0)||b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)||i&&t!==raw[i-1].openTime+MIN)throw Error("invalid original OHLC, observed time, or gap");
  }
}

function stopTarget(b,d,stop,target){
  const adverse=d===1?b.low:b.high,favorable=d===1?b.high:b.low;
  if(d*(adverse-stop)<=0)return {quote:d===1?Math.min(stop,b.open):Math.max(stop,b.open),reason:"stop"};
  if(d*(favorable-target)>=0)return {quote:target,reason:"target"};
  return null;
}

function reviewRules({d,entry,risk,stop,best,current,prior5,prior1,observedMinutes}){
  const favorable=Math.max(0,d*(best-entry)),gain=d*(current-entry);
  let candidate=stop;
  if(favorable>=risk)candidate=d===1?Math.max(stop,entry):Math.min(stop,entry);
  if(favorable>=1.5*risk){
    const trailing=best-d*.75*risk;
    candidate=d===1?Math.max(candidate,trailing):Math.min(candidate,trailing);
  }
  const reversed=Number.isFinite(prior5)&&Number.isFinite(prior1)&&
    favorable-gain>=.75*risk&&d*(current-prior5)<=-.5*risk&&d*(current-prior1)<0;
  const stalled=observedMinutes>=15&&favorable<.25*risk&&gain<0;
  return {nextStop:candidate,invalidate:reversed||stalled,reason:reversed?"giveback_and_reversal":stalled?"stalled_and_adverse":null,observedFavorableR:favorable/risk};
}

function compareExitPolicies(raw,opts){
  validateInput(raw,opts);
  const {entryIndex:e,reviewIndex:r,holdMinutes,side,risk,costBps,slippageBps}=opts;
  const d=side==="LONG"?1:-1,slip=slippageBps/10000,entry=raw[e].open*(1+d*slip),initialStop=entry-d*risk,target=entry+d*2*risk,end=e+holdMinutes-1;
  if(entry<=0||initialStop<=0||target<=0)throw Error("nonpositive model boundary");
  let best=entry;
  for(let j=e;j<=r;j++){
    // This pre-review control uses the same fixed bracket for every arm.
    if(stopTarget(raw[j],d,initialStop,target))return {status:"position_not_open_at_observed_review",productionEligible:false,action:"WAIT",spotOnly:true};
    best=d===1?Math.max(best,raw[j].close):Math.min(best,raw[j].close);
  }
  const snapshot=reviewRules({d,entry,risk,stop:initialStop,best,current:raw[r].close,prior5:r-5>=e?raw[r-5].close:null,prior1:r-1>=e?raw[r-1].close:null,observedMinutes:r-e+1});
  const common={entryPrice:entry,initialStop,target,decisionAt:raw[r].openTime+2*MIN,firstEligibleExecutionAt:raw[r+3].openTime,terminalAt:raw[end].openTime+MIN,snapshot};
  function replay(policy){
    let stop=initialStop,knownBest=best,observed=r-1,previousStop=stop,exit=null,stopUpdates=0;
    for(let j=r+1;j<=end;j++){
      const b=raw[j];
      // Earlier order protection still applies at the open, including gaps.
      if(d*(b.open-stop)<=0){exit={quote:b.open,reason:"gap_stop",j};break;}
      if(d*(b.open-target)>=0){exit={quote:target,reason:"target",j};break;}
      // Deliberately wait until the open one minute after the maximum
      // admitted observed availability timestamp. Never use this bar's close.
      const k=j-3;
      if(k>=r&&policy==="EXIT_NOW"){exit={quote:b.open,reason:"review_exit",j};break;}
      if(k>=r&&(policy==="HOLD_TRAIL"||policy==="HOLD_INVALIDATE")){
        while(observed<k){
          observed++;
          knownBest=d===1?Math.max(knownBest,raw[observed].close):Math.min(knownBest,raw[observed].close);
        }
        const q=reviewRules({d,entry,risk,stop,best:knownBest,current:raw[k].close,prior5:k-5>=e?raw[k-5].close:null,prior1:k-1>=e?raw[k-1].close:null,observedMinutes:k-e+1});
        if(d*(q.nextStop-stop)<0)throw Error("stop loosened");
        if(q.nextStop!==stop){stop=q.nextStop;stopUpdates++;}
        if(d*(stop-previousStop)<0)throw Error("nonmonotone stop");
        previousStop=stop;
        if(d*(b.open-stop)<=0){exit={quote:b.open,reason:"tightened_stop_at_open",j};break;}
        if(policy==="HOLD_INVALIDATE"&&q.invalidate){exit={quote:b.open,reason:q.reason,j};break;}
      }
      const bracket=stopTarget(b,d,stop,target);
      if(bracket){exit={...bracket,j};break;}
      if(j===end)exit={quote:b.close,reason:"time_close_proxy",j};
    }
    if(!exit)throw Error("unsettled virtual position");
    const fill=exit.quote*(1-d*slip);
    const netBps=d*(fill-entry)/entry*10000-costBps*(1+fill/entry);
    return {policy,reason:exit.reason,exitOpenTime:raw[exit.j].openTime,exitPrice:fill,netBps,finalStop:stop,stopUpdates};
  }
  const outcomes=POLICIES.map(replay);
  const now=outcomes[0].netBps;
  return {status:"completed_historical_spot_proxy",action:"WAIT",productionEligible:false,spotOnly:true,...common,outcomes:outcomes.map(x=>({...x,deltaVsExitNowBps:x.netBps-now}))};
}


// END original exit primitives
// Archive protocol from aurum_r2_observed_window with asynchronous WebCrypto & bounded streaming gzip
const SOURCE='biquote · XAU/USD Broker/MT5';
const SHA=/^[a-f0-9]{64}$/;
const SERIES=/^(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/;
const STEPS={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
const MAX_BYTES=524288,ROWS=128;

const clock=v=>Number.isSafeInteger(v)&&v>0;
const record=o=>o&&typeof o==='object'&&!Array.isArray(o);
const exact=(o,keys)=>record(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const sameCursor=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&eq(a,b);
function follows(a,b){
  for(let i=0;i<4;i++)if(a[i]!==b[i])return a[i]>b[i];
  return false;
}
const rowCursor=r=>[r.d1_first_seen_ms,r.source_key,r.open_time,r.digest];
function cursor(c,start){
  return Array.isArray(c)&&c.length===4&&clock(c[0])&&c[0]>=start&&(
    c[0]===start&&c[1]===''&&c[2]===0&&c[3]===''||
    SERIES.test(c[1])&&clock(c[2])&&SHA.test(c[3]));
}
function validateHead(head){
  if(!exact(head,['version','start','tip','after'])||head.version!==1||!clock(head.start)||
     !SHA.test(head.tip)||!cursor(head.after,head.start)||!head.after[1])
    throw Error('invalid_archive_head');
}
async function validatePage(raw,id,expected,start){
  if(!(raw instanceof Uint8Array)||!raw.byteLength||raw.byteLength>MAX_BYTES||!SHA.test(id))
    throw Error('invalid_archive_bytes');
  const bytes=await zip(raw,true);
  if(!bytes.byteLength||await hash(bytes)!==id)throw Error('archive_page_digest_mismatch');
  const page=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  if(!exact(page,['version','provenance','start','previous','after','rows'])||
     page.version!==1||page.provenance!=='d1-first-seen'||page.start!==start||
     !cursor(page.after,start)||(page.previous===null?page.after[1]!=='':
       !SHA.test(page.previous)||!page.after[1])||
     !Array.isArray(page.rows)||!page.rows.length||page.rows.length>ROWS)
    throw Error('invalid_archive_page');
  let prior=page.after;
  const picked=[];
  for(const r of page.rows){
    if(!exact(r,['source_key','open_time','digest','payload','d1_first_seen_ms'])||
       typeof r.payload!=='string'||!r.payload.length||!cursor(rowCursor(r),start)||
       !follows(rowCursor(r),prior)||await hash(r.payload)!==r.digest)
      throw Error('archive_row_proof_invalid');
    const tf=r.source_key.split('/')[1],bar=JSON.parse(r.payload);
    if(r.open_time% (STEPS[tf]*MIN)||r.d1_first_seen_ms<r.open_time+STEPS[tf]*MIN||
       bar.openTime!==r.open_time)throw Error('archive_row_clock_invalid');
    if(r.source_key==='biquote/1m')picked.push({row:r,bar,page:id});
    prior=rowCursor(r);
  }
  if(!sameCursor(prior,expected))throw Error('archive_chain_cursor_mismatch');
  return {page,picked};
}
function usable(v){
  const {row:r,bar:b}=v;
  return b.instrument==='XAU/USD'&&b.source===SOURCE&&b.isOpen===false&&
    b.providerIsOpen===false&&b.estimated!==true&&
    [b.open,b.high,b.low,b.close].every(x=>typeof x==='number'&&Number.isFinite(x)&&x>0)&&
    b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)&&
    r.d1_first_seen_ms<=r.open_time+2*MIN;
}
// Conservative quota check. Count every operation against the smaller allowance.
async function capacity(){
const now=new Date(),month=now.toISOString().slice(0,7)+"-01",today=now.toISOString().slice(0,10);
const met=await cloudflare.request({path:"/graphql",method:"POST",body:{query:'query($id:String!, $from:Date!, $to:Date!){viewer{accounts(filter:{accountTag:$id}){ops:r2OperationsAdaptiveGroups(limit:100,filter:{date_geq:$from,date_leq:$to}){dimensions{actionType} sum{requests}} storage:r2StorageAdaptiveGroups(limit:10,filter:{date:$to}){dimensions{bucketName} max{payloadSize metadataSize objectCount}}}}}',variables:{id:accountId,from:month,to:today}}});
  ensure(!met.errors&&met.data?.viewer?.accounts?.length===1,'metrics_missing');
  const {ops,storage}=met.data.viewer.accounts[0];
  ensure(ops.length>0&&ops.length<100&&storage.length===1&&storage[0].dimensions.bucketName==='bob-private-archive','metrics_incomplete');
  const count=ops.reduce((s,x)=>s+x.sum.requests,0),s=storage[0].max,total=s.payloadSize+s.metadataSize;
  ensure(Number.isSafeInteger(count)&&count>0&&count+72<700000&&Number.isSafeInteger(total)&&total>0&&total+524288<7000000000,'quota');
  return {count,total};
}
const root="/accounts/"+accountId+"/r2/buckets/bob-private-archive/objects";
const src='gold-candle-history/v1/d1-observations/', prefix='research/aurum-observed-pilot-1/';
const get=key=>cloudflare.request({method:'GET',path:root+'/'+key});
const list=async()=>{
  // Reverse hour ordering. Detect concurrent latest writes, never pick a winner.
  const r=await cloudflare.request({method:'GET',path:root,query:{prefix,per_page:3}});
  ensure(r.success&&Array.isArray(r.result),'list_failed');
  let prior=-1;
  for(const o of r.result){
    const m=/^(\d{9})-([a-f0-9]{64})\.json\.gz$/.exec(o.key.slice(prefix.length));
    ensure(o.key.startsWith(prefix)&&m&&+m[1]>prior&&o.storage_class==='Standard'&&
      o.size>0&&o.size<524288&&Number.isFinite(Date.parse(o.last_modified)),'ambiguous_checkpoint');
    prior=+m[1];o.hour=(999999999-prior)*hour;o.sha=m[2];
  }
  return r.result;
};
async function restore(obj){
  const data=await get(obj.key);
  ensure(data instanceof Uint8Array&&data.length===obj.size&&await hash(data)===obj.sha,'checkpoint_integrity');
  const rec=JSON.parse(decode(await zip(data,true)));
  ensure(rec.slot===obj.hour&&rec.model===model&&rec.action==='WAIT'&&rec.productionEligible===false&&
    rec.realOrders===false&&rec.issuedAt>=rec.slot&&rec.issuedAt<rec.slot+hour&&
    Date.parse(obj.last_modified)>=rec.issuedAt-2000,'checkpoint_identity');
  return rec;
}
async function readBars(head,required,first=required){
  validateHead(head);
  let id=head.tip,cursorAt=head.after,bytes=0,rows=0;
  const seen=new Set(),byTime=new Map(),ties=new Set();
  while(id&&cursorAt[0]>=first+MIN){
    if(seen.size>=maxPages&&cursorAt[0]<required+MIN&&(first===required||seen.size>=50))break;
    ensure(!seen.has(id)&&(seen.size<maxPages||cursorAt[0]<required+MIN),'archive_limit');
    seen.add(id);
    const data=await get(src+id+'.json.gz');
    bytes+=data.length;ensure(bytes<=1048576,'archive_budget');
    const {page,picked}=await validatePage(data,id,cursorAt,head.start);
    rows+=page.rows.length;
    for(const v of picked){
      const r=v.row,t=r.open_time,old=byTime.get(t)?.row;
      if(t<first)continue;
      if(!old||r.d1_first_seen_ms<old.d1_first_seen_ms){byTime.set(t,v);ties.delete(t)}
      else if(r.d1_first_seen_ms===old.d1_first_seen_ms&&r.digest!==old.digest)ties.add(t);
    }
    id=page.previous;cursorAt=page.after;
  }
  ensure(required+MIN>=head.start,'archive_start');
  const complete=start=>start>=first&&start+MIN>=head.start&&(!id||cursorAt[0]<start+MIN);
  function window(start,n,cut){
    if(!complete(start))return null;
    const bars=[];
    for(let t=start;t<start+n*MIN;t+=MIN){
      const v=byTime.get(t);
      if(!v||ties.has(t)||!usable(v)||v.row.d1_first_seen_ms>cut)return null;
      const b=v.bar;
      bars.push({instrument:b.instrument,source:SOURCE,openTime:t,availableAt:v.row.d1_first_seen_ms,
        open:b.open,high:b.high,low:b.low,close:b.close,isOpen:false});
    }
    if(n>=61)validateSession(bars,SOURCE);
    return bars;
  }
  const proof=bars=>hash(JSON.stringify(bars.map(b=>{
    const v=byTime.get(b.openTime);
    return {openTime:b.openTime,availableAt:b.availableAt,originalSha:v.row.digest,pageSha:v.page};
  })));
  return {window,proof,complete,contains:key=>seen.has(key),stats:{bytes,pages:seen.size,rows,head:head.tip,seenAt:head.after[0]}};
}
// Independent experimental benchmark: 256 circular 5-minute block resamples of
// the last 60 centered log returns. No fitted drift or retrospective tuning.
function predict(bars,memory,day){
  const s=state(bars,60);ensure(s&&Number.isFinite(s.atr),'no_volatility');
  const ret=bars.slice(1).map((b,i)=>Math.log(b.close/bars[i].close));
  const mean=ret.reduce((a,b)=>a+b,0)/60;
  let seed=2583;
  const samples=HORIZONS.map(()=>[]);
  for(let rep=0;rep<256;rep++){
    let total=0,k=0,j=0;
    for(let h=1;h<=300;h++){
      if((h-1)%5===0){seed=(Math.imul(seed,1664525)+1013904223)>>>0;k=Math.floor(60*seed/4294967296)}
      total+=ret[k++%60]-mean;
      if(h===HORIZONS[j])samples[j++].push(10000*Math.expm1(total));
    }
  }
  const best=new Map();
  for(const r of memory){
    if(r.day>=day)continue;
    const d=Math.sqrt(r.vector.reduce((a,x,i)=>a+(x-s.vector[i])**2,0)/10);
    if(d<=.35&&d<(best.get(r.day)?.d??Infinity))best.set(r.day,{d,r});
  }
  const similar=[...best.values()].sort((a,b)=>a.d-b.d).slice(0,48);
  const describe=a=>{
    ensure(a.every(Number.isFinite),'path_invalid');
    a.sort((x,y)=>x-y);
    return {p:a.filter(x=>x>0).length/a.length,lo:a[Math.floor(.1*(a.length-1))],
      median:a[Math.floor(.5*(a.length-1))],hi:a[Math.floor(.9*(a.length-1))]};
  };
  return {vector:s.vector,maturity:s.maturity,similarDays:similar.length,
    paths:HORIZONS.map((minutes,i)=>({minutes,benchmark:describe(samples[i]),
      analog:similar.length>=20?describe(similar.map(x=>x.r.returns[i])):null}))};
}
function score(a,y){
  return {p:a.p,brier:(a.p-Number(y>0))**2,mae:Math.abs(y-a.median),covered:y>=a.lo&&y<=a.hi};
}
async function settle(f,w,cut){
  for(const p of f.paths){
    if(p.result||f.start+p.minutes*MIN+MIN>cut)continue;
    const b=w.window(f.start,p.minutes,cut);
    if(!b){p.result={missing:true};continue}
    const y=(b.at(-1).close/b[0].open-1)*10000;
    ensure(Number.isFinite(y),'outcome_invalid');
    p.result={proof:await w.proof(b),y,brier50:.25,maeFlat:Math.abs(y),
      benchmark:score(p.benchmark,y),analog:p.analog?score(p.analog,y):null};
  }
}
async function replay(w,slot,open,cut,holds=HOLDS){
  const result=[];
  for(const h of holds){
    const entry=slot-h*MIN;
    if(entry-MIN<open||slot+MIN>cut){result.push({h,status:entry-MIN<open?'outside_session':'not_mature'});continue}
    const b=w.window(entry-63*MIN,h+63,cut);
    if(!b){result.push({h,status:'missing'});continue}
    const s=state(b,60);
    if(!s){result.push({h,status:'flat'});continue}
    const arms=ACTIONS.map(a=>{
      const x=simulate(b,60,s.atr,a,h,1);
      return {...a,entered:x.entered,exit:x.exit,net:x.net,stress:simulate(b,60,s.atr,a,h,2).net};
    });
    for(const a of arms)if(a.side!=='NONE')a.deltaVsNow=a.net-arms.find(x=>x.side===a.side&&x.mode==='NOW').net;
    const exits=['LONG','SHORT'].map(side=>{
      const z=compareExitPolicies(b,{source:SOURCE,asOf:cut,entryIndex:63,reviewIndex:67,
        holdMinutes:h,side,risk:s.atr,costBps:1,slippageBps:1});
      return {side,status:z.status,policies:z.outcomes?.map(({policy,reason,netBps,deltaVsExitNowBps})=>({policy,reason,netBps,deltaVsExitNowBps}))};
    });
    result.push({h,entry,status:'proxy',proof:await w.proof(b),arms,exits});
  }
  return result;
}
// A delayed comparison is an immutable supplement bound to the original hour.
// It cannot contain a new forecast, advance the cohort or update an account.
const pendingHolds=r=>r?.replay?.filter(x=>x.status==='not_mature').map(x=>x.h)??[];
const table=xs=>xs.map(x=>[x.h,x.status,x.arms?.length??0,x.exits?.filter(e=>e.policies).length??0]);
const recoveryPath=obj=>'research/aurum-replay-recovery-1/'+obj.sha+'/';
async function loadSupplement(obj,r){
  const path=recoveryPath(obj);
  const q=await cloudflare.request({method:'GET',path:root,query:{prefix:path,per_page:2}});
  ensure(q.success&&Array.isArray(q.result)&&q.result.length<=1&&!q.result_info?.is_truncated,'ambiguous_supplement');
  if(!q.result.length)return null;
  const o=q.result[0];
  ensure(o.key.startsWith(path)&&/^[0-9a-f]{64}\.json\.gz$/.test(o.key.slice(path.length))&&
    o.storage_class==='Standard'&&o.size>0&&o.size<65536,'invalid_supplement_object');
  const bytes=await get(o.key),sha=await hash(bytes);
  ensure(bytes instanceof Uint8Array&&bytes.length===o.size&&o.key===path+sha+'.json.gz','supplement_digest');
  const v=JSON.parse(decode(await zip(bytes,true)));
  ensure(v.kind==='late_replay_1'&&v.model===model&&v.parent===obj.sha&&v.slot===r.slot&&
    v.action==='WAIT'&&v.productionEligible===false&&v.realOrders===false&&
    v.archive.seenAt>=r.slot+MIN&&v.archive.seenAt<=v.recordedAt&&v.recordedAt>=r.issuedAt&&
    v.recordedAt<=Date.parse(o.last_modified)+2000&&
    !Object.hasOwn(v,'forecast')&&!Object.hasOwn(v,'cohort')&&
    JSON.stringify(v.replay.map(x=>x.h))===JSON.stringify(pendingHolds(r))&&
    v.replay.every(x=>['flat','missing'].includes(x.status)||
      x.status==='proxy'&&x.arms.length===ACTIONS.length&&SHA.test(x.proof)),'supplement_identity');
  return {sha,parent:v.parent,slot:v.slot,storedAt:Date.parse(o.last_modified),replay:table(v.replay)};
}
async function recover(obj,r,w,cut,open){
  const wanted=pendingHolds(r);
  if(!wanted.length||cut<r.slot+MIN)return null;
  if(!w.contains(r.archive.head))return {slot:r.slot,status:'unlinked_archive'};
  const start=r.slot-(Math.max(...wanted)+63)*MIN;
  if(!w.complete(start))return {slot:r.slot,status:'recovery_budget'};
  const replayed=await replay(w,r.slot,open,cut,wanted);
  ensure(replayed.every(x=>['proxy','flat','missing'].includes(x.status)),'invalid_recovery');
  const v={...safe,kind:'late_replay_1',parent:obj.sha,slot:r.slot,recordedAt:Date.now(),archive:w.stats,replay:replayed};
  const bytes=await zip(enc.encode(JSON.stringify(v,(_,x)=>{
    ensure(typeof x!=='number'||Number.isFinite(x),'nonfinite_recovery');return x;
  })));
  const digest=await hash(bytes);
  ensure(bytes.length<65536&&(await list())[0]?.sha===obj.sha,'recovery_race');
  const existing=await loadSupplement(obj,r);
  if(existing)return existing;
  await cloudflare.request({method:'PUT',path:root+'/'+recoveryPath(obj)+digest+'.json.gz',
    contentType:'application/octet-stream',body:bytes});
  const proof=await loadSupplement(obj,r);
  ensure(proof?.sha===digest,'recovery_readback');
  return proof;
}
// Starting at revision 2, separate error by age of the latest closing price.
// Never infer an old forecast's age from a later observation.
function observeAge(groups,f,i,x){
  if(!Number.isFinite(f.inputAgeMs)||f.inputAgeMs<0)return;
  const key=f.inputAgeMs<=5*MIN?'through5m':f.inputAgeMs<=10*MIN?'through10m':'over10m';
  const row=groups[key]??=HORIZONS.map(minutes=>({minutes,n:0,missing:0,brierDelta:0,maeDelta:0}));
  const a=row[i];
  if(x.missing){a.missing++;return}
  a.n++;a.brierDelta+=x.benchmark.brier-.25;a.maeDelta+=x.benchmark.mae-x.maeFlat;
}
function quality(r){
  return {sourceAgeSeconds:r.input?.minutes?Math.round((r.issuedAt-r.input.end-MIN)/1000):null,
    archiveLagSeconds:Math.round((r.issuedAt-r.archive.seenAt)/1000),
    byInputAge:r.byInputAge??{},openHolds:pendingHolds(r),remainingTargets:[...r.pending,...(r.forecast?[r.forecast]:[])]
      .reduce((n,f)=>n+f.paths.filter(p=>!p.counted).length,0),
    horizons:r.cohort.map(c=>({minutes:c.minutes,n:c.n,missing:c.missing,
      brierVsHalf:c.n?c.brier/c.n-.25:null,maeVsFlat:c.n?(c.mae-c.flat)/c.n:null,
      coverage:c.n?c.covered/c.n:null,analogN:c.analogN}))};
}
function supplementSummary(r,o,extra){
  const view=summary(r,o,'already_recorded');
  if(extra?.sha)view.quality.openHolds=[];
  return {...view,supplement:extra};
}
function summary(r,object,status){
  return {...safe,status,quality:quality(r),recovered:r.recovered??null,slot:r.slot,issuedAt:r.issuedAt,sha:object.sha,prior:r.prior,
    archive:r.archive,bytes:object.size,capacity:r.capacity,storedAt:Date.parse(object.last_modified),
    input:r.input,forecast:r.forecast?.paths.length??0,start:r.forecast?.start??null,
    timely:r.forecast?Date.parse(object.last_modified)<r.forecast.start:false,
    replay:r.replay.map(x=>[x.h,x.status,x.arms?.length??0,x.exits?.filter(e=>e.policies).length??0]),
    cohort:r.cohort,missedHours:r.missedHours,training:r.memory.length};
}
const at=Date.now(),slot=Math.floor(at/hour)*hour,day=Math.floor(slot/DAY);
const local=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Zurich',hour:'2-digit',hourCycle:'h23'}).format(at));
const open=slot-(local-8)*hour,close=open+14*hour;
if(!(local>=8&&local<22)||[0,6].includes(new Date(at).getUTCDay()))return {...safe,status:'closed'};
const budget=await capacity(),priorObjects=await list(),prev=priorObjects[0];
const prior=prev?await restore(prev):null;
if(prior){
  ensure(prior.slot<=slot&&prior.prior===(priorObjects[1]?.sha??null),'chain_broken');
  if(prior.slot===slot&&!pendingHolds(prior).length)return summary(prior,prev,'already_recorded');
}
const same=prior?.slot===slot;
const delayed=prior&&prior.slot>=open&&slot-prior.slot<=hour?pendingHolds(prior):[];
let recovered=delayed.length?await loadSupplement(prev,prior):null;
if(same&&recovered)return supplementSummary(prior,prev,recovered);
const raw=await get(src+'head.json');
const head=typeof raw==='string'?JSON.parse(raw):raw instanceof Uint8Array?JSON.parse(decode(raw)):raw;
validateHead(head);
const cut=head.after[0];
ensure(cut<=at&&at-cut<=15*MIN,'archive_stale');
// Read only eligible session windows and unscored forecasts. Never truncate a
// mandatory window to make a delayed comparison fit.
const endOpen=Math.floor(cut/MIN)*MIN-2*MIN;
const holds=HOLDS.filter(h=>slot-(h+1)*MIN>=open&&slot+MIN<=cut);
const starts=[endOpen-60*MIN,...holds.map(h=>slot-(h+63)*MIN)];
for(const f of [...(prior?.pending??[]),...(prior?.forecast?[prior.forecast]:[])])
  if(f.day===day&&f.paths.some(p=>!p.counted&&f.start+(p.minutes+1)*MIN<=cut))
    starts.push(Math.max(f.start,slot-363*MIN));
const required=Math.min(...starts);
const need=delayed.length&&!recovered&&cut>=prior.slot+MIN;
if(same&&!need)return summary(prior,prev,'already_recorded');
const first=need?Math.min(required,prior.slot-(Math.max(...delayed)+63)*MIN):required;
const w=await readBars(head,required,first);
if(need)recovered=await recover(prev,prior,w,cut,open);
if(same)return supplementSummary(prior,prev,recovered);
const end=Math.floor(cut/MIN)*MIN-2*MIN;
const bars=w.window(end-60*MIN,61,cut);
const input=bars?{minutes:61,proof:await w.proof(bars),end}:{minutes:0,reason:'missing_or_conflicted'};
const memory=prior?.memory??[], pending=prior?.pending??[],cohort=prior?.cohort??
  HORIZONS.map(minutes=>({minutes,n:0,missing:0,brier:0,mae:0,flat:0,covered:0,
    bins:Array.from({length:10},()=>[0,0,0]),analogN:0,analogBrier:0,analogMae:0}));
if(prior?.forecast){
  const f=prior.forecast;
  f.late=Date.parse(prev.last_modified)>=f.start;
  pending.push(f);
}
const keep=[],byInputAge=prior?.byInputAge??{};
for(const f of pending){
  if(!f.late)await settle(f,w,cut);
  for(const [i,p] of f.paths.entries()){
    if(p.counted)continue;
    if(f.late||f.day!==day&&!p.result)p.result={missing:true};
    if(!p.result)continue;
    p.counted=true;
    const c=cohort[i],x=p.result;
    observeAge(byInputAge,f,i,x);
    if(x.missing){c.missing++;continue}
    c.n++;c.brier+=x.benchmark.brier;c.mae+=x.benchmark.mae;c.flat+=x.maeFlat;c.covered+=Number(x.benchmark.covered);
    const bin=c.bins[Math.min(9,Math.floor(x.benchmark.p*10))];
    bin[0]++;bin[1]+=x.benchmark.p;bin[2]+=Number(x.y>0);
    if(x.analog){c.analogN++;c.analogBrier+=x.analog.brier;c.analogMae+=x.analog.mae}
  }
  if(f.paths.some(p=>!p.counted))keep.push(f);
  else if(f.paths.length===7&&f.paths.every(p=>!p.result.missing))
    memory.push({day:f.day,vector:f.vector,returns:f.paths.map(p=>p.result.y)});
}
const replayed=await replay(w,slot,open,cut);
const predictions=bars&&end>=open?predict(bars,memory,day):null;
const preflight=(await list())[0];
ensure(prev?.sha===preflight?.sha,'concurrent_change');
const issuedAt=Date.now(),start=(Math.floor(issuedAt/MIN)+1)*MIN;
ensure(issuedAt<slot+hour&&issuedAt-cut<=16*MIN,'missed_window');
const paths=predictions?.paths.filter(p=>start+(p.minutes+1)*MIN<=close-hour-15*MIN);
const forecast=paths?.length?{...predictions,paths,day,start,issuedAt,inputAgeMs:issuedAt-end-MIN,proof:input.proof}:null;
const rec={...safe,observerRevision:2,recovered,byInputAge,slot,issuedAt,prior:prev?.sha??null,capacity:budget,archive:w.stats,input,forecast,
  pending:keep,settlements:pending.filter(x=>!keep.includes(x)),memory:memory.slice(-672),cohort,
  missedHours:prior?.missedHours??0,replay:replayed};
if(prior)rec.missedHours+=Math.max(0,(slot-Math.max(open,prior.slot+hour))/hour);
const plain=enc.encode(JSON.stringify(rec,(_,v)=>{
  ensure(typeof v!=='number'||Number.isFinite(v),'nonfinite');return v;
}));
ensure(plain.length<524288,'checkpoint_limit');
const bytes=await zip(plain),sha=await hash(bytes),key=prefix+(999999999-slot/hour)+'-'+sha+'.json.gz';
ensure(Date.now()<start,'crossed_minute');
await cloudflare.request({method:'PUT',path:root+'/'+key,contentType:'application/octet-stream',body:bytes});
const after=await list();
ensure(after[0]?.sha===sha&&after[1]?.sha===prev?.sha,'readback_mismatch');
return summary(await restore(after[0]),after[0],'recorded');
};
