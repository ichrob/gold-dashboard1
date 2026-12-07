import test from 'node:test';
import assert from 'node:assert/strict';
import {xausTarget, xausCollectionFrame} from './worker.mjs';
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
