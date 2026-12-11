import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import archive from './aurum_daily_archive.mjs';

const hour=3600000,day=24*hour,first=Date.parse('2026-12-11T00:00Z');
const bucket='/accounts/local/r2/buckets/bob-private-archive/objects';
const hot='research/aurum-observed-pilot-1/',extra='research/aurum-replay-recovery-1/',cold='research/aurum-daily-v1/';
const hash=b=>createHash('sha256').update(b).digest('hex');
const zip=async text=>new Uint8Array(await new Response(new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer());
async function fixture(fn){
 const real=Date.now,records=new Map(),calls=[],s={now:first+15*hour,failAt:null,removes:0,quota:100,corrupt:false};
 const put=(key,bytes,when)=>records.set(key,{bytes,meta:{key,size:bytes.length,etag:hash(bytes).slice(0,32),
   last_modified:new Date(when).toISOString(),storage_class:'Standard',http_metadata:{contentType:'application/octet-stream'},custom_metadata:{}}});
 let prior=null;
 async function add(t,supp=false){
   const opts={slot:t,model:'aurum-observed-pilot-1',realOrders:false,productionEligible:false,action:'WAIT',
     sample:Array.from({length:240},(_,i)=>hash(String(i)).slice(0,24))};
   const bytes=await zip(JSON.stringify({...opts,prior,issuedAt:t+1000})),sha=hash(bytes);
   const key=hot+(999999999-t/hour)+'-'+sha+'.json.gz';
   put(key,bytes,t+1500);prior=sha;
   if(supp){const b=await zip(JSON.stringify({...opts,kind:'late_replay_1',parent:prior}));
     put(extra+prior+'/'+hash(b)+'.json.gz',b,t+2000)}
   return key;
 }
 const originalKeys=[];for(let i=8;i<13;i++)originalKeys.push(await add(first+i*hour,i===9));
 const initial=new Map(records);
 globalThis.accountId='local';Date.now=()=>s.now;
 globalThis.cloudflare={request:async ({method,path,body,query})=>{
   if(path==='/graphql')return {data:{viewer:{accounts:[{ops:[{sum:{requests:s.quota}}],storage:[{dimensions:{bucketName:'bob-private-archive'},max:{payloadSize:1e6,metadataSize:16}}]}]}}};
   assert.ok(path===bucket||path.startsWith(bucket+'/'));
   const key=path.slice(bucket.length+1);calls.push([method,key||query.prefix]);
   if(path===bucket){
     const all=[...records.values()].map(x=>x.meta).filter(o=>o.key.startsWith(query.prefix)).sort((x,y)=>x.key.localeCompare(y.key));
     return {success:true,result:structuredClone(all.slice(0,query.per_page)),result_info:{is_truncated:all.length>query.per_page}};
   }
   if(method==='PUT'){assert.ok(key.startsWith(cold));assert.ok(!records.has(key));put(key,body,s.now);return {success:true}}
   if(method==='DELETE'){
     assert.ok(key.startsWith(hot)||key.startsWith(extra));if(++s.removes===s.failAt)throw Error('interrupted');
     if(s.retainSupplement&&key.startsWith(extra))return {success:true};
     assert.ok(records.delete(key));return {success:true};
   }
   assert.equal(method,'GET');const b=records.get(key).bytes.slice();if(s.corrupt&&key.startsWith(cold))b[2]^=1;return b;
 }};
 try{await fn({s,records,calls,initial,originalKeys,add,
   next:async(n=3)=>{s.now=first+3*day+15*hour;for(let i=0;i<n;i++)await add(first+3*day+(8+i)*hour)}})}
 finally{Date.now=real;delete globalThis.accountId;delete globalThis.cloudflare}
}
test('open session and three newest checkpoints stay hot, preview is lossless and read-only',()=>fixture(async({next,s,calls,records})=>{
 assert.equal((await archive()).status,'no_eligible_day');
 const p=await archive({mode:'preview'});assert.equal(p.objects,6);assert.ok(p.savingBytes>0);
 assert.ok(calls.every(([m])=>m==='GET'));await next(2);
 assert.equal((await archive()).status,'no_eligible_day');assert.equal(s.removes,0);assert.equal(records.size,8);
}));
test('archive readback, exact original bytes and metadata, repeated run and verify',()=>fixture(async({next,initial,records,s})=>{
 await next();const a=await archive();assert.equal(a.status,'archived');assert.equal(a.removed,6);assert.ok(a.savingBytes>0);
 assert.equal(records.size,4);assert.equal((await archive()).status,'no_eligible_day');
 assert.equal((await archive({mode:'verify',day:a.day})).objects,6);
 for(const [key,r] of initial){
  const result=await archive({mode:'read',day:a.day,key});assert.deepEqual(result.bytes,r.bytes);
  const portable=await archive({mode:'read_payload',day:a.day,key});
  assert.deepEqual(Buffer.from(portable.bytes),gunzipSync(r.bytes));
  assert.equal(hash(portable.bytes),portable.metadata.plainSha);
  assert.equal(result.metadata.last_modified,r.meta.last_modified);assert.equal(result.metadata.etag,r.meta.etag);
 }
 assert.equal(s.removes,6);
}));
test('interrupted cleanup resumes without replacing the archive or removing a newer hour',()=>fixture(async({next,s,initial,records})=>{
 await next();s.failAt=4;await assert.rejects(archive(),/interrupted/);
 const keys=[...records.keys()].filter(k=>k.startsWith(cold));assert.equal(keys.length,1);
 const r=await archive();assert.equal(r.archive,keys[0]);assert.equal(r.status,'archived');assert.equal(r.removed,3);
 for(const key of initial.keys())assert.ok(!records.has(key));
}));
test('unconfirmed supplement removal preserves every primary and retries from the archived copy',()=>fixture(async({next,s,records,originalKeys})=>{
 await next();s.retainSupplement=true;await assert.rejects(archive(),/supplement_cleanup_incomplete/);
 assert.ok(originalKeys.every(k=>records.has(k)));s.retainSupplement=false;assert.equal((await archive()).status,'archived');
}));
test('damaged readback, changed metadata, ambiguous packages and quota stop before cleanup',()=>fixture(async({next,s,records,originalKeys})=>{
 await next();s.quota=699999;await assert.rejects(archive(),/quota/);s.quota=1;
 s.corrupt=true;await assert.rejects(archive(),/archive_digest/);s.corrupt=false;
 const m=records.get(originalKeys[0]).meta,old=m.last_modified;m.last_modified=new Date(first+20*hour).toISOString();
 await assert.rejects(archive(),/inventory_changed/);m.last_modified=old;
 const [key,e]=[...records].find(([k])=>k.startsWith(cold));const alt=key.replace(/.{10}\.jsonl/, '1234567890.jsonl');
 records.set(alt,{...e,meta:{...e.meta,key:alt}});
 await assert.rejects(archive(),/ambiguous_archive/);assert.equal(s.removes,0);
}));
