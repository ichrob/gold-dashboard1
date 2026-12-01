import test from 'node:test';
import assert from 'node:assert/strict';
import {xausTarget} from './worker.mjs';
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
