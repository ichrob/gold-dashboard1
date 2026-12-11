import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import {inspectObservedWindow} from './aurum_r2_observed_window.mjs';

const min=60000,start=Date.parse('2026-12-09T08:00:00Z');
const hash=b=>createHash('sha256').update(b).digest('hex');
const source='biquote · XAU/USD Broker/MT5';
const cursor=r=>[r.d1_first_seen_ms,r.source_key,r.open_time,r.digest];
const compare=(a,b)=>a.d1_first_seen_ms-b.d1_first_seen_ms || a.source_key.localeCompare(b.source_key) ||
  a.open_time-b.open_time || a.digest.localeCompare(b.digest);
function bar(i,{lag=65000,...changes}={}){
  const openTime=start+i*min;
  const payload=JSON.stringify({instrument:'XAU/USD',source,openTime,open:4000+i/10,
    high:4001+i/10,low:3999+i/10,close:4000.2+i/10,isOpen:false,providerIsOpen:false,...changes});
  return {source_key:'biquote/1m',open_time:openTime,digest:hash(payload),payload,d1_first_seen_ms:openTime+lag};
}
function chain(rows){
  const origin=start-min,objects=new Map();
  let after=[origin,'',0,''],previous=null;
  const sorted=[...rows].sort(compare);
  for(let i=0;i<sorted.length;i+=12){
    const chunk=sorted.slice(i,i+12);
    const raw=JSON.stringify({version:1,provenance:'d1-first-seen',start:origin,previous,after,rows:chunk});
    const id=hash(raw);objects.set(id,gzipSync(raw));
    previous=id;after=cursor(chunk.at(-1));
  }
  return {head:{version:1,start:origin,tip:previous,after},objects,
    loadPage:id=>objects.get(id)};
}
const bars=()=>Array.from({length:70},(_,i)=>bar(i));
const asOf=start+71*min;
const run=(rows,extra={})=>inspectObservedWindow({...chain(rows),asOf,maxPages:8,...extra});

test('original stored observation clock, 61 contiguous bars, no live or Spot-source approval',async()=>{
  const result=await run(bars());
  assert.equal(result.status,'observed_window_candidate');
  assert.equal(result.minutes,61);
  assert.equal(result.firstOpen,start+9*min);
  assert.equal(result.lastOpen,start+69*min);
  assert.equal(result.bars[0].availableAt,result.firstOpen+65000);
  assert.equal(result.originalProofs[0].originalSha,bar(9).digest);
  assert.equal(result.action,'WAIT');
  assert.equal(result.productionEligible,false);
  assert.equal(result.sourceRightsVerified,false);
  assert.equal(result.spotSourceVerified,false);
  assert.equal(result.liveForecastVerified,false);
});
test('a late, mismatched, open, missing or estimated minute is not forward filled',async()=>{
  for(const mutation of [{lag:120001},{instrument:'XAG/USD'},{source:'another'},{isOpen:true},
    {providerIsOpen:true},{estimated:true}]){
    const rows=bars();rows[30]=bar(30,mutation);
    const r=await run(rows);
    assert.equal(r.status,'blocked');
    assert.equal(r.reason,'missing_or_late_original_minute');
    assert.equal(r.bars,null);
  }
  assert.equal((await run(bars().filter((_,i)=>i!==30))).reason,'missing_or_late_original_minute');
});
test('first revision only; later correction cannot replace the decision input',async()=>{
  const rows=bars();rows.push(bar(30,{lag:90000,close:4003.3}));
  const r=await run(rows);
  assert.equal(r.status,'observed_window_candidate');
  assert.equal(r.originalProofs[21].originalSha,bar(30).digest);
  const conflict=await run([...bars(),bar(30,{close:4003.3})]);
  assert.equal(conflict.reason,'ambiguous_first_observation');
});
test('no incomplete provenance, replay, corrupted gzip or unbounded page scan',async()=>{
  const c=chain(bars());
  assert.equal((await inspectObservedWindow({...c,asOf,maxPages:1})).reason,'archive_window_budget_exhausted');
  assert.equal((await inspectObservedWindow({...c,asOf,maxPages:13})).reason,'invalid_window_budget');
  assert.equal((await inspectObservedWindow({...c,asOf,head:{...c.head,after:[...c.head.after.slice(0,3),'0'.repeat(64)]}})).reason,'archive_chain_cursor_mismatch');
  assert.equal((await inspectObservedWindow({...c,asOf,loadPage:()=>gzipSync('{}')})).reason,'archive_page_digest_mismatch');
  assert.equal((await inspectObservedWindow({...c,asOf,loadPage:()=>Buffer.from('not gzip')})).status,'blocked');
  assert.equal((await inspectObservedWindow({...c,asOf,head:{...c.head,version:2}})).reason,'invalid_archive_head');
});
test('no later-observed revision can satisfy a missing as-of bar',async()=>{
  const rows=bars();rows[69]=bar(69,{lag:180000});
  const r=await run(rows);
  assert.equal(r.status,'blocked');
  assert.equal(r.bars,null);
});

test('tied later revisions on a newer page cannot hide an earlier unambiguous original',async()=>{
  const rows=bars();rows.push(bar(35,{lag:119999,close:4003.6}),bar(35,{lag:119999,close:4003.7}));
  const r=await run(rows);
  assert.equal(r.status,'observed_window_candidate');
  assert.equal(r.originalProofs[26].originalSha,bar(35).digest);
});

test('an actual earliest-clock tie still blocks even if later revisions are unambiguous',async()=>{
  const rows=bars();rows.push(bar(35,{close:4003.6}),bar(35,{lag:119999,close:4003.7}));
  const r=await run(rows);
  assert.equal(r.status,'blocked');
  assert.equal(r.reason,'ambiguous_first_observation');
  assert.equal(r.bars,null);
});
