import assert from 'node:assert/strict';
import test from 'node:test';
import {biquoteHourTarget, biquoteTarget, dueFrames} from './worker.mjs';
const hour=3600000, start=Date.UTC(2026,10,20), now=start+8*hour;
const bar=(index,close=2001)=>({openTime:new Date(start+index*hour).toISOString(),
  open:2000,high:2002,low:1999,close,isOpen:false});
const packet=bars=>({symbol:'XAUUSD',interval:'1h',bars});
test('external H1 keeps original rows, corrections, gaps and open status',()=>{
  const initial=biquoteHourTarget([],packet([0,1,2,3].map(i=>bar(i))),now);
  const rows=initial.rows.map(s=>s.replace('"open":2000,','"open":2000.0,'));
  const fresh=packet([bar(1),bar(3,2002),bar(4),{...bar(5),isOpen:true},bar(8)]);
  const next=biquoteHourTarget(rows,fresh,now);
  assert.deepEqual(next.changed,[start+2*hour,start+3*hour,start+4*hour]);
  assert.equal(next.rows[0],rows[0]);
  assert.equal(next.rows[1],rows[1]);
  assert.deepEqual(next.rows.map(s=>JSON.parse(s).openTime),[0,1,3,4].map(i=>start+i*hour));
});
test('bad provenance, duplicate clock, regression, oversized delta fail before writes',()=>{
  const rows=biquoteHourTarget([],packet([bar(2)]),now).rows;
  for(const p of [packet([bar(1)]),packet([bar(2),bar(2)]),packet([{...bar(2),openTime:'2026-11-20T02:00:00'}]),
    packet([{...bar(2),high:-1}]),{...packet([bar(2)]),symbol:'EURUSD'}]){
    assert.throws(()=>biquoteHourTarget(rows,p,now));
  }
  assert.throws(()=>biquoteHourTarget([],packet(Array.from({length:65},(_,i)=>bar(i))),start+70*hour));
});

import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import worker from './worker.mjs';
function candleTestDatabase(t) {
  const db=new DatabaseSync(':memory:');
  t.after(()=>db.close());
  db.exec(readFileSync(new URL('./candle-window-memo.sql',import.meta.url),'utf8'));
  const schema=readFileSync(new URL('../../cloudflare_candle_delta.py',import.meta.url),'utf8').split('SCHEMA = (')[1].split('\n)')[0];
  for(const [,sql] of schema.matchAll(/"""([\s\S]*?)"""/g)) db.exec(sql);
  const session={prepare:sql=>({all:()=>({results:db.prepare(sql).all()}),bind:(...args)=>({all:()=>({results:db.prepare(sql).all(...args)}),first:()=>db.prepare(sql).get(...args),run:()=>db.prepare(sql).run(...args)})}),
    batch:statements=>{db.exec('BEGIN');try{const result=statements.map(s=>s.all());db.exec('COMMIT');return result;}catch(e){db.exec('ROLLBACK');throw e;}}};
  return {db,session};
}
test('scheduled acquisition reads only BiQuote and verifies the changed D1 rows',async(t)=>{
  const {db,session}=candleTestDatabase(t);
  const env={DB:{withSession:()=>session},WRITE_TOKEN:'test',CANDLE_CHECKPOINT_WRITES:'1',CANDLE_EXTERNAL_H1:'1'};
  const base=biquoteHourTarget([],packet([bar(0)]),now).rows;
  const body=JSON.stringify({previous:[],rows:base,revision:0});
  assert.equal((await worker.fetch(new Request('https://example.invalid/v1/candles/biquote/1h',{method:'PUT',
    body,headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}}),env,{})).status,200);
  t.mock.method(Date,'now',()=>now);
  const urls=[];
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    assert.equal(options.redirect,'manual');
    urls.push(url);
    return Response.json(url.endsWith('/api/XAUUSD')?{symbol:'XAUUSD',marketState:'open',stale:false,lastQuoteAt:new Date(now).toISOString()}:packet([bar(0),bar(1)]));
  });
  const pending=[];
  await worker.scheduled({cron:'33 * * * 1-5',scheduledTime:now},env,{waitUntil:p=>pending.push(p)});
  await Promise.all(pending);
  assert.deepEqual(urls,['https://biquote.io/api/XAUUSD','https://biquote.io/api/XAUUSD/ohlc?interval=1h&limit=1000']);
  assert.deepEqual({...db.prepare('SELECT revision,row_count FROM bob_candle_d1_head_v1').get()},{revision:2,row_count:2});
  const multi={...env,CANDLE_EXTERNAL_FRAMES:'1'};
  const frame='1m', minute=60000;
  const first={...bar(0),openTime:new Date(now-2*minute).toISOString()};
  const second={...bar(1),openTime:new Date(now-minute).toISOString()};
  const firstRows=biquoteTarget([],{...packet([first]),interval:frame},now,frame).rows;
  const seed=JSON.stringify({previous:[],rows:firstRows,revision:0});
  await worker.fetch(new Request('https://example.invalid/v1/candles/biquote/1m',{method:'PUT',body:seed,
    headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(seed))}}),multi,{});
  globalThis.fetch=async url=>Response.json(url.endsWith('/api/XAUUSD')?
    {symbol:'XAUUSD',marketState:'open',stale:false,lastQuoteAt:new Date(now).toISOString()}:
    {...packet([first,second]),interval:frame});
  for(const [tf,minutes] of Object.entries({'5m':5,'15m':15,'30m':30,'4h':240})) {
    const clock=Math.floor(now/(minutes*60000))*minutes*60000-minutes*60000;
    const source={...bar(0),openTime:new Date(clock).toISOString()};
    const rows=biquoteTarget([],{...packet([source]),interval:tf},now,tf).rows;
    const seed=JSON.stringify({previous:[],rows,revision:0});
    await worker.fetch(new Request('https://example.invalid/v1/candles/biquote/'+tf,{method:'PUT',body:seed,
      headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(seed))}}),multi,{});
  }
  // The H1 fixture is deliberately behind; use its real provider interval.
  const minuteFetch=globalThis.fetch;
  globalThis.fetch=async url=>url.includes('interval=1h')?Response.json(packet([bar(0),bar(1),bar(7)])):minuteFetch(url);
  for(let i=0;i<2;i++) {
    const jobs=[];
    await worker.scheduled({cron:'* * * * 1-5',scheduledTime:now},multi,{waitUntil:p=>jobs.push(p)});
    await Promise.all(jobs);
  }
  assert.equal(db.prepare("SELECT revision FROM bob_candle_window_memo_v1 WHERE source_key='biquote/1m'").get().revision,2);

});

test('all six intervals are scheduled and only complete candles pass',()=>{
  const intervals={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  for (const [frame,minutes] of Object.entries(intervals)) {
    const current=Object.entries(intervals).map(([f,m])=>({source_key:'biquote/'+f,
      latest:Math.floor(start/(m*60000))*m*60000-m*60000}));
    assert.deepEqual(dueFrames(start,current),[]);
    current.find(r=>r.source_key==='biquote/'+frame).latest-=minutes*60000;
    assert.deepEqual(dueFrames(start,current),[frame]);
    const step=minutes*60000;
    const make=i=>({...bar(0),openTime:new Date(start+i*step).toISOString()});
    const result=biquoteTarget([],{...packet([make(0),make(1)]),interval:frame},start+step,frame);
    assert.deepEqual(result.changed,[start]);
  }
});

test('shared XAUS observation returns only after the same provider correction was stored',async t=>{
  const {db,session}=candleTestDatabase(t);
  const env={DB:{withSession:()=>session},XAUS_OBSERVATION_TOKEN:'capture',CANDLE_CHECKPOINT_WRITES:'1'};
  const request=(frame,range='1mo',token='capture')=>new Request(
    'https://test.invalid/v1/xaus-observation/'+frame+'?range='+range,{headers:{Authorization:'Bearer '+token}});
  let close=3, calls=0;
  t.mock.method(Date,'now',()=>now);
  t.mock.method(globalThis,'fetch',async url=>{
    const q=new URL(url).searchParams;
    assert.equal(q.get('range'),'5d');
    calls++;
    return Response.json({symbol:'xau',currency:'USD',interval:q.get('interval'),label:'Gold (XAU/USD)',
      points:[{t:start/1000,o:2,h:5,l:1,c:close}]});
  });
  assert.equal((await worker.fetch(request('5m','5d','wrong'),env)).status,403);
  assert.equal((await worker.fetch(request('5m','1y'),env)).status,400);
  for(const frame of ['5m','15m','30m']){
    for(close of [3,4]){
      const response=await worker.fetch(request(frame,'5d'),env);
      assert.equal(response.status,200);
      const data=await response.json();
      assert.equal(data.observed,now);
      assert.equal(data.packet.points[0].c,close);
      assert.equal(data.receipt.sourceKey,'xaus/'+frame);
      const saved=db.prepare('select payload from bob_candle_d1_revision_v1 where source_key=? and open_time=?').all('xaus/'+frame,start);
      assert.ok(saved.some(row=>JSON.parse(row.payload).close===close));
    }
  }
  close=5;
  assert.equal((await worker.fetch(request('5m','5d'),{...env,CANDLE_CHECKPOINT_WRITES:'0'})).status,503);
  assert.equal(calls,7);
});

test('shared external intake commits every source timeframe before handing it to the consumer',async t=>{
  const {db,session}=candleTestDatabase(t);
  const env={DB:{withSession:()=>session},CANDLE_OBSERVATION_TOKEN:'capture',WRITE_TOKEN:'test',CANDLE_CHECKPOINT_WRITES:'1'};
  t.mock.method(Date,'now',()=>now);
  let close=3;
  t.mock.method(globalThis,'fetch',async url=>{
    const u=new URL(url),interval=u.searchParams.get('interval');
    if(u.hostname==='biquote.io')return Response.json({symbol:'XAUUSD',interval,bars:[{openTime:new Date(start).toISOString(),open:2,high:5,low:1,close,isOpen:false}]});
    assert.equal(u.hostname,'xaus.com');
    return Response.json({symbol:'xau',currency:'USD',interval,label:'Gold (XAU/USD)',
      points:Array.from({length:interval==='1h'?4:1},(_,i)=>({t:(start+i*hour)/1000,o:2,h:5,l:1,c:close}))});
  });
  for(const source of ['biquote','xaus'])for(const [frame,range] of Object.entries({'1m':'5d','5m':'5d','15m':'1mo','30m':'1mo','1h':'3mo','4h':'3mo'})){
    const key=source+'/'+frame;
    if(source==='biquote'){
      const rows=biquoteTarget([],{symbol:'XAUUSD',interval:frame,bars:[{openTime:new Date(start).toISOString(),open:2,high:5,low:1,close:2,isOpen:false}]},now,frame).rows;
      const body=JSON.stringify({previous:[],rows,revision:0});
      assert.equal((await worker.fetch(new Request('https://test.invalid/v1/candles/'+key,{method:'PUT',body,headers:{Authorization:'Bearer test','Content-Length':String(body.length)}}),env)).status,200);
    }
    for(close of [3,4]){
      const req=new Request('https://test.invalid/v1/provider-observation/'+key+(source==='xaus'?'?range='+range:''),{headers:{Authorization:'Bearer capture'}});
      const result=await worker.fetch(req,env);
      assert.equal(result.status,200,key);
      const data=await result.json();
      assert.equal(data.receipt.sourceKey,key);
      const rows=db.prepare('select payload from bob_candle_d1_revision_v1 where source_key=? and open_time=?').all(key,start);
      assert.ok(rows.some(r=>JSON.parse(r.payload).close===close),key);
    }
    const url='https://test.invalid/v1/candles/'+key;
    const headers={Authorization:'Bearer capture'};
    const restored=await worker.fetch(new Request(url,{headers}),env);
    assert.equal(restored.status,200,key);
    const checkpoint=await restored.json();
    assert.ok(checkpoint.rows.some(raw=>JSON.parse(raw).close===4),key);
    const selected=checkpoint.rows.map(raw=>JSON.parse(raw)).filter(row=>row.openTime===start);
    assert.equal(selected.length,1);
    async function prove(rows) {
      const body=JSON.stringify(rows);
      return worker.fetch(new Request('https://test.invalid/v1/candle-proof/'+key,{
        method:'POST',headers:{...headers,'Content-Length':String(new TextEncoder().encode(body).length)},body}),env);
    }
    assert.equal((await prove(selected)).status,200);
    assert.equal((await prove([{...selected[0],close:3}])).status,200);
    assert.equal((await prove([{...selected[0],close:3.25}])).status,409);
    const denied=await worker.fetch(new Request(url,{method:'PUT',headers,body:'{}'}),env);
    assert.ok([401,403].includes(denied.status),key);
  }
});

test('scanner statistics credential can read source health only',async()=>{
  const env={SCANNER_STATISTICS_TOKEN:'health',DB:{withSession:()=>({
    prepare:()=>({first:async()=>({revision:2,owner:1,payload:'{}'})})})}};
  const get=path=>worker.fetch(new Request('https://test.invalid'+path,{
    headers:{Authorization:'Bearer health'}}),env);
  assert.deepEqual(await (await get('/v1/statistics')).json(),{revision:2,owner:1,payload:{}});
  for(const path of ['/v1/candles/xaus/1h','/v1/operations','/v1/capacity'])
    assert.equal((await get(path)).status,403,path);
});
