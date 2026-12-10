import test from 'node:test';
import assert from 'node:assert/strict';
import worker, {xausTarget, xausCollectionFrame, xausTradingWindow, collectCandleSources,
  verifiedReaderReceipt, candleValidationReason} from './worker.mjs';
const h=3600000, t=24*h, now=t+5*h;
const p=(ts,open=2)=>({t:ts/1000,o:open,h:5,l:1,c:3});
const packet=(points,interval='1h')=>({symbol:'xau',label:'Gold (XAU/USD)',currency:'USD',interval,points});
test('XAUS preserves dated OHLC and accepts only complete four-hour source groups',()=>{
  const data=packet([p(t),p(t+h),p(t+2*h),p(t+3*h),p(t+4*h),p(t+5*h)]);
  const result=xausTarget([],data,now,'4h');
  assert.equal(result.rows.length,1);
  assert.equal(JSON.parse(result.rows[0]).openTime,t);
  assert.deepEqual(xausTarget(result.rows,data,now,'4h').changed,[]);
  assert.throws(()=>xausTarget([],packet([...data.points,p(t)]),now,'4h'));
  assert.throws(()=>xausTarget([],{...data,currency:'EUR'},now,'4h'));
  const revised=xausTarget(result.rows,packet([p(t,4),...data.points.slice(1)]),now,'4h');
  assert.deepEqual(revised.changed,[t]);
  assert.equal(JSON.parse(revised.rows[0]).open,4);
});

test('XAUS revisits closed candles on its existing single transfer slot', () => {
  const minutes = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  const selected = new Set();
  for (let i = 0; i < 10; i++) {
    const at = (10000 + i) * 60000;
    const heads = Object.entries(minutes).map(([frame, size]) => {
      const step = size * 60000;
      return {source_key:'xaus/' + frame, latest:Math.floor(at/step)*step-step};
    });
    if (i % 2 === 0) {
      heads[0].latest -= 60000;
      assert.equal(xausCollectionFrame(at, heads), '1m');
    } else {
      selected.add(xausCollectionFrame(at, heads));
      heads[4].latest -= 3600000;
      assert.equal(xausCollectionFrame(at, heads), '1h');
    }
  }
  assert.deepEqual([...selected].sort(), ['15m','1h','30m','4h','5m']);
});

test('XAUS fair single-slot rotation covers every continuously overdue subset', () => {
  const minutes = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  const frames = Object.keys(minutes);
  const firstMinute = Date.UTC(2026,11,7,8)/60000;
  for (let mask=1; mask<(1<<frames.length); mask++) {
    const overdue = frames.filter((_, index) => mask & (1<<index));
    for (let block=0; block<12; block++) {
      const selected = new Set();
      for (let offset=0; offset<10; offset++) {
        const at = (firstMinute+block*10+offset)*60000;
        const heads = frames.map(frame => {
          const step=minutes[frame]*60000;
          return {source_key:'xaus/'+frame,
            latest:Math.floor(at/step)*step-step-(overdue.includes(frame)?step:0)};
        });
        const frame=xausCollectionFrame(at,heads);
        assert.ok(frames.includes(frame));
        if (offset%2===0 && overdue.includes('1m')) assert.equal(frame,'1m');
        selected.add(frame);
      }
      for (const frame of overdue) {
        assert.ok(selected.has(frame), 'missing '+frame+' for '+overdue.join(',')+' block '+block);
      }
    }
  }
});

test('XAUS bounds continuously overdue selection gaps across block boundaries and changing due sets', () => {
  const minutes = {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  const frames = Object.keys(minutes);
  // Include ordinary and DST-transition season dates. These are scheduler
  // metadata fixtures, not market data or provider-call simulations.
  for (const start of [Date.UTC(2026,11,7,8),Date.UTC(2026,2,9,7),
                       Date.UTC(2026,9,26,7),Date.UTC(2026,10,2,8)]) {
    const alwaysSelected = frames.map(() => []);
    for (let offset=0; offset<120; offset++) {
      const at=start+offset*60000;
      const guaranteed=frames.map(() => true);
      for (let mask=1; mask<(1<<frames.length); mask++) {
        const heads=frames.map((frame,index) => {
          const step=minutes[frame]*60000;
          return {source_key:'xaus/'+frame,
            latest:Math.floor(at/step)*step-step-((mask&(1<<index))?step:0)};
        });
        const selected=xausCollectionFrame(at,heads);
        frames.forEach((frame,index) => {
          if ((mask&(1<<index)) && selected!==frame) guaranteed[index]=false;
        });
      }
      guaranteed.forEach((yes,index) => { if (yes) alwaysSelected[index].push(offset); });
    }
    alwaysSelected.forEach((slots,index) => {
      const bound=index===0?2:10;
      assert.ok(slots.length>0, frames[index]);
      assert.ok(slots[0]<bound && 119-slots.at(-1)<bound, frames[index]+' edge');
      for(let i=1;i<slots.length;i++)
        assert.ok(slots[i]-slots[i-1]<=bound, frames[index]+' interval '+(slots[i]-slots[i-1]));
    });
  }
});

test('XAUS trading window remains bounded in Zurich including summer/winter and weekend', () => {
  for (const [stamp, expected] of [
    ['2026-12-08T06:59:00Z',false],['2026-12-08T07:00:00Z',true],
    ['2026-12-08T20:59:00Z',true],['2026-12-08T21:00:00Z',false],
    ['2026-07-07T05:59:00Z',false],['2026-07-07T06:00:00Z',true],
    ['2026-07-07T19:59:00Z',true],['2026-07-07T20:00:00Z',false],
    ['2026-12-12T12:00:00Z',false],['2026-12-13T12:00:00Z',false]
  ]) assert.equal(xausTradingWindow(Date.parse(stamp)), expected, stamp);
});

test('each existing source branch completes independently even if its peer rejects', async () => {
  const at=Date.parse('2026-12-08T18:00:00Z');
  for (const fail of ['none','biquote','xaus']) {
    const calls=[];
    const collectors=Object.fromEntries(['biquote','xaus'].map(key=>[key,async (env,now)=>{
      calls.push([key,now]); if (fail===key) throw Error(key);
      // A stale primary may simply return without collecting.
    }]));
    const work=collectCandleSources({CANDLE_EXTERNAL_XAUS:'1'},at,collectors);
    if(fail==='none') await work;
    else await assert.rejects(work, error=>error instanceof AggregateError && error.errors.length===1);
    assert.deepEqual(calls,[['biquote',at],['xaus',at]]);
  }
  const called=[];
  const collectors={biquote:async()=>called.push('biquote'),xaus:async()=>called.push('xaus')};
  await collectCandleSources({CANDLE_EXTERNAL_XAUS:'0'},at,collectors);
  await collectCandleSources({CANDLE_EXTERNAL_XAUS:'1'},Date.parse('2026-12-08T21:00:00Z'),collectors);
  await collectCandleSources({CANDLE_EXTERNAL_XAUS:'1'},Date.parse('2026-12-12T12:00:00Z'),collectors);
  assert.deepEqual(called,['biquote','biquote','biquote']);
});

test('real scheduled dispatcher gives XAUS its one transfer when primary is stale or unreachable', async t => {
  const at=Date.parse('2026-12-08T18:00:00Z');
  let mode='stale', urls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    const parsed=new URL(url);
    urls.push(parsed.host);
    if(parsed.host==='biquote.io' && mode==='stale')
      return Response.json({symbol:'XAUUSD',marketState:'open',stale:true,lastQuoteAt:new Date(at).toISOString()});
    // Intentionally reject the transport before any archive write.
    return new Response(null,{status:503});
  });
  const env={CANDLE_EXTERNAL_FRAMES:'1',CANDLE_EXTERNAL_XAUS:'1',DB:{
    withSession(mode) {
      assert.equal(mode,'first-primary');
      return {prepare(sql){
        assert.match(sql,/^SELECT source_key,latest .*source_key LIKE 'xaus\/%'/);
        return {all:async()=>({results:[]})};
      }};
    }
  }};
  for (mode of ['stale','unreachable']) {
    urls=[];
    const work=[];
    await worker.scheduled({cron:'* * * * *',scheduledTime:at},env,{waitUntil:p=>work.push(p)});
    assert.equal(work.length,1);
    await assert.rejects(work[0], 'Both source failures remain visible to the worker');
    assert.equal(urls.filter(u=>u==='biquote.io').length,1);
    assert.equal(urls.filter(u=>u==='xaus.com').length,1);
    assert.equal(urls.length,2);
  }
});


test('scheduled candle failures retain the original rejection and log only bounded phase metadata', async t => {
  const at=Date.parse('2026-12-09T09:20:00Z');
  let mode='head', logs=[], calls=[];
  const privateMessage='not-for-logs: provider payload / token / URL';
  const failure=new TypeError(privateMessage);
  t.mock.method(console,'error',(...args)=>logs.push(args));
  t.mock.method(globalThis,'fetch',async url=>{
    const host=new URL(url).host;
    calls.push(host);
    if(host==='biquote.io') {
      if(mode==='quote') throw failure;
      return Response.json({symbol:'XAUUSD',marketState:'open',stale:true,lastQuoteAt:new Date(at).toISOString()});
    }
    if(mode==='packet') throw failure;
    throw new Error('unexpected provider call');
  });
  const env={CANDLE_EXTERNAL_FRAMES:'1',CANDLE_EXTERNAL_XAUS:'1',DB:{
    withSession() { return {prepare(sql){
      assert.match(sql,/^SELECT source_key,latest .*source_key LIKE 'xaus\/%'/);
      return {all:async()=>{if(mode==='head')throw failure;return {results:[]};}};
    }}; }
  }};
  for (mode of ['head','packet','quote']) {
    logs=[];calls=[];
    const work=[];
    await worker.scheduled({cron:'* * * * *',scheduledTime:at},env,{waitUntil:p=>work.push(p)});
    assert.equal(work.length,1);
    await assert.rejects(work[0], error=>error instanceof AggregateError &&
      error.errors.includes(failure));
    const expected=mode==='head'?{source:'xaus',frame:null,phase:'head'}:
      mode==='packet'?{source:'xaus',frame:'1m',phase:'packet'}:{source:'biquote',frame:null,phase:'quote'};
    assert.ok(logs.some(([name,meta])=>name==='BOB_CANDLE_COLLECTION_FAILED' &&
      Object.keys(meta).sort().join(',')==='errorClass,frame,phase,scheduledTime,source' &&
      meta.errorClass==='TypeError' && meta.scheduledTime===at &&
      Object.entries(expected).every(([k,v])=>meta[k]===v)));
    assert.ok(!JSON.stringify(logs).includes(privateMessage));
    assert.equal(calls.filter(h=>h==='biquote.io').length,1);
    assert.equal(calls.filter(h=>h==='xaus.com').length,mode==='head'?0:1);
    assert.ok(logs.length <= 2);
  }
  mode='head'; logs=[]; calls=[];
  const ok=[];
  await worker.scheduled({cron:'* * * * *',scheduledTime:at},{...env,CANDLE_EXTERNAL_XAUS:'0'}, {waitUntil:p=>ok.push(p)});
  await Promise.all(ok);
  assert.deepEqual(calls,['biquote.io']);
  assert.deepEqual(logs,[]);
});


test('validation diagnostics classify only allowlisted reasons without exposing error text', () => {
  assert.equal(candleValidationReason('validation',new Error('Unexpected XAUS series')),
    'unexpected-series');
  assert.equal(candleValidationReason('validation',new Error('Missing or regressing closed series')),
    'missing-or-regressing');
  assert.equal(candleValidationReason('validation',new Error('External series requires bounded catch-up')),
    'bounded-catch-up');
  assert.equal(candleValidationReason('validation',new Error('private provider payload / URL / token')),
    'other');
  for (const message of ['constructor','toString','__proto__','hasOwnProperty'])
    assert.equal(candleValidationReason('validation',new Error(message)),'other',message);
  for (const error of [null,undefined,{message:1},{message:null},{message:{private:true}}])
    assert.equal(candleValidationReason('validation',error),'other');
  assert.equal(candleValidationReason('packet',new Error('Unexpected XAUS series')),undefined);
});

test('reader acknowledges only the already committed original 4h window',()=>{
  const data=packet([p(t),p(t+h),p(t+2*h),p(t+3*h),p(t+4*h),p(t+5*h)]);
  const rows=xausTarget([],data,now,'4h').rows;
  const baseline={head:{revision:7},rows};
  const matched=xausTarget(rows,data,now,'4h');
  assert.equal(verifiedReaderReceipt('xaus/4h',baseline,matched).revision,7);
  const corrected=packet([p(t,3),...data.points.slice(1)]);
  assert.throws(()=>verifiedReaderReceipt('xaus/4h',baseline,xausTarget(rows,corrected,now,'4h')));
});
