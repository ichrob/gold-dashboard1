import assert from 'node:assert/strict';
import test from 'node:test';
import {biquoteHourTarget} from './worker.mjs';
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
test('scheduled acquisition reads only BiQuote and verifies the changed D1 rows',async(t)=>{
  const db=new DatabaseSync(':memory:');
  t.after(()=>db.close());
  const schema=readFileSync(new URL('../../cloudflare_candle_delta.py',import.meta.url),'utf8').split('SCHEMA = (')[1].split('\n)')[0];
  for(const [,sql] of schema.matchAll(/"""([\s\S]*?)"""/g)) db.exec(sql);
  const session={prepare:sql=>({bind:(...args)=>({all:()=>({results:db.prepare(sql).all(...args)}),first:()=>db.prepare(sql).get(...args)})}),
    batch:statements=>{db.exec('BEGIN');try{const result=statements.map(s=>s.all());db.exec('COMMIT');return result;}catch(e){db.exec('ROLLBACK');throw e;}}};
  const env={DB:{withSession:()=>session},WRITE_TOKEN:'test',CANDLE_CHECKPOINT_WRITES:'1',CANDLE_EXTERNAL_H1:'1'};
  const base=biquoteHourTarget([],packet([bar(0)]),now).rows;
  const body=JSON.stringify({previous:[],rows:base,revision:0});
  assert.equal((await worker.fetch(new Request('https://example.invalid/v1/candles/biquote/1h',{method:'PUT',
    body,headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}}),env,{})).status,200);
  t.mock.method(Date,'now',()=>now);
  const urls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    urls.push(url);
    return Response.json(url.endsWith('/api/XAUUSD')?{symbol:'XAUUSD',marketState:'open',stale:false,lastQuoteAt:new Date(now).toISOString()}:packet([bar(0),bar(1)]));
  });
  const pending=[];
  await worker.scheduled({cron:'33 * * * 1-5',scheduledTime:now},env,{waitUntil:p=>pending.push(p)});
  await Promise.all(pending);
  assert.deepEqual(urls,['https://biquote.io/api/XAUUSD','https://biquote.io/api/XAUUSD/ohlc?interval=1h&limit=1000']);
  assert.deepEqual({...db.prepare('SELECT revision,row_count FROM bob_candle_d1_head_v1').get()},{revision:2,row_count:2});
});
