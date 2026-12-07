/* AURUM external-only reader of the shared #2580/#2581 gzip JSONL history.
 * Never downloads, copies, uploads, or stores the original rows. */
import {open} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {createGunzip} from 'node:zlib';
import {Readable} from 'node:stream';
import {MIN,VERSION,sessionRecords,validateSession} from './aurum_shadow.mjs';
import {evaluateStream} from './aurum_stream.mjs';

const MAX_ROWS=3_000_000, MAX_LINE=8192, MAX_COMPRESSED=512*1024*1024;
const WINDOW=363; // identical 60-bar warmup + 302 future bars in sessionRecords
const shaFormat=/^[0-9a-f]{64}$/;
function externalOnly(){
  if(['RENDER','RENDER_SERVICE_ID','RENDER_EXTERNAL_URL'].some(k=>Object.hasOwn(process.env,k)))
    throw Error('external executor required');
}
async function* fileChunks(handle){
  const stat=await handle.stat();
  if(!stat.isFile()||stat.size<=0||stat.size>MAX_COMPRESSED)throw Error('compressed input budget');
  let position=0;
  for(;;){
    const buffer=Buffer.allocUnsafe(65536);
    const {bytesRead}=await handle.read(buffer,0,buffer.length,position);
    if(!bytesRead)break;
    position+=bytesRead;
    if(position>MAX_COMPRESSED)throw Error('compressed input budget');
    yield buffer.subarray(0,bytesRead);
  }
}
async function digest(handle){
  const h=createHash('sha256');
  for await(const chunk of fileChunks(handle))h.update(chunk);
  return h.digest('hex');
}
async function* jsonLines(handle){
  const input=Readable.from(fileChunks(handle));
  const gzip=createGunzip();
  input.on('error',e=>gzip.destroy(e));
  input.pipe(gzip);
  let pending=Buffer.alloc(0);
  try{
    for await(const chunk of gzip){
      let from=0;
      for(;;){
        const i=chunk.indexOf(10,from);
        if(i<0)break;
        const part=chunk.subarray(from,i);
        if(pending.length+part.length>MAX_LINE)throw Error('oversized JSONL row');
        const line=pending.length?Buffer.concat([pending,part]):part;
        if(!line.length)throw Error('empty JSONL row');
        yield JSON.parse(line.toString('utf8'));
        pending=Buffer.alloc(0);from=i+1;
      }
      const tail=chunk.subarray(from);
      if(pending.length+tail.length>MAX_LINE)throw Error('oversized JSONL row');
      if(tail.length)pending=pending.length?Buffer.concat([pending,tail]):Buffer.from(tail);
    }
    if(pending.length)yield JSON.parse(pending.toString('utf8'));
  }finally{
    input.destroy();gzip.destroy();
  }
}
function checkManifest(m){
  if(!m||m.status!=='matches_supplied_calendar'||!shaFormat.test(m.candleSha256||'')||
     !shaFormat.test(m.calendarSha256||'')||typeof m.source!=='string'||!m.source||
     !Number.isSafeInteger(m.start)||!Number.isSafeInteger(m.endExclusive)||
     m.start<0||m.start>=m.endExclusive||m.start%MIN||m.endExclusive%MIN||
     !Number.isSafeInteger(m.bars)||m.bars<1||m.bars>MAX_ROWS)throw Error('invalid shared audit evidence');
  if(m.synthetic===true){
    if(m.source!=='SYNTHETIC_TEST')throw Error('synthetic source mismatch');
  }else if(m.source==='SYNTHETIC_TEST'||m.rightsVerified!==true||
           m.independentCalendarVerified!==true||m.availabilityVerified!==true){
    // #2581 normalization/audit alone deliberately does not establish these.
    throw Error('independent rights/calendar/availability acceptance absent');
  }
}
function validRow(b,t,source){
  if(!b||b.instrument!=='XAU/USD'||b.source!==source||b.openTime!==t||
     b.isOpen!==false||b.estimated===true||b.providerIsOpen===true||
     !Number.isSafeInteger(b.availableAt)||b.availableAt<t+MIN||b.availableAt>t+2*MIN||
     ![b.open,b.high,b.low,b.close].every(v=>typeof v==='number'&&Number.isFinite(v)&&v>0)||
     b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close))throw Error('invalid closed original or availability evidence');
}
async function* historyRecords({candles,calendar,manifest,cutoff,costBps,includeWindow=false}){
  externalOnly();checkManifest(manifest);
  if(typeof includeWindow!=='boolean'||!Number.isSafeInteger(cutoff)||cutoff%MIN||!Number.isFinite(costBps)||costBps<0||costBps>100)
    throw Error('invalid decision cutoff/cost');
  let a,b;
  try{
    a=await open(candles,'r');b=await open(calendar,'r');
    if(await digest(a)!==manifest.candleSha256||await digest(b)!==manifest.calendarSha256)
      throw Error('input digest mismatch');
    const expected=jsonLines(b)[Symbol.asyncIterator]();
    let last=-1,count=0,buffer=[];
    try{
      for await(const row of jsonLines(a)){
        const next=await expected.next(),t=row?.openTime;
        if(next.done||!Number.isSafeInteger(t)||t!==next.value||t<=last||
           t<manifest.start||t>=manifest.endExclusive||t%MIN||++count>MAX_ROWS)
          throw Error('calendar mismatch or row budget');
        validRow(row,t,manifest.source);
        if(last!==-1&&t!==last+MIN)buffer=[]; // natural gap, never train across it
        last=t;
        if(row.availableAt>=cutoff)continue;  // no future outcomes
        buffer.push(row);
        if(buffer.length>WINDOW)buffer.shift();
        if(buffer.length===WINDOW&&buffer[60].openTime%(60*MIN)===0){
          // This centered window yields the same single hourly record as
          // sessionRecords over a whole contiguous run, with bounded RAM.
          for(const record of sessionRecords(buffer,{source:manifest.source,asOf:cutoff,costBps})){
            if(record.matureAt<cutoff)yield includeWindow?{record,raw:buffer.slice(0,61)}:record;
          }
        }
      }
      if(!(await expected.next()).done||count!==manifest.bars)
        throw Error('calendar count mismatch');
      if(await digest(a)!==manifest.candleSha256||await digest(b)!==manifest.calendarSha256)
        throw Error('input changed during validation');
    }finally{await expected.return?.();}
  }finally{if(a)await a.close();if(b)await b.close();}
}
async function evaluateVerifiedHistory(raw,{candles,calendar,manifest,asOf,costBps}){
  try{
    externalOnly();checkManifest(manifest);validateSession(raw,manifest.source);
    const cutoff=raw.at(-1).openTime+2*MIN;
    return await evaluateStream(raw,historyRecords({candles,calendar,manifest,cutoff,costBps}),
      {source:manifest.source,asOf,costBps});
  }catch(e){return {version:VERSION,action:'WAIT',shadowAction:'WAIT',productionEligible:false,reason:'shared_history_not_accepted'};}
}
export {externalOnly,historyRecords,evaluateVerifiedHistory};
