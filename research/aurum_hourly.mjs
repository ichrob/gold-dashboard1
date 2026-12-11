// Research-only external entry for #2583. No broker, orders, D1, Render or new timer.
// Standalone for the existing hourly observer. Remove "export default " for Cloudflare MCP.
// Bundled sections pinned to research/aurum-external-v1 @ 4cd061d8. See sibling tests.
export default async (options) => {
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
// BEGIN adaptive research v1
// All plans are committed along with the forecast. The only external action is WAIT.
const STUDY='aurum-adaptive-1', DAYS_REQUIRED=20;
const REVIEW_KEY=null; // No independent reviewer enrolled. Never trust a key from an input receipt.
const REVIEWS=[]; // Only an independently authenticated release can supply these.
function phase(s){
  if(s.maturity==='POSSIBLE_EXHAUSTION')return 'EXHAUSTION';
  if(s.maturity==='DIRECTIONAL')return s.vector[3]>0?'UP':'DOWN';
  return 'MIXED';
}
function opportunities(x){
  return {missed:Math.max(0,x),avoided:Math.max(0,-x)};
}
// Each day has one vote, independent of how many overlapping trials it contains.
// Row = completed days, mean, M2, today's sum, today's count, completed fills, today fills.
function addTrial(book,key,value,entered=true){
  ensure(Number.isFinite(value),'invalid_trial');
  const r=book.rows[key]??=[0,0,0,0,0,0,0];
  r[3]+=value;r[4]++;if(entered)r[6]++;
}
function startDay(prior,today){
  const b=prior??{version:STUDY,day:today,rows:{},pairs:{},totals:{},missing:0,legacy:0};
  ensure(b.version===STUDY&&b.day<=today,'invalid_learning_state');
  if(b.day<today){
    for(const r of Object.values(b.rows)){
      if(!r[4])continue;
      const x=r[3]/r[4],delta=x-r[1];
      r[1]+=delta/(++r[0]);r[2]+=delta*(x-r[1]);r[3]=0;r[4]=0;r[5]+=r[6];r[6]=0;
    }
    b.day=today;
  }
  return b;
}
function limits(r){
  if(!r||r[0]<DAYS_REQUIRED)return null;
  const radius=2*Math.sqrt(Math.max(0,r[2])/((r[0]-1)*r[0]));
  return [r[1]-radius,r[1]+radius];
}
function decide(book,regime,h){
  const k=regime+'_'+h+'_';
  let choice=12,best=0,known=0;
  const avoid=[],exits=[];
  for(let i=0;i<12;i++){
    const r=book.rows[k+i],bounds=limits(r);
    if(!bounds)continue;
    known++;
    if(bounds[1]<0)avoid.push(i);
    if(bounds[0]>best&&r[5]>=20){choice=i;best=bounds[0]}
  }
  for(const side of ['LONG','SHORT']){
    let chosen='HOLD_FIXED',margin=0;
    for(const name of POLICIES){
      const b=limits(book.rows[k+side+name]);
      if(b&&b[0]>margin){chosen=name;margin=b[0]}
    }
    exits.push(chosen);
  }
  return {choice,avoid,exits,known,reason:choice!==12?'positive_stress_margin':
    known===0?'collecting':avoid.length===12?'negative_stress_margin':'uncertain'};
}
// All variants have the same future terminal minute. The original hard stop has
// priority inside ambiguous bars. Conditional fills wait for a closed observation.
function futureArm(b,risk,a){
  if(a.side==='NONE')return {entered:false,net:0,stress:0};
  const d=a.side==='LONG'?1:-1;
  let j=a.mode==='NOW'?0:Number(a.mode.slice(4));
  if(a.mode==='PULLBACK'||a.mode==='BREAKOUT'){
    j=-1;
    for(let t=0;t<15;t++){
      const move=d*(b[t].close-b[0].open)/risk;
      if(a.mode==='PULLBACK'?move<=-.5:move>=.5){j=t+3;break}
    }
  }
  if(j<0||j>=b.length)return {entered:false,net:0,stress:0};
  const price=b[j].open,stop=price-d*risk,target=price+2*d*risk;
  ensure(stop>0&&target>0,'invalid_risk');
  let exit=b.at(-1).close;
  for(;j<b.length;j++){
    const hit=stopTarget(b[j],d,stop,target);
    if(hit){exit=hit.quote;break}
  }
  const gross=d*(exit-price)/price*10000,fee=1+exit/price;
  return {entered:true,net:gross-fee,stress:gross-2*fee};
}
// Decompose a relative result. A smaller loss cannot be a missed profit.
function attribution(reference,actual){
  const pos=Math.max(0,reference)-Math.max(0,actual);
  const neg=Math.max(0,-reference)-Math.max(0,-actual);
  return {missed:Math.max(0,pos),avoided:Math.max(0,neg),extraProfit:Math.max(0,-pos),extraLoss:Math.max(0,-neg)};
}
function recordOpportunity(book,key,ref,actual){
  const x=attribution(ref,actual);
  const a=book.totals[key]??=[0,0,0,0,0];
  a[0]++;a[1]+=x.missed;a[2]+=x.avoided;a[3]+=x.extraProfit;a[4]+=x.extraLoss;
}
function checkPlan(book,f,p,raw,w,cut){
  const h=p.minutes,plan=p.plan;
  const risk=raw[0].open*f.riskFraction;
  ensure(Number.isFinite(risk)&&risk>0&&risk<raw[0].open/2&&f.study===STUDY,'invalid_plan');
  const k=f.regime+'_'+h+'_';
  const outcomes=ACTIONS.map(a=>futureArm(raw,risk,a));
  const selected=outcomes[plan.choice];
  for(let i=0;i<12;i++)addTrial(book,k+i,outcomes[i].stress,outcomes[i].entered);
  const comparisons=[],exitChecks=[];
  for(const [index,side] of ['LONG','SHORT'].entries()){
    const base=outcomes[index*6];
    recordOpportunity(book,k+'vs'+side,base.net,selected.net);
    comparisons.push({side,vsWait:opportunities(base.net),vsChoice:attribution(base.net,selected.net),stress:attribution(base.stress,selected.stress)});
    // Reviews evaluate a separate virtual NOW position. Never invent a review
    // for an already stopped position. Padding consists only of real earlier bars.
    const pad=Math.max(0,61-h);
    const b=pad?w.window(f.start-pad*MIN,h+pad,cut):raw;
    if(!b){exitChecks.push({side,status:'missing_context'});continue}
    const z=compareExitPolicies(b,{source:SOURCE,asOf:cut,entryIndex:pad,reviewIndex:pad+4,
      holdMinutes:h,side,risk,costBps:1,slippageBps:1});
    if(!z.outcomes){exitChecks.push({side,status:z.status});continue}
    const fixed=z.outcomes.find(u=>u.policy==='HOLD_FIXED').netBps;
    const deltas=z.outcomes.map(u=>{
      const d=u.netBps-fixed;
      addTrial(book,k+side+u.policy,d);
      return d;
    });
    exitChecks.push({side,status:'compared',deltas,chosenDelta:deltas[POLICIES.indexOf(plan.exits[index])]});
  }
  recordOpportunity(book,k+'vsWAIT',0,selected.net);
  return {regime:f.regime,selected,comparisons,exitChecks,
    excluded:plan.avoid.map(i=>({i,...opportunities(outcomes[i].net)}))};
}
// Prequential, matched models only. Freeze a convex combination after 20 distinct
// dates. Evaluate on 20 subsequent dates, including against the two naive controls.
function blend(a,b,t){
  return {p:a.p*(1-t)+b.p*t,median:a.median*(1-t)+b.median*t};
}
async function modelPair(book,f,p,x){
  if(!p.analog||!x.analog||f.study!==STUDY)return;
  const z=book.pairs[p.minutes]??={train:0,valid:0,last:-1,sum:[0,0],test:[0,0,0,0,0,0,0],
    chain:'0'.repeat(64),stage:'train'};
  if(z.last>=f.day||z.valid>=20)return;
  if(z.train===20&&(f.day<=z.frozenDay||p.trialWeight!==z.weight))return;
  const a=x.benchmark,b=x.analog;
  z.last=f.day;
  z.chain=await hash(JSON.stringify([STUDY,z.chain,p.minutes,f.day,f.issuedAt,f.proof,p.benchmark,p.analog,x.proof,x.y]));
  if(z.train<20){
    z.sum[0]+=a.brier;z.sum[1]+=b.brier;
    if(++z.train===20){
      z.weight=Math.max(.1,Math.min(.9,(z.sum[0]+.01)/(z.sum[0]+z.sum[1]+.02)));
      z.frozenDay=book.day;z.stage='validation';
    }
    return;
  }
  // Validation forecasts must already have carried the frozen weight at issue.
  const v=blend(p.benchmark,p.analog,z.weight),err=(v.p-Number(x.y>0))**2;
  const values=[err,a.brier,b.brier,Math.abs(v.median-x.y),a.mae,b.mae,Math.abs(x.y)];
  values.forEach((x,i)=>z.test[i]+=x);
  if(++z.valid===20){
    const [e,ea,eb,m,ma,mb,m0]=z.test;
    z.stage=e<Math.min(ea,eb,5)&&m<Math.min(ma,mb,m0)?'review_required':'rejected';
    z.closedDay=book.day;
    z.evidence=await hash(JSON.stringify([STUDY,p.minutes,z.weight,z.chain,z.sum,z.test,z.closedDay]));
  }
}
async function approved(z,h,today,key=REVIEW_KEY,reviews=REVIEWS){
  if(!key||z?.stage!=='review_required'||z.valid!==20||z.train!==20||
     today<=z.closedDay||today>z.closedDay+30)return false;
  try{
    const matches=reviews.filter(r=>r.minutes===h&&r.evidence===z.evidence);
    if(matches.length!==1||!/^[a-f0-9]{128}$/.test(matches[0].signature))return false;
    const pub=await crypto.subtle.importKey('jwk',key,{name:'ECDSA',namedCurve:'P-256'},false,['verify']);
    const msg=JSON.stringify([STUDY,'shadow-only',h,z.weight,z.evidence,z.closedDay]);
    return await crypto.subtle.verify({name:'ECDSA',hash:'SHA-256'},pub,
      Uint8Array.from(matches[0].signature.match(/../g),x=>parseInt(x,16)),enc.encode(msg));
  }catch{return false}
}
async function planPaths(book,paths,s,today){
  const regime=phase(s);
  for(const p of paths){
    if(HOLDS.includes(p.minutes))p.plan=decide(book,regime,p.minutes);
    const pair=book.pairs[p.minutes];
    if(p.analog&&pair?.weight&&today>pair.frozenDay&&pair.stage==='validation')p.trialWeight=pair.weight;
    if(p.analog&&await approved(pair,p.minutes,today))
      p.weighted={...blend(p.benchmark,p.analog,pair.weight),weight:pair.weight,evidence:pair.evidence};
  }
  return regime;
}
function studyView(r){
  const b=r.study;
  if(!b)return null;
  return {version:b.version,phase:r.forecast?.regime??null,missing:b.missing,
    trials:Object.entries(b.rows).filter(([k])=>k.endsWith('_0')).reduce((n,[,v])=>n+v[5]+v[6],0),
    plans:r.forecast?.paths.filter(p=>p.plan).map(p=>[p.minutes,p.plan.choice,p.plan.reason,p.plan.avoid,p.plan.exits])??[],
    weighted:r.forecast?.paths.filter(p=>p.weighted).map(p=>p.minutes)??[],
    pairs:Object.entries(b.pairs).map(([h,x])=>[+h,x.train,x.valid,x.stage,x.evidence??null]),
    pairedBps:b.totals};
}
// END adaptive research v1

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
    const vsWait=arms.map(a=>opportunities(a.net));
    result.push({h,entry,status:'proxy',regime:phase(s),vsWait,proof:await w.proof(b),arms,exits});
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
  return {...safe,status,v4:r.v4?{version:4,paths:r.v4.study?.paths??0,prospective:r.v4.prospective,skill:r.v4.skill,products:r.v4.study?.products.length??0,priced:r.v4.study?.products.filter(p=>p.modelEur).length??0,context:r.v4.contextStatus,productStatus:r.v4.study?.productStatus,virtualActive:!!(r.v4.prospective&&(r.v4.study?.bestShadow?.d||r.v4.study?.paperProductChoice?.isin)),previous:r.v4.settlement?.status??null}:null,adaptive:studyView(r),quality:quality(r),recovered:r.recovered??null,slot:r.slot,issuedAt:r.issuedAt,sha:object.sha,prior:r.prior,
    archive:r.archive,bytes:object.size,capacity:r.capacity,storedAt:Date.parse(object.last_modified),
    input:r.input,forecast:r.forecast?.paths.length??0,start:r.forecast?.start??null,
    timely:r.forecast?Date.parse(object.last_modified)<r.forecast.start:false,
    replay:r.replay.map(x=>[x.h,x.status,x.arms?.length??0,x.exits?.filter(e=>e.policies).length??0]),
    cohort:r.cohort,missedHours:r.missedHours,training:r.memory.length};
}
// BEGIN V4 prospective, 30-minute paper research. Stored once inside the hourly journal.
const V4_HOLD=30, V4_WAITS=[0,1,3,5,10], V4_TRIALS=768;
const v4round=x=>Math.round(x*10000)/10000;
const v4positive=x=>Number.isFinite(x)&&x>0;
const v4date=t=>new Date(t).toISOString().slice(0,10);

// One indexed product read only when the existing account has free read headroom.
async function v4ProductRow(now,reference=false){
  try{
    const result=await cloudflare.request({method:'POST',path:'/graphql',body:{
      query:'query($id:String!,$day:Date!){viewer{accounts(filter:{accountTag:$id}){d1AnalyticsAdaptiveGroups(limit:1,filter:{date:$day}){sum{rowsRead}}}}}',
      variables:{id:accountId,day:v4date(now)}}});
    const rows=result.data?.viewer?.accounts?.[0]?.d1AnalyticsAdaptiveGroups?.[0]?.sum?.rowsRead;
    if(result.errors?.length||!Number.isSafeInteger(rows)||rows<0||rows+25>=3500000)return {reason:'product_quota_unknown_or_high'};
    const r=await cloudflare.request({method:'POST',path:'/accounts/'+accountId+'/d1/database/d9c090b0-2aef-49e7-bbcc-047645a8338f/query',
      body:{sql:'SELECT day,at,payload FROM bob_classic_morning_research_v1 WHERE id=1'}});
    const row=r.result?.[0]?.results?.[0];
    if(!r.success||typeof row?.payload!=='string'||row.payload.length>100000)return {reason:'product_snapshot_unavailable'};
    const out={row,sha:await hash(row.payload)};
    if(reference){
      // Index on (name,at DESC) where key!='default'. Do not scan stale history.
      const query=async(sql,params)=>{const r=await cloudflare.request({method:'POST',path:'/accounts/'+accountId+'/d1/database/d9c090b0-2aef-49e7-bbcc-047645a8338f/query',body:{sql,params}});return r.result?.[0]?.results??[]};
      try{
        const cached=(await query("SELECT at,payload FROM bob_window_report WHERE name='product-audit'",[]))[0];
        if(cached?.at*1000<=now&&typeof cached.payload==='string'&&cached.payload.length<1000000){
          const a=JSON.parse(cached.payload),membership=JSON.parse(row.payload);
          if(a.readOnly===true&&Date.parse(a.listUploadedAt)===Date.parse(membership.listReferenceAt)&&Array.isArray(a.items))
            out.terminal=a.items.filter(x=>x.state==='terminated'&&x.sourceStatusEvidence?.issuerVerified===true&&x.sourceStatusEvidence?.issuerTerminal===true).map(x=>x.isin);
        }
      }catch{/* Missing mirror cannot create a product or a terminal claim. */}
      try{
        const since=(now-2*MIN)/1000;
        const rows=await query("SELECT at,payload FROM bob_status_views_v1 WHERE name='signal-history' AND key!='default' AND at>=? AND at<=? ORDER BY at DESC LIMIT 3",[since,now/1000]);
        const def=await query("SELECT at,payload FROM bob_status_views_v1 WHERE name='signal-history' AND key='default' AND at>=? AND at<=?",[since,now/1000]);
        out.bob=v4BobSource([...rows,...def],now);
      }catch{out.bob={status:'bob_read_unavailable'}}
    }
    return out;
  }catch{return {reason:'product_snapshot_unavailable'}}
}
async function v4Request(){
  const now=Date.now(),src=await v4ProductRow(now);
  if(!src.row)return {status:src.reason};
  const p=JSON.parse(src.row.payload);
  if(src.row.day!==v4date(now)||!(src.row.at<=now)||p.realOrders!==false||p.executable!==false||
    p.scope!=='handset-membership-model-only'||!Array.isArray(p.items)||p.items.length>12)return {status:'invalid_membership'};
  const ids=p.items.filter(x=>!/^excluded/.test(x.state)&&/^DE000(?:F[A-H]|S[JQX])[A-Z0-9]{4}[0-9]$/.test(x.isin)).map(x=>x.isin);
  return {status:'membership',snapshot:src.sha,ids};
}
function v4Issuer(packet,input,now){
  const out=new Map();
  if(!input?.sha||packet?.snapshot!==input.sha||!Array.isArray(packet.rows)||packet.rows.length>12)return out;
  for(const r of packet.rows){
    if(!r||typeof r.isin!=='string'||out.has(r.isin))return new Map();
    if(!Number.isSafeInteger(r.checked)||r.checked>now||now-r.checked>15*MIN||r.day!==v4date(now)||
       !Number.isSafeInteger(r.id)||r.id<1||!Array.isArray(r.hashes)||r.hashes.length!==2||!r.hashes.every(x=>SHA.test(x)))continue;
    if(r.state==='issuer_inactive_or_barrier'||(r.state==='dated_issuer'&&typeof r.sourceTimeRaw==='string'&&
       r.sourceTimeRaw.slice(0,10)===r.day&&['LONG','SHORT'].includes(r.direction)&&[r.ko,r.strike,r.ratio].every(v4positive)))out.set(r.isin,r);
  }
  return out;
}
function v4Products(input,now,spot,packet){
  const out={snapshot:input?.sha??null,completeList:false,rows:[]};
  if(!input?.row)return {...out,status:input?.reason??'no_product_input'};
  try{
    const row=input.row,p=JSON.parse(row.payload),day=v4date(now),iso=x=>Date.parse(x);
    if(row.day!==day||!Number.isSafeInteger(row.at)||row.at>now||
       p.scope!=='handset-membership-model-only'||p.realOrders!==false||p.executable!==false||
       !(iso(p.listReferenceAt)<=now)||v4date(iso(p.listReferenceAt))!==day||
       !Array.isArray(p.items)||p.items.length>12||!p.items.every(i=>/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(i.isin))||
       new Set(p.items.map(i=>i.isin)).size!==p.items.length)return {...out,status:'invalid_product_snapshot'};
    out.completeList=p.completeOriginalList===true;
    const pair=p.learningLongPair,rc=p.modelTermsRecovery;
    const fxOK=pair?.schema==='classic-live-long-pair-v1'&&pair.fxSource==='BiQuote EUR/USD'&&
      SHA.test(pair.receipt)&&pair.receipt===rc?.receipt&&SHA.test(pair.key)&&pair.key===rc.key&&
      SHA.test(pair.inputSha)&&SHA.test(pair.ledgerSha)&&v4positive(pair.usdEur)&&pair.usdEur<2&&
      Number.isSafeInteger(pair.fxAt)&&Number.isSafeInteger(pair.observedAt)&&pair.fxAt<=pair.observedAt&&pair.observedAt<=now&&
      pair.observedAt-pair.fxAt<=MIN&&v4date(pair.fxAt)===day;
    const issuer=v4Issuer(packet,input,now);
    out.issuerProofs={};
    for(const item of p.items){
      const skip=reason=>out.rows.push({isin:item.isin,reason});
      if(input.terminal?.includes(item.isin)){skip('issuer_confirmed_terminated');continue}
      if(/excluded|closed|knocked|terminated/i.test(item.state)){skip(item.state);continue}
      const r=rc?.terms?.[item.isin],b=item.basis;
      let t,fx,fxAt;
      const direct=issuer.get(item.isin);
      if(direct){
        out.issuerProofs[item.isin]={id:direct.id,hashes:direct.hashes,checked:direct.checked,termsClock:direct.sourceTimeRaw??null,ko:direct.ko??null,strike:direct.strike??null,ratio:direct.ratio??null,direction:direct.direction??null,state:direct.state};
        if(direct.state==='issuer_inactive_or_barrier'){skip('issuer_inactive_or_barrier');continue}
        t=direct;if(fxOK){fx=pair.usdEur;fxAt=pair.fxAt}
      }else if(item.state==='intrinsic-only'&&item.currency==='EUR'&&item.termsBasis==='dated-issuer'&&item.termsDate===day&&
         b&&[iso(item.goldAt),iso(item.fxAt),iso(item.fxEffectiveAt)].every(x=>Number.isFinite(x)&&x<=now&&v4date(x)===day)&&
         Math.max(iso(item.goldAt),iso(item.fxAt),iso(item.fxEffectiveAt))-Math.min(iso(item.goldAt),iso(item.fxAt),iso(item.fxEffectiveAt))<=15000){
        t=b;fx=b.usdEur;fxAt=iso(item.fxAt);
      }else if(r?.contractClockVersion===2&&r.currency==='EUR'&&r.underlying==='XAU/USD'&&Number.isSafeInteger(r.checked)&&r.checked<=now&&
         ((r.termsBasis==='dated-issuer'&&r.termsDate===day&&v4date(r.checked)===day&&(r.validBefore===null||r.validBefore>now+V4_HOLD*MIN))||
          (r.termsBasis==='fixed-classic-before-maturity'&&Number.isSafeInteger(r.validBefore)&&r.validBefore>now+V4_HOLD*MIN))){
        t=r;if(fxOK){fx=pair.usdEur;fxAt=pair.fxAt}
      }
      if(!t||!['LONG','SHORT'].includes(t.direction)||![t.ko,t.strike,t.ratio].every(v4positive)){skip('contract_terms_unconfirmed');continue}
      const d=t.direction==='LONG'?1:-1;
      if(d*(t.ko-t.strike)<0||d*(spot-t.ko)<=0){skip('barrier_or_contract_out_of_range');continue}
      out.rows.push({isin:item.isin,d,ko:t.ko,strike:t.strike,ratio:t.ratio,fx:v4positive(fx)&&fx<2?fx:null,fxAt:fxAt??null});
    }
    return {...out,status:'observed_list'};
  }catch{return {...out,rows:[],status:'invalid_product_snapshot'}}
}
function v4Stats(values){
  const a=values.slice().sort((x,y)=>x-y),n=a.length,k=Math.max(1,Math.ceil(n*.05));
  const mean=a.reduce((s,x)=>s+x,0)/n,tail=a.slice(0,k).reduce((s,x)=>s+x,0)/k;
  return {mean:v4round(mean),tail:v4round(tail),utility:v4round(mean-.5*Math.max(0,-tail))};
}
// For each shadow position, stops use OHLC extremes. A close-based revision
// executes at the next open. The stop never loosens.
function v4Trade(path,d,wait,risk,terminal=true){
  if(wait>=path.length)return {net:0,held:0,state:'observing'};
  if(wait&&d*(path[wait-1].c-1)<=0)return {net:0,held:0,state:'no_entry'};
  const entry=path[wait].o;let stop=entry*(1-d*risk),best=entry,reverse=false;
  for(let i=wait;i<path.length;i++){
    const b=path[i],held=i-wait+1;let exit=null;
    if(reverse||d*(b.o-stop)<=0)exit=b.o;
    else if(d*((d>0?b.l:b.h)-stop)<=0)exit=stop;
    else if(terminal&&i===path.length-1)exit=b.c;
    if(exit!==null)return {entry,exit,stop,atOpen:reverse||d*(b.o-stop)<=0,net:(d*(exit/entry-1)-.0002*(1+exit/entry))*10000,held};
    best=d>0?Math.max(best,b.h):Math.min(best,b.l);
    const next=best-d*risk*entry;
    stop=d>0?Math.max(stop,next):Math.min(stop,next);
    reverse=held>=3&&d*(b.c-path[i-2].c)<0&&d*(b.c-entry)<0;
  }
  return {state:reverse?'exit_next_open':'holding',held:path.length-wait,stop,entry};
}
function v4Review(study,raw){
  const product=study.paperProductChoice?.isin?study.paperProductChoice:null;
  const decision=product??study.bestShadow;
  if(!decision.d)return {status:'no_virtual_position',checked:raw.length};
  if(!raw.length)return {status:'awaiting_first_bar',checked:0};
  const entry=raw[0].open;
  const bars=raw.map(b=>({o:b.open/entry,h:b.high/entry,l:b.low/entry,c:b.close/entry}));
  const x=v4Trade(bars,decision.d,decision.wait,study.riskFraction,bars.length===V4_HOLD);
  const max=x.exit!==undefined?decision.wait+x.held:bars.length;
  if(product){
    const hit=raw.slice(0,max).findIndex((b,i)=>{const extreme=x.atOpen&&i===max-1?b.open:decision.d>0?b.low:b.high;
      return decision.d*(extreme-product.ko)<=0});
    if(hit>=0)return {status:hit<decision.wait||x.state==='no_entry'||decision.d*(raw[decision.wait]?.open-product.ko)<=0?'unavailable_at_entry':'barrier_hit',checked:hit+1};
  }
  return {status:x.exit!==undefined?'closed':x.state,checked:raw.length,held:x.held,stop:x.stop===undefined?null:v4round(x.stop*entry)};
}
function v4Study(bars,products,regime,seed){
  const spot=bars.at(-1).close,legs=bars.slice(1).map((b,i)=>{
    const p=bars[i].close;
    return [b.open,b.high,b.low,b.close].map(v=>Math.log(v/p));
  });
  const drift=legs.reduce((n,r)=>n+r[3],0)/legs.length;
  const risk=Math.max(.0001,2*state(bars,60).atr/spot);
  const arms=[1,-1].flatMap(d=>V4_WAITS.map(wait=>({d,wait})));
  let rng=seed>>>0;
  const random=()=>((rng=(Math.imul(rng,1664525)+1013904223)>>>0)/4294967296);
  const scenarios=[],productRuns=products.rows.map(p=>({...p,hits:0,pnl:[],scored:[]}));
  for(const name of ['observed_blocks','zero_drift','reversed_drift','volatility_shock']){
    const values=arms.map(()=>[]),durations=arms.map(()=>[]);let up=0,pullUp=0,pullDown=0;
    for(let n=0;n<V4_TRIALS;n++){
      let index=0,level=1,low=1,high=1;const path=[];
      for(let t=0;t<V4_HOLD;t++){
        if(t%5===0)index=Math.floor(random()*legs.length);
        const leg=legs[index++%legs.length],scale=name==='volatility_shock'?1.75:1;
        const shift=name==='zero_drift'?-drift:name==='reversed_drift'?-2*drift:0;
        // Tilt/scale the entire observed minute, retaining valid OHLC and gaps.
        const prices=leg.map(v=>level*Math.exp(scale*v+shift));
        const b={o:prices[0],h:prices[1],l:prices[2],c:prices[3]};
        if(!prices.every(v4positive))throw Error('v4_invalid_path');
        path.push(b);level=b.c;low=Math.min(low,b.l);high=Math.max(high,b.h);
      }
      if(level>1){up++;if(low<=1-risk/2)pullUp++}
      if(level<1&&high>=1+risk/2)pullDown++;
      const trades=arms.map(({d,wait},i)=>{const x=v4Trade(path,d,wait,risk);values[i].push(x.net);if(x.held)durations[i].push(x.held);return x});
      for(const p of productRuns){
        if(!p.d)continue;
        const crossed=price=>p.d*(price*spot-p.ko)<=0;
        const barrier=path.findIndex(b=>crossed(p.d>0?b.l:b.h));
        if(name==='observed_blocks')p.hits+=Number(barrier>=0);
        if(!p.fx)continue;
        const intrinsic=g=>Math.max(0,p.d*(g*spot-p.strike))*p.ratio*p.fx;
        V4_WAITS.forEach((wait,j)=>{
          const outcomes=p.pnl[j]??=[],x=trades[(p.d>0?0:5)+j];
          if(!x.held||(barrier>=0&&barrier<wait)||crossed(path[wait].o)){outcomes.push(0);return}
          const ask=intrinsic(x.entry)*1.0055,qty=Math.floor(999/ask),end=wait+x.held-1;
          if(!Number.isSafeInteger(qty)||qty<1||qty>1000000){outcomes.push(0);return}
          const knocked=barrier>=0&&(barrier<end||barrier===end&&(!x.atOpen||crossed(path[end].o)));
          outcomes.push(qty*((knocked?0:intrinsic(x.exit)*.9945)-ask)-2);
        });
      }
    }
    for(const p of productRuns){if(p.pnl.length){p.scored.push(p.pnl.map(v4Stats));p.pnl=[]}}
    scenarios.push({name,pUp:up/V4_TRIALS,pPullThenUp:pullUp/V4_TRIALS,pRallyThenDown:pullDown/V4_TRIALS,
      arms:values.map((a,i)=>({...arms[i],...v4Stats(a),meanHeld:durations[i].length?v4round(durations[i].reduce((s,x)=>s+x,0)/durations[i].length):null}))});
  }
  const base=scenarios[0],candidates=base.arms.map((a,i)=>({...a,worstUtility:Math.min(...scenarios.map(s=>s.arms[i].utility))}));
  const best=candidates.reduce((b,a)=>a.worstUtility>b.worstUtility?a:b,{d:0,wait:null,worstUtility:0,meanHeld:null});
  let paperProductChoice={isin:null,wait:null,worstUtilityEur:0};
  for(const p of productRuns){
    if(p.scored.length!==scenarios.length)continue;
    for(let i=0;i<V4_WAITS.length;i++){
      const worst=Math.min(...p.scored.map(row=>row[i].utility));
      if(worst>paperProductChoice.worstUtilityEur)paperProductChoice={isin:p.isin,d:p.d,wait:V4_WAITS[i],
        worstUtilityEur:worst,ko:p.ko,strike:p.strike,ratio:p.ratio,fx:p.fx,fxAt:p.fxAt};
    }
  }
  return {version:4,regime,inputSpot:spot,paperProductChoice,minutes:V4_HOLD,seed,paths:V4_TRIALS*scenarios.length,riskFraction:risk,
    modelUp:base.pUp,pullbackThenRise:base.pPullThenUp,thresholdFraction:risk/2,
    countercases:scenarios.map(s=>({name:s.name,pUp:s.pUp,bestUtilityBps:Math.max(0,...s.arms.map(a=>a.utility))})),
    invalidation:{side:base.pUp>.5?1:base.pUp<.5?-1:0,adverseFraction:risk,anchor:'first_target_open'},
    directionContested:Math.min(...scenarios.map(s=>s.pUp))<=.5&&Math.max(...scenarios.map(s=>s.pUp))>=.5,
    bestShadow:best,waiting:base.arms.map((a,i)=>({...a,pairedMeanVsNowBps:v4round(a.mean-base.arms[a.d>0?0:5].mean),worstUtilityBps:candidates[i].worstUtility})),
    issuerProofs:products.issuerProofs??{},noTradeNetBps:0,productSnapshot:products.snapshot,completeList:products.completeList,productStatus:products.status,
    products:productRuns.map(p=>p.reason?{isin:p.isin,reason:p.reason}:{isin:p.isin,side:p.d,koConditional:p.hits/V4_TRIALS,
      modelEur:p.scored.length===scenarios.length?p.scored[0].map((v,i)=>({wait:V4_WAITS[i],...v,
        advantageVsNow:v4round(v.mean-p.scored[0][0].mean),worstUtility:Math.min(...p.scored.map(a=>a[i].utility))})):null,fxAt:p.fxAt,status:'conditional_on_active_model_only'})};
}
const V4_FEEDS={
  usd:['https://www.ecb.europa.eu/','EURUSD'],chf:['https://www.ecb.europa.eu/','EURCHF'],
  yield10:['https://home.treasury.gov/','US10Y'],fed:['https://www.federalreserve.gov/','FOMC']
};
async function v4VerifiedFactors(feed){
  const result={};
  for(const k of Object.keys(V4_FEEDS)){
    const v=feed?.[k];
    if(!v||!SHA.test(v.digest))continue;
    if(v.proofType==='official_page_projection'){
      if(await hash(JSON.stringify([v.url,v.date,v.unit,v.value]))!==v.digest)continue;
    }else if(v.proofType!==undefined&&v.proofType!=='source_xml')continue;
    result[k]=v;
  }
  return result;
}
function v4Context(feed,previous,now){
  const latest={...(previous??{})},features={},status={};
  for(const [k,[origin,unit]] of Object.entries(V4_FEEDS)){
    const v=feed?.[k],old=latest[k];
    status[k]=old?'no_new_observation':'unavailable';
    if(!v)continue;
    const official=typeof v.url==='string'&&v.url.length<450&&v.url.startsWith(origin)&&
      (k==='fed'?/^https:\/\/www\.federalreserve\.gov\/(feeds\/press_monetary\.xml|newsevents\/pressreleases\/monetary\d{8}[a-z]\d*\.htm)$/.test(v.url):
       k==='yield10'?v.url.startsWith(origin+'resource-center/data-chart-center/interest-rates/'):
       v.url.startsWith(origin+'stats/'));
    const dated=/^\d{4}-\d{2}-\d{2}$/.test(v.date)&&Number.isFinite(Date.parse(v.date))&&v4date(Date.parse(v.date))===v.date;
    if(!official||!dated||v.unit!==unit||!Number.isSafeInteger(v.seen)||v.seen>now||now-v.seen>60*MIN||
       v.date>v4date(v.seen)||v.seen-Date.parse(v.date)>7*DAY||!SHA.test(v.digest)||
       (k==='fed'?!(Number.isSafeInteger(v.value)&&v.value<=v.seen&&v4date(v.value)===v.date):
        !v4positive(v.value)||v.value>(k==='yield10'?30:10))){status[k]='invalid_or_stale';continue}
    if(old&&v.date<=old.date){status[k]=v.date===old.date&&v.value===old.value?'unchanged':'older_or_revised';continue}
    latest[k]={date:v.date,value:v.value,seen:v.seen,url:v.url,digest:v.digest,proofType:v.proofType??'source_xml'};
    status[k]='observed';
    if(k==='fed'){if(now-v.value<=60*MIN)features[k]=1}
    else if(old&&Date.parse(v.date)-Date.parse(old.date)<=7*DAY){
      const delta=k==='yield10'?(v.value-old.value)*100:(v.value/old.value-1)*10000;
      if(delta!==0)features[k]=v4round(delta);
    }
  }
  return {latest,features,status};
}
function v4BobSource(rows,now){
  const candidates=[];
  for(const report of rows){
    if(!(report.at*1000<=now&&report.at*1000>=now-2*MIN)||typeof report.payload!=='string'||report.payload.length>524288)continue;
    const p=JSON.parse(report.payload);
    if(p.readOnly!==true||!Array.isArray(p.records)||p.records.length>1000)continue;
    for(const r of p.records){
      const seen=Date.parse(r.recordedAt);
      if(r.origin==='background'&&Number.isFinite(seen)&&seen<=report.at*1000&&now-seen<=2*MIN)candidates.push({r,seen});
    }
  }
  candidates.sort((a,b)=>b.seen-a.seen);
  const c=candidates[0],r=c?.r;
  if(!r)return {status:'no_contemporaneous_bob_original'};
  if(candidates.some(a=>a.seen===c.seen&&(a.r.id!==r.id||a.r.direction!==r.direction))||
     r.ruleVersion!=='intraday-trend-follow-v7'||!SHA.test(r.id)||!/^[a-f0-9]{40}$/.test(r.build)||
     !['LONG','SHORT','NEUTRAL'].includes(r.direction)||r.marketEvaluable!==true||r.startEvidenceStatus!=='valid'||
     !Number.isSafeInteger(r.priceAt)||r.priceAt>c.seen||now-r.priceAt>2*MIN||!v4positive(r.price))
    return {status:'bob_original_not_eligible'};
  return {status:'original_signal',at:c.seen,id:r.id,build:r.build,d:r.direction==='LONG'?1:r.direction==='SHORT'?-1:0};
}
function v4FreezeReference(bob,contracts,issuedAt){
  if(bob?.status!=='original_signal')return {status:bob?.status??'no_contemporaneous_bob_original'};
  if(issuedAt<bob.at||issuedAt-bob.at>2*MIN)return {status:'bob_signal_expired'};
  if(!bob.d)return {...bob,choice:{isin:null}};
  // Fixed, outcome-blind mapping for the standardized signal comparison.
  const rows=(contracts?.rows??[]).filter(p=>p.d===bob.d&&v4positive(p.fx)).sort((a,b)=>a.isin.localeCompare(b.isin));
  return rows.length?{...bob,choice:{...rows[0],wait:0}}:{...bob,status:'no_comparable_contract'};
}
function v4NetEur(choice,raw,risk,feePerOrder=1,adjustment=.0055){
  if(!choice)return null;
  if(choice.isin===null)return {netEur:0,state:'cash',units:0,feesEur:0};
  if(![1,-1].includes(choice.d)||!V4_WAITS.includes(choice.wait)||![choice.ko,choice.strike,choice.fx,choice.ratio,risk].every(v4positive))return null;
  const origin=raw[0].open,bars=raw.map(b=>({o:b.open/origin,h:b.high/origin,l:b.low/origin,c:b.close/origin}));
  const x=v4Trade(bars,choice.d,choice.wait,risk),wait=choice.wait;
  const crossed=price=>choice.d*(price-choice.ko)<=0;
  const barrier=raw.findIndex(b=>crossed(choice.d>0?b.low:b.high));
  if(!x.held||barrier>=0&&barrier<wait||crossed(raw[wait].open))return {netEur:0,state:'no_fill',units:0,feesEur:0};
  const intrinsic=g=>Math.max(0,choice.d*(g-choice.strike))*choice.ratio*choice.fx;
  const ask=intrinsic(origin*x.entry)*(1+adjustment),units=Math.floor((1000-feePerOrder)/ask),end=wait+x.held-1;
  if(!Number.isSafeInteger(units)||units<1||units>1000000)return {netEur:0,state:'no_fill',units:0,feesEur:0};
  const ko=barrier>=0&&(barrier<end||barrier===end&&(!x.atOpen||crossed(raw[end].open)));
  const bid=ko?0:intrinsic(origin*x.exit)*(1-adjustment);
  return {netEur:v4round(units*(bid-ask)-2*feePerOrder),feesEur:2*feePerOrder,units,state:ko?'knockout':'closed',entryMinute:wait+1,exitMinute:(ko?barrier:end)+1};
}
function v4Compare(prev,raw){
  const risk=prev.study.riskFraction,aurum=v4NetEur(prev.study.paperProductChoice,raw,risk);
  const ref=prev.reference,bob=ref?.status==='original_signal'?v4NetEur(ref.choice,raw,risk):null;
  const costSensitivity=[['CH_SG_BNP_OTC_if_applicable',.5,.0055],['double_execution_adjustment',1,.011]].map(([label,fee,spread])=>{
    const a=v4NetEur(prev.study.paperProductChoice,raw,risk,fee,spread);
    const b=ref?.status==='original_signal'?v4NetEur(ref.choice,raw,risk,fee,spread):null;
    return {label,feePerOrderEur:fee,adjustmentPerSide:spread,aurumEur:a?.netEur??null,bobEur:b?.netEur??null,
      cashEur:0,pairedDeltaEur:a&&b?v4round(a.netEur-b.netEur):null};
  });
  return {protocol:'v4-paired-eur-1',costSensitivity,capitalEur:1000,cashNetEur:0,aurum,bob,
    reference:ref?.status??'no_precommitted_bob',deltaVsCashEur:aurum?.netEur??null,
    deltaVsBobEur:aurum&&bob?v4round(aurum.netEur-bob.netEur):null,brokerCostsVerified:false};
}
// Original Bob model-account ledger, shared read-only. Select the profile before outcomes.
const CLASSIC_PROFILE='normal1000dec',CLASSIC_CAMPAIGN='classic-model-price-20261210';
const CLASSIC_PROFILES=['trend800nov','normal1000nov','ema3000nov','noema5000nov','trend1000dec',CLASSIC_PROFILE,'early1000dec','early5m1000nov'];
let classicQuotaOk=false;
async function classicCapacity(){
  if(classicQuotaOk)return;
  const now=new Date(),query='query($id:String!,$from:Time!,$to:Time!){viewer{accounts(filter:{accountTag:$id}){usage:durableObjectsPeriodicGroups(limit:1,filter:{datetime_geq:$from,datetime_leq:$to}){sum{rowsRead}} calls:durableObjectsInvocationsAdaptiveGroups(limit:1,filter:{datetime_geq:$from,datetime_leq:$to}){sum{requests}}}}}';
  const r=await cloudflare.request({method:'POST',path:'/graphql',body:{query,variables:{id:accountId,from:now.toISOString().slice(0,10)+'T00:00:00Z',to:now.toISOString()}}});
  const a=r.data?.viewer?.accounts?.[0],reads=a?.usage?.[0]?.sum?.rowsRead,calls=a?.calls?.[0]?.sum?.requests;
  ensure(!r.errors?.length&&Number.isSafeInteger(reads)&&reads>=0&&reads+512<3500000&&Number.isSafeInteger(calls)&&calls>=0&&calls+4<70000,'bob_free_capacity');
  classicQuotaOk=true;
}
async function classicRead(queries){
  await classicCapacity();
  const response=await cloudflare.request({method:'POST',path:'/accounts/'+accountId+'/workers/durable_objects/namespaces/8c6bd9657e3340ef91ff73eb705b8193/query/v2',
    body:{durable_object_name:CLASSIC_CAMPAIGN,jurisdiction:'none',queries}});
  const results=response.result?.results;
  ensure(response.success!==false&&results?.length===queries.length&&results.every(x=>x.meta?.rows_written===0&&Array.isArray(x.rows)),'bob_original_read');
  return results.map(x=>x.rows);
}
async function classicAnchor(){
  try{
    const [rows]=await classicRead([{sql:'SELECT s.minute,s.sha,s.payload,r.receipt FROM mp_state s JOIN mp_receipts r ON r.minute=s.minute WHERE s.id=1'}]);
    ensure(rows.length===1,'bob_anchor_absent');
    const [minute,sha,payload,receipt]=rows[0],r=JSON.parse(receipt),s=JSON.parse(payload),a=s.accounts?.[CLASSIC_PROFILE],cost=s.costAssumptions;
    const now=Date.now();
    ensure(payload.length<200000&&SHA.test(sha)&&await hash(payload)===sha&&r.receiptSha===sha&&r.checked===8&&r.priceCount>0&&
      minute%MIN===0&&now-minute<2*MIN&&s.lastMinute===minute&&s.campaign===CLASSIC_CAMPAIGN&&s.version==='intrinsic-paper-v1'&&s.modelOnly===true&&s.realOrders===false&&
      a?.profile===CLASSIC_PROFILE&&a.initialCapital===1000&&a.day===v4date(minute)&&a.checkedAt>=minute&&a.checkedAt<minute+MIN&&a.checkedAt<=now&&
      a.lastGoldAt===r.goldAt&&a.lastGoldAt<=a.checkedAt&&a.checkedAt-a.lastGoldAt<2*MIN&&a.endAt>a.checkedAt&&
      cost?.halfSpread===.005&&cost.slippagePerSide===.0005&&cost.feePerOrderEur===1,'bob_anchor_invalid');
    if(a.position!==null||a.unknown!==0||!v4positive(a.cash)||a.cash!==a.equity)return {status:'open_or_unresolved'};
    ensure(Number.isSafeInteger(a.entries)&&a.entries>=0&&a.entries===a.exits&&Number.isSafeInteger(s.startAt)&&s.startAt<=minute,'bob_account_invalid');
    return {status:'verified_flat',profile:CLASSIC_PROFILE,campaign:CLASSIC_CAMPAIGN,minute,sha,checkedAt:a.checkedAt,startAt:s.startAt,
      cash:a.cash,entries:a.entries,fees:a.fees};
  }catch{return {status:'bob_anchor_unavailable'}}
}
async function classicPeriod(start,opening,aurum,retrospective=false){
  const fail=status=>({status,profile:CLASSIC_PROFILE,netEur:null});
  try{
    if(opening?.status!=='verified_flat')return fail(opening?.status??'no_opening_anchor');
    const last=start+29*MIN;
    const first=retrospective?start:opening.minute+MIN,until=retrospective?opening.minute:last;
    ensure(start%MIN===0&&opening.profile===CLASSIC_PROFILE&&opening.campaign===CLASSIC_CAMPAIGN&&opening.startAt<=start&&
      (retrospective?opening.entries===0&&opening.cash===1000&&opening.fees===0&&opening.minute>=last:
       opening.checkedAt<start&&opening.minute<start&&start-opening.minute<=3*MIN)&&
      until-first<=120*MIN&&Date.now()>=last+MIN,'bob_boundary_unverified');
    const params=[first,until];
    const [receipts,payloads]=await classicRead([
      {sql:'SELECT minute,sha,prior_sha,receipt FROM mp_receipts WHERE minute>=? AND minute<=? ORDER BY minute',params},
      {sql:'SELECT minute,payload FROM mp_events WHERE minute>=? AND minute<=? ORDER BY minute',params}]);
    const length=(until-first)/MIN+1;
    ensure(receipts.length===length&&payloads.length<=length,'bob_receipt_gap');
    const byMinute=new Map(payloads),empty=await hash(JSON.stringify(Object.fromEntries(CLASSIC_PROFILES.map(p=>[p,[]]))));
    const positions=new Map();let cashDelta=0,fees=0,fills=0,previous=retrospective?null:opening.sha,firstSha,lastSha;
    for(const [i,[t,sha,prior,raw]] of receipts.entries()){
      const r=JSON.parse(raw);
      ensure(t===first+i*MIN&&SHA.test(sha)&&SHA.test(prior)&&(!previous||previous===prior)&&r.receiptSha===sha&&r.priorSha===prior&&
        r.checked===8&&r.priceCount>0&&SHA.test(r.inputSha)&&Number.isSafeInteger(r.goldAt)&&r.goldAt>=t-MIN&&r.goldAt<t+MIN&&
        Number.isSafeInteger(r.fxAt)&&r.fxAt>=t-2*MIN&&r.fxAt<t+MIN,'bob_receipt_invalid');
      previous=sha;if(t===start)firstSha=sha;if(t===last)lastSha=sha;
      const payload=byMinute.get(t);
      if(payload===undefined){ensure(r.eventSha===empty,'bob_missing_event');continue}
      ensure(typeof payload==='string'&&payload.length<200000&&await hash(payload)===r.eventSha,'bob_event_digest');
      const events=JSON.parse(payload)[CLASSIC_PROFILE];ensure(Array.isArray(events),'bob_event_shape');
      for(const e of events){
        ensure(!retrospective&&t>=start&&t<=last&&e.at>=t&&e.at<t+MIN&&e.modelOnly===true&&e.executable===false&&
          SHA.test(e.caseId)&&typeof e.isin==='string'&&Number.isSafeInteger(e.units)&&e.units>0&&Number.isFinite(e.costModelEur)&&e.costModelEur>=1,'bob_event_ineligible');
        const pos=positions.get(e.caseId);
        if(e.kind==='model-entry'){
          ensure(!pos&&positions.size===0&&v4positive(e.modelEntryPrice),'bob_entry_invalid');
          positions.set(e.caseId,{isin:e.isin,units:e.units});cashDelta-=e.units*e.modelEntryPrice;
        }else{
          ensure(pos&&pos.isin===e.isin&&e.units<=pos.units&&v4positive(e.modelExitPrice),'bob_exit_unverified');
          cashDelta+=e.units*e.modelExitPrice;pos.units-=e.units;if(!pos.units)positions.delete(e.caseId);
        }
        const price=e.kind==='model-entry'?e.modelEntryPrice:e.modelExitPrice;
        ensure(Math.abs(e.costModelEur-(1+e.units*price*.0005))<.000001,'bob_fee_mismatch');
        cashDelta-=e.costModelEur;fees+=e.costModelEur;fills++;
      }
    }
    ensure(firstSha&&lastSha&&(!retrospective||previous===opening.sha),'bob_terminal_digest');
    if(positions.size)return fail('position_open_at_end');
    const net=v4round(cashDelta),normalized=v4round(cashDelta*1000/opening.cash);
    return {status:'verified_flat_to_flat',scope:retrospective?'retrospective_account':'predeclared_account',profile:CLASSIC_PROFILE,
      minutes:30,firstSha,lastSha,anchorSha:opening.sha,openingCapitalEur:opening.cash,fills,explicitFeesAndSlippageEur:v4round(fees),netEur:net,
      netPer1000Eur:normalized,aurumMinusBobPer1000Eur:Number.isFinite(aurum)?v4round(aurum-normalized):null};
  }catch{return fail('incomplete_or_conflicting_bob_evidence')}
}

async function v4Acceptance(){
  await capacity();
  const latest=(await list())[0];
  if(!latest)return {status:'no_checkpoint'};
  const record=await restore(latest),launch=record.v4?null:await v4LaunchReceipt(latest),v=record.v4??launch?.v;
  const receipt=launch?.receiptAt??Date.parse(latest.last_modified);
  if(!v)return {status:'no_v4'};
  const last=v.settlement??null;
  if(!v.prospective)return {status:'no_new_window',last};
  if(receipt>=v.start)return {status:'late_original',last};
  const raw=await get(src+'head.json'),head=raw instanceof Uint8Array?JSON.parse(decode(raw)):typeof raw==='string'?JSON.parse(raw):raw;
  validateHead(head);
  const cut=head.after[0],now=Date.now();
  if(cut>now||cut<v.start+31*MIN||now<v.start+31*MIN)return {status:'awaiting_originals',start:v.start,through:cut,last};
  if(cut-v.start>6*hour)return {status:'outside_read_budget',last};
  const w=await readBars(head,v.start),bars=w.window(v.start,30,cut);
  if(!bars)return {status:'missing_originals',last};
  const settlement=v4Learn({phases:{},factors:{},missing:0},v,bars,true);
  const anchor=v.classicReference??await classicAnchor();
  const bobAccount=await classicPeriod(v.start,anchor,settlement.comparison.aurum?.netEur,!v.classicReference);
  return {status:'verified_replay',bobAccount,start:v.start,committedAt:receipt,checkpoint:launch?.sha??latest.sha,proof:await w.proof(bars),
    minutes:bars.length,comparison:settlement.comparison,virtualAlternatives:settlement.compared,review:settlement.review,hypothesis:settlement.hypothesis,actualBps:settlement.actualBps};
}

function v4Learn(book,prev,bars,timely){
  if(!prev?.prospective||!prev.study)return null;
  if(!bars||!timely){book.missing++;return {status:'missing_or_late'}}
  const start=bars[0].open,actual=(bars.at(-1).close/start-1)*10000;
  const norm=bars.map(b=>({o:b.open/start,h:b.high/start,l:b.low/start,c:b.close/start}));
  const s=prev.study,day=v4date(prev.start),p=s.modelUp,truth=Number(actual>0);
  const key=s.regime,rows=book.phases[key]??=[];
  if(!rows.some(r=>r.day===day)){
    rows.push({day,brier:(p-truth)**2,hit:p===.5?.5:Number((p>.5)===Boolean(truth))});
    if(rows.length>90)rows.shift();
  }
  for(const [k,x] of Object.entries(prev.features??{})){
    const samples=book.factors[k]??=[];
    if(samples.some(r=>r.day===day))continue;
    samples.push({day,x,y:v4round(actual)});
    if(samples.length>90)samples.shift();
  }
  const a=s.bestShadow;
  const compared=s.waiting.map(({d,wait})=>{const r=v4Trade(norm,d,wait,s.riskFraction);return {d,wait,netBps:v4round(r.net),minutes:r.held}});
  const testedSide=p>.5?1:p<.5?-1:0;
  const broken=testedSide?bars.findIndex(b=>testedSide*((testedSide>0?b.low:b.high)/start-1)<=-s.riskFraction):-1;
  const comparison=v4Compare(prev,bars);
  const totals=book.comparison??={windows:0,aurumCashPairs:0,bobPairs:0,aurumNetVsCash:0,aurumNetVsBob:0,bobMissing:0};
  totals.windows++;
  if(comparison.deltaVsCashEur!==null){totals.aurumCashPairs++;totals.aurumNetVsCash+=comparison.deltaVsCashEur}
  if(comparison.deltaVsBobEur!==null){totals.bobPairs++;totals.aurumNetVsBob+=comparison.deltaVsBobEur}else totals.bobMissing++;
  return {status:'observed_minute_replay',comparison,hypothesis:{side:testedSide,invalidatedAtMinute:broken<0?null:broken+1,
      directionCorrect:testedSide?testedSide*actual>0:null},minutes:bars.length,actualBps:v4round(actual),brier:(p-truth)**2,
    review:v4Review(s,bars),selected:a.d?compared.find(x=>x.d===a.d&&x.wait===a.wait):{d:0,netBps:0,minutes:0},compared};
}
function v4Skill(book,regime,day){
  const rows=(book.phases[regime]??[]).filter(r=>r.day<day),n=rows.length;
  const mean=n?rows.reduce((s,r)=>s+r.brier,0)/n:null;
  const hit=n?rows.reduce((s,r)=>s+r.hit,0)/n:null,z=1.96;
  const ci=n>=20?[ -1,1 ].map(d=>v4round((hit+z*z/(2*n)+d*z*Math.sqrt(hit*(1-hit)/n+z*z/(4*n*n)))/(1+z*z/n))):null;
  return {priorDays:n,hitRateInterval:ci,brier:mean,referenceBrier:.25,status:n<20?'insufficient_days':mean>=.25?'no_skill_vs_reference':'descriptive_advantage',
    observedHitRate:n>=20?rows.reduce((s,r)=>s+r.hit,0)/n:null,validatedPredictability:null};
}
function v4Responses(book){
  return Object.fromEntries(Object.entries(V4_FEEDS).map(([k])=>{
    const rows=book.factors[k]??[],n=rows.length;
    if(n<20)return [k,{days:n,status:'insufficient_paired_dates'}];
    const avg=a=>a.reduce((s,x)=>s+x,0)/a.length,ys=rows.map(r=>r.y),y=avg(ys);
    if(k==='fed')return [k,{days:n,status:'descriptive_after_observation',meanGoldBps:v4round(y)}];
    const x=avg(rows.map(r=>r.x)),den=rows.reduce((s,r)=>s+(r.x-x)**2,0);
    return [k,{days:n,status:den?'descriptive_after_observation':'no_variation',
      slope:den?v4round(rows.reduce((s,r)=>s+(r.x-x)*(r.y-y),0)/den):null}];
  }));
}

// One immutable live transition for the already published V3 checkpoint on release day.
function v4Display(v){
  const s=v?.study;
  if(!s)return {status:'input_unavailable',action:'WAIT'};
  const choice=s.paperProductChoice,product=s.products.find(p=>p.isin===choice?.isin);
  const euro=product?.modelEur?.find(a=>a.wait===choice.wait);
  const arm=product?s.waiting.find(a=>a.d===choice.d&&a.wait===choice.wait):null;
  return {label:'Virtuelle Goldanalyse',action:'WAIT',validated:false,horizonMinutes:s.minutes,
    modelRise:s.modelUp,modelPullbackThenRise:s.pullbackThenRise,priorRegimeDays:v.skill?.priorDays??0,
    validatedPredictability:null,challengedDirection:s.directionContested,
    adverseFractionFromTargetOpen:s.invalidation.adverseFraction,modelProduct:choice?.isin??null,
    modelWaitMinutes:euro?choice.wait:null,modelWaitingAdvantageEur:euro?.advantageVsNow??null,
    spotProxyMeanHoldingMinutes:arm?.meanHeld??null,position:euro?'conditional_paper_candidate':'cash',
    productCount:s.products.length,priceable:s.products.filter(p=>p.modelEur).length};
}
async function v4LatestView(){
  await capacity();
  const checkpoint=(await list())[0];
  if(!checkpoint)return {status:'no_checkpoint'};
  const r=await restore(checkpoint),launch=r.v4?null:await v4LaunchReceipt(checkpoint),v=r.v4??launch?.v;
  return {status:v?'verified_private_view':'v4_not_yet_recorded',checkpoint:launch?.sha??checkpoint.sha,
    start:v?.start??null,storedAt:launch?.receiptAt??Date.parse(checkpoint.last_modified),view:v4Display(v),
    lastBobAccount:v?.settlement?.bobAccount??null,bobAccountHistory:v?.book?.classicComparison??null};
}
const V4_PARENT='bbb77ddd2409e5b8171887d6c62f258d29f363c1d37903b0445c1bd0c85b7ebd';
const V4_LAUNCH='research/aurum-v4-launch/'+V4_PARENT+'/';
async function v4LaunchReceipt(parent){
  if(parent?.sha!==V4_PARENT)return null;
  const r=await cloudflare.request({method:'GET',path:root,query:{prefix:V4_LAUNCH,per_page:2}});
  ensure(r.success&&!r.result_info?.is_truncated&&r.result.length<=1,'ambiguous_v4_launch');
  if(!r.result.length)return null;
  const o=r.result[0];
  ensure(o.size>0&&o.size<65536,'v4_launch_size');
  const blob=await get(o.key),sha=await hash(blob);
  ensure(blob.length===o.size&&o.key===V4_LAUNCH+sha+'.json.gz','v4_launch_digest');
  const v=JSON.parse(decode(await zip(blob,true))),receiptAt=Date.parse(o.last_modified);
  ensure(v.version===4&&v.parent===V4_PARENT&&v.prospective===true&&v.realOrders===false&&v.action==='WAIT'&&
    v.issuedAt>=Date.parse(parent.last_modified)&&v.issuedAt<parent.hour+hour&&v.start===(Math.floor(v.issuedAt/MIN)+1)*MIN&&
    v.start+31*MIN<=parent.hour+hour&&Number.isFinite(receiptAt)&&receiptAt>=v.issuedAt-2000,'v4_launch_identity');
  return {v,receiptAt,sha};
}
async function v4Launch(){
  await capacity();
  const parent=(await list())[0];
  if(parent?.sha!==V4_PARENT)return {status:'launch_parent_no_longer_current'};
  const summary=(r,status)=>({...safe,status,sha:r.sha,storedAt:r.receiptAt,start:r.v.start,timely:r.receiptAt<r.v.start,
    paths:r.v.study.paths,listed:r.v.study.products.length,priced:r.v.study.products.filter(x=>x.modelEur).length,
    virtualActive:!!(r.v.study.bestShadow.d||r.v.study.paperProductChoice.isin),productCash:!r.v.study.paperProductChoice.isin,
    factors:r.v.contextStatus,skill:r.v.skill});
  const previous=await v4LaunchReceipt(parent);
  if(previous)return summary(previous,'v4_launch_restored');
  const prior=await restore(parent);
  ensure(prior.observerRevision===3&&!prior.v4&&Math.floor(Date.now()/hour)*hour===parent.hour,'ineligible_v4_launch');
  const calculated=await v4Preview(true);
  if(!calculated.study)return calculated;
  const context=v4Context(await v4VerifiedFactors(options?.factors),null,Date.now());
  const book={phases:{},factors:{},missing:0};
  const issuedAt=Date.now(),start=(Math.floor(issuedAt/MIN)+1)*MIN;
  ensure(start+31*MIN<=parent.hour+hour,'launch_too_late');
  const v={...safe,version:4,parent:parent.sha,issuedAt,start,prospective:true,book,inputProof:calculated.inputProof,
    inputEnd:calculated.sourceEnd,study:calculated.study,skill:v4Skill(book,calculated.study.regime,v4date(start)),factorLatest:context.latest,
    features:context.features,contextStatus:context.status};
  const bytes=await zip(enc.encode(JSON.stringify(v))),sha=await hash(bytes);
  ensure((await list())[0]?.sha===parent.sha&&!(await v4LaunchReceipt(parent))&&Date.now()<start,'launch_race');
  await cloudflare.request({method:'PUT',path:root+'/'+V4_LAUNCH+sha+'.json.gz',contentType:'application/octet-stream',body:bytes});
  const saved=await v4LaunchReceipt(parent);
  ensure(saved?.sha===sha,'launch_readback');
  return summary(saved,'v4_launch_recorded');
}
async function v4LiveReview(){
  const now=Date.now();
  await capacity();
  const checkpoint=(await list())[0];
  if(!checkpoint)return {status:'no_checkpoint'};
  const record=await restore(checkpoint),launch=record.v4?null:await v4LaunchReceipt(checkpoint),v=record.v4??launch?.v;
  if(!v?.prospective||(launch?.receiptAt??Date.parse(checkpoint.last_modified))>=v.start)return {status:'no_timely_v4_position'};
  if(!v.study.bestShadow.d&&!v.study.paperProductChoice?.isin)return {status:'no_virtual_position',sha:checkpoint.sha};
  if(now<v.start||now>v.start+45*MIN)return {status:'outside_review_window',sha:checkpoint.sha};
  const bytes=await get(src+'head.json');
  const head=typeof bytes==='string'?JSON.parse(bytes):bytes instanceof Uint8Array?JSON.parse(decode(bytes)):bytes;
  validateHead(head);
  const cut=head.after[0];
  if(cut>now||now-cut>15*MIN)return {status:'delayed_feed',sha:checkpoint.sha};
  const count=Math.max(0,Math.min(30,Math.floor((cut-v.start)/MIN)-1));
  if(!count)return {status:'awaiting_first_bar',sha:checkpoint.sha};
  const w=await readBars(head,v.start),bars=w.window(v.start,count,cut);
  if(!bars)return {status:'missing_original_minute',sha:checkpoint.sha};
  return {...v4Review(v.study,bars),sha:checkpoint.sha,proof:await w.proof(bars),asOf:bars.at(-1).openTime+MIN,archiveLagMs:now-cut};
}
async function v4Preview(internal=false){
  const now=Date.now();
  await capacity();
  const raw=await get(src+'head.json');
  const head=typeof raw==='string'?JSON.parse(raw):raw instanceof Uint8Array?JSON.parse(decode(raw)):raw;
  validateHead(head);
  const cut=head.after[0],end=Math.floor(cut/MIN)*MIN-2*MIN;
  if(cut>now||now-cut>15*MIN)return {status:'delayed_feed'};
  const first=end-60*MIN,w=await readBars(head,first),bars=w.window(first,61,cut);
  if(!bars||!state(bars,60))return {status:'missing_input'};
  const source=await v4ProductRow(now,true),proof=await w.proof(bars),products=v4Products(source,now,bars.at(-1).close,options?.issuer);
  const study=v4Study(bars,products,phase(state(bars,60)),parseInt(proof.slice(0,8),16));
  if(internal)return {study,inputProof:proof,sourceEnd:end};
  return {...safe,status:'read_only_v4_preview',inputProof:proof,sourceEnd:end,paths:study.paths,
    listed:study.products.length,withKo:study.products.filter(p=>p.koConditional!==undefined).length,
    priced:study.products.filter(p=>p.modelEur).length,productStatus:products.status,noTrade:!study.paperProductChoice.isin,
    reference:source.bob?.status??'unavailable',exclusions:study.products.filter(p=>p.reason).map(p=>p.reason),caseNames:study.countercases.map(s=>s.name),waits:V4_WAITS};
}
if(options?.mode==='product_request')return v4Request();
if(options?.mode==='acceptance')return v4Acceptance();
if(options?.mode==='view_v4')return v4LatestView();
if(options?.mode==='launch_v4')return v4Launch();
if(options?.mode==='preview_v4')return v4Preview();
if(options?.mode==='review')return v4LiveReview();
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
    starts.push(Math.max(f.start-(f.paths.some(p=>p.plan&&!p.counted&&p.minutes===30)?31:0)*MIN,slot-363*MIN));
const launch=!same&&!prior?.v4?await v4LaunchReceipt(prev):null;
const past=prior?.v4??launch?.v;
if(past?.prospective&&past.start>=open&&past.start+31*MIN<=cut)starts.push(past.start);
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
const keep=[],byInputAge=prior?.byInputAge??{},study=startDay(prior?.study,day);
for(const f of pending){
  if(!f.late)await settle(f,w,cut);
  for(const [i,p] of f.paths.entries()){
    if(p.counted)continue;
    if(f.late||f.day!==day&&!p.result)p.result={missing:true};
    if(!p.result)continue;
    p.counted=true;
    const c=cohort[i],x=p.result;
    observeAge(byInputAge,f,i,x);
    if(x.missing){c.missing++;if(p.plan)study.missing++;continue}
    if(p.plan){
      const raw=w.window(f.start,p.minutes,cut);
      ensure(raw&&await w.proof(raw)===x.proof,'trial_provenance');
      x.trial=checkPlan(study,f,p,raw,w,cut);
    }
    if(p.weighted)x.weighted={brier:(p.weighted.p-Number(x.y>0))**2,mae:Math.abs(p.weighted.median-x.y)};
    await modelPair(study,f,p,x);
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
const stateNow=predictions?state(bars,60):null;
const regime=predictions?await planPaths(study,predictions.paths,stateNow,day):null;
const book=past?.book??{phases:{},factors:{},missing:0};
const settledBars=past?.prospective&&past.start>=open&&past.start+31*MIN<=cut?w.window(past.start,30,cut):null;
const settlement=v4Learn(book,past,settledBars,!!past&&(launch?.receiptAt??Date.parse(prev.last_modified))<past.start);
if(settlement?.status==='observed_minute_replay'){
  settlement.proof=await w.proof(settledBars);
  const anchor=past.classicReference??await classicAnchor();
  settlement.bobAccount=await classicPeriod(past.start,anchor,settlement.comparison.aurum?.netEur,!past.classicReference);
  const totals=book.classicComparison??={prospectiveWindows:0,paired:0,missing:0,retrospective:0,sumDeltaPer1000Eur:0};
  if(past.classicReference){
    totals.prospectiveWindows++;
    if(Number.isFinite(settlement.bobAccount.aurumMinusBobPer1000Eur)){
      totals.paired++;totals.sumDeltaPer1000Eur=v4round(totals.sumDeltaPer1000Eur+settlement.bobAccount.aurumMinusBobPer1000Eur);
    }else totals.missing++;
  }else if(settlement.bobAccount.status==='verified_flat_to_flat')totals.retrospective++;
}
const context=v4Context(await v4VerifiedFactors(options?.factors),past?.factorLatest,Date.now());
const productSource=predictions?await v4ProductRow(Date.now(),true):null;
const contracts=predictions?v4Products(productSource,Date.now(),bars.at(-1).close,options?.issuer):null;
const v4model=predictions?v4Study(bars,contracts,phase(stateNow),parseInt(input.proof.slice(0,8),16)):null;
const classicReference=v4model&&Date.now()+31*MIN<=close-hour?await classicAnchor():{status:'outside_comparison_window'};
const preflight=(await list())[0];
ensure(prev?.sha===preflight?.sha,'concurrent_change');
const issuedAt=Date.now(),start=(Math.floor(issuedAt/MIN)+1)*MIN;
ensure(issuedAt<slot+hour&&issuedAt-cut<=16*MIN,'missed_window');
const paths=predictions?.paths.filter(p=>start+(p.minutes+1)*MIN<=close-hour-15*MIN);
const forecast=paths?.length?{...predictions,paths,day,start,issuedAt,study:STUDY,regime,
  riskFraction:stateNow.atr/bars[60].close,inputAgeMs:issuedAt-end-MIN,proof:input.proof}:null;
const v4={version:4,classicReference,reference:v4FreezeReference(productSource?.bob,contracts,issuedAt),launchReceipt:launch?.sha??null,start,prospective:!!v4model&&start+31*MIN<=close-hour,
  inputProof:input.proof??null,book,study:v4model,skill:v4model?v4Skill(book,v4model.regime,v4date(start)):null,
  factorLatest:context.latest,features:context.features,contextStatus:context.status,reactions:v4Responses(book),settlement};
const rec={...safe,observerRevision:4,v4,study,recovered,byInputAge,slot,issuedAt,prior:prev?.sha??null,capacity:budget,archive:w.stats,input,forecast,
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
