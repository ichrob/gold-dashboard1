import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {gzipSync} from 'node:zlib';
import {createHash} from 'node:crypto';
import {MIN,DAY,sessionRecords,evaluate} from './aurum_shadow.mjs';
import {historyRecords,evaluateVerifiedHistory} from './aurum_history.mjs';

const source='SYNTHETIC_TEST',costBps=.1;
const make=(day,n=780)=>Array.from({length:n},(_,i)=>{
 const openTime=day*DAY+i*MIN,open=2000+i*.2;
 return {instrument:'XAU/USD',source,openTime,availableAt:openTime+MIN+1000,
   isOpen:false,estimated:false,open,high:open+.23,low:open-.03,close:open+.2};
});
const digest=b=>createHash('sha256').update(b).digest('hex');
const gzip=rows=>gzipSync(rows.map(r=>JSON.stringify(r)).join('\n')+'\n');
const temp=await mkdtemp(join(tmpdir(),'aurum-history-test-'));
let count=0;
function check(ok,msg){if(!ok)throw Error(msg);count++;}
async function reject(fn,msg){let bad=false;try{await fn();}catch(e){bad=true;}check(bad,msg);}
try{
 const candles=join(temp,'shared-candles.gz'),calendar=join(temp,'shared-calendar.gz');
 const cutoff=100*DAY+122*MIN;
 const sessions=Array.from({length:25},(_,i)=>make(i+1));
 const rows=sessions.flat();
 async function store(rows,minutes=rows.map(r=>r.openTime)){
   const a=gzip(rows),b=gzip(minutes);
   await writeFile(candles,a);await writeFile(calendar,b);
   return {status:'matches_supplied_calendar',synthetic:true,source,start:rows[0].openTime,
     endExclusive:rows.at(-1).openTime+MIN,bars:rows.length,candleSha256:digest(a),calendarSha256:digest(b)};
 }
 const manifest=await store(rows);
 const args={candles,calendar,manifest,cutoff,costBps};
 async function collect(a){const result=[];for await(const r of historyRecords(a))result.push(r);return result;}
 const actual=await collect(args);
 const original=sessions.flatMap(raw=>sessionRecords(raw,{source,asOf:cutoff,costBps}));
 check(JSON.stringify(actual)===JSON.stringify(original),'rolling windows exactly match original full runs');
 const events=await collect({...args,includeWindow:true});
 check(JSON.stringify(events.map(e=>e.record))===JSON.stringify(actual)&&events.every(e=>e.raw.length===61&&e.raw.at(-1).openTime+2*MIN===e.record.decisionAt&&e.raw.every(b=>b.availableAt<=e.record.decisionAt)), 'shared stream event contains only causal prefix and identical original record');
 await reject(()=>collect({...args,includeWindow:'true'}),'window flag must be explicit boolean');
 const partialCutoff=2*DAY+400*MIN;
 const partial=await collect({...args,cutoff:partialCutoff});
 const prefix=sessions[1].filter(r=>r.availableAt<partialCutoff);
 const expectedPartial=[sessions[0],prefix].flatMap(raw=>sessionRecords(raw,{source,asOf:partialCutoff,costBps}));
 check(JSON.stringify(partial)===JSON.stringify(expectedPartial)&&partial.every(r=>r.matureAt<partialCutoff),'future outcomes never enter training');
 const raw=make(100,121),asOf=raw.at(-1).openTime+2*MIN;
 check(JSON.stringify(await evaluateVerifiedHistory(raw,{...args,asOf}))===JSON.stringify(evaluate(raw,original,{source,asOf,costBps})),
   'verified gzip streaming prediction equals original in-memory prediction');
 await reject(()=>collect({...args,manifest:{...manifest,candleSha256:'0'.repeat(64)}}),'wrong SHA rejected');
 await reject(()=>collect({...args,manifest:{...manifest,synthetic:false,source:'histdata-ascii-m1-xauusd-bid'}}),'rights/availability acceptance required');
 const missing=rows.map((r,i)=>i===10?{...r,availableAt:undefined}:r);
 const missingManifest=await store(missing);
 await reject(()=>collect({...args,manifest:missingManifest}),'missing original availability rejected');
 const wrong=await store(rows,rows.map((r,i)=>i===15?r.openTime+MIN:r.openTime));
 await reject(()=>collect({...args,manifest:wrong}),'calendar mismatch rejected');
 const gapRows=rows.filter((r,i)=>i!==400);
 const gap=await store(gapRows);
 const expectedGap=[sessions[0].slice(0,400),sessions[0].slice(401),...sessions.slice(1)]
   .flatMap(raw=>sessionRecords(raw,{source,asOf:cutoff,costBps}));
 check(JSON.stringify(await collect({...args,manifest:gap}))===JSON.stringify(expectedGap),'natural calendar gap cannot cross training window');
 const long=make(1,3500),longManifest=await store(long);
 const longRecords=await collect({...args,manifest:longManifest});
 const centers=long.filter((r,i)=>i>=60&&i+302<long.length&&r.openTime%(60*MIN)===0);
 check(longRecords.length===centers.length&&longRecords.every((r,i)=>r.decisionAt===centers[i].openTime+2*MIN),'long contiguous run not silently split or truncated');
 const before=Object.hasOwn(process.env,'RENDER'),old=process.env.RENDER;
 process.env.RENDER='true';
 try{await reject(()=>collect({...args,manifest:gap}),'Render environment rejected');}
 finally{if(before)process.env.RENDER=old;else delete process.env.RENDER;}
 check((await evaluateVerifiedHistory(raw,{...args,manifest:missingManifest,asOf})).action==='WAIT','failed archive remains WAIT');
 console.log('AURUM shared history assertions passed: '+count);
}finally{await rm(temp,{recursive:true,force:true});}
