import test from 'node:test';
import hourly from './aurum_hourly.mjs';

test('delayed closure, append-only repair, single scoring and latency',async()=>{
const invoke=async(api,id,clock)=>{
  const saved=globalThis.Date;
  globalThis.cloudflare=api;globalThis.accountId=id;globalThis.Date=clock;
  try{return await hourly()}finally{
    globalThis.Date=saved;delete globalThis.cloudflare;delete globalThis.accountId;
  }
};
const M=60000,H=60*M,T=Date.parse('2026-12-11T13:08:05Z'),out='research/aurum-observed-pilot-1/',extra='research/aurum-replay-recovery-1/';
const base='/accounts/mock/r2/buckets/bob-private-archive/objects',src='gold-candle-history/v1/d1-observations/';
const digest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),n=>n.toString(16).padStart(2,'0')).join('');
const pack=async s=>new Uint8Array(await new Response(new Blob([s]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer());
const assert=(v,reason)=>{if(!v)throw Error(reason)};
const checked=[];
const check=(ok,name)=>{assert(ok,name);checked.push(name)};
const rejects=async(p,s)=>{try{await p}catch(e){check(e.message===s,s+' vs '+e.message);return}throw Error('accepted '+s)};
const te=new TextEncoder(),origin=Date.parse('2026-12-11T05:06:00Z'),store=new Map(),meta=[],heads=[];
let previous=null,after=[origin,'',0,''],now=T,quota=8000,head;
for(let i=0;i<590;i+=10){
  const rows=[];
  for(let j=i;j<i+10;j++){
    const openTime=origin+(j+1)*M,x=2500+Math.sin(j/7);
    const payload=JSON.stringify({source:'biquote · XAU/USD Broker/MT5',instrument:'XAU/USD',
      openTime,open:x,close:x+.1,high:x+2,low:x-2,isOpen:false,providerIsOpen:false});
    rows.push({source_key:'biquote/1m',open_time:openTime,digest:await digest(te.encode(payload)),payload,d1_first_seen_ms:openTime+M+1});
  }
  const p=JSON.stringify({version:1,start:origin,provenance:'d1-first-seen',previous,after,rows});
  const r=rows.at(-1);previous=await digest(te.encode(p));after=[r.d1_first_seen_ms,r.source_key,r.open_time,r.digest];
  store.set(src+previous+'.json.gz',await pack(p));heads.push({version:1,start:origin,tip:previous,after});
}
const choose=t=>heads.filter(h=>h.after[0]<=t).at(-1);
head=choose(T-10*M);
const mock={request:async({path,method,query,body})=>{
 if(path==='/graphql')return {data:{viewer:{accounts:[{ops:[{sum:{requests:quota}}],storage:[{dimensions:{bucketName:'bob-private-archive'},max:{payloadSize:9000,metadataSize:200}}]}]}}};
 if(path===base)return {success:true,result:meta.filter(o=>o.key.startsWith(query.prefix)).slice(0,query.per_page).map(o=>({...o}))};
 assert(path.startsWith(base+'/'),'invalid_path');
 const key=path.slice(base.length+1);
 if(method==='GET')return key===src+'head.json'?head:store.get(key);
 assert(method==='PUT'&&(key.startsWith(out)||key.startsWith(extra))&&!store.has(key),'write_scope');
 store.set(key,body);meta.unshift({key,size:body.length,last_modified:new Date(now).toISOString(),storage_class:'Standard'});
 return {success:true};
}};
const run=()=>invoke(mock,'mock',class extends Date {static now(){return now}});
const r=await run();
check(r.quality.openHolds.length===4&&r.forecast===7&&meta.length===1,'four deferred, seven forecast');
check(r.archive.pages<=7,'early minimal archive read');
check((await run()).sha===r.sha&&meta.length===1,'immature repeat no write');
const parent=meta[0];
now=T+30*M;head=choose(now);
const repaired=await run();
check(repaired.supplement?.replay.reduce((s,x)=>s+x[2],0)===52,'52 late alternatives');
check(meta.length===2&&repaired.sha===r.sha&&repaired.supplement.parent===r.sha,'immutable parent');
check(repaired.quality.openHolds.length===0,'no phantom backlog');
check((await run()).supplement.sha===repaired.supplement.sha&&meta.length===2,'no duplicate');
const late=meta[0],saved=store.get(late.key);saved[1]^=1;
await rejects(run(),'supplement_digest');saved[1]^=1;
meta.push(late);await rejects(run(),'ambiguous_supplement');meta.pop();
now=T+H;head=choose(now);
const next=await run();
check(next.recovered.sha===repaired.supplement.sha&&next.prior===r.sha&&meta.length===3,'reference once next hour');
check(next.cohort[0].n===1&&next.cohort[0].missing===0&&next.quality.horizons[0].brierVsHalf!==null,'settlement once');
check(next.quality.byInputAge.over10m[0].n===1,'age band assigned once');
check((await run()).sha===next.sha&&meta.length===3,'ordinary repeat immutable');
meta.splice(0,meta.length,parent);store.delete(late.key);for(const k of store.keys())if(k.startsWith(out)&&k!==parent.key)store.delete(k);
const natural=await run();
check(natural.recovered.replay.length===4&&natural.recovered.replay.every(x=>x[1]==='proxy')&&meta.length===3,'natural next-hour recovery');
check(natural.replay.length===4&&natural.forecast===7&&natural.action==='WAIT'&&!natural.productionEligible,'fresh work preserved');
quota=699999;await rejects(run(),'quota');quota=1;
now+=24*H;check((await run()).status==='closed','weekend');
return {checked};
});
