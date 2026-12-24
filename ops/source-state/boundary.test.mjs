import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {classicTradingMinute,classicCronMinute} from './classic-dispatch.mjs';

const code=readFileSync(new URL('./worker.mjs',import.meta.url),'utf8');
const steps={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
const start=Date.parse('2026-12-11T12:30:00Z'), hour=start+1800000;
function harness(close,opts={}) {
  let clock=close+2000, reads=0, checked=0, concurrent=0, peak=0;
  const calls=[], sleeps=[], env={CLASSIC_CAMPAIGN_ENABLED:'1',CLASSIC_MODEL_MODE:'1',
    DB:{withSession:where=>{
      assert.equal(where,'first-primary');
      return {prepare:sql=>{
        assert.match(sql,/^SELECT source_key,latest FROM bob_candle_d1_head_v1/);
        return {all:async()=>{
          ++reads;
          if (reads===1)for(const f of opts.delivered||[]) heads[f]=close-steps[f]*60000;
          if (reads===2) {
            clock+=opts.readDelay||0;
            for (const f of opts.arrived||[]) heads[f]=close-steps[f]*60000;
          }
          return {results:Object.entries(heads).map(([f,latest])=>({source_key:'biquote/'+f,latest}))};
        }};
      }};
    }}};
  const heads=Object.fromEntries(Object.entries(steps).map(([f,n])=>[f,(Math.floor((close-1)/(60000*n))-1)*60000*n]));
  if(opts.old) heads[opts.old]-=steps[opts.old]*60000;
  if(opts.disabled) env.CLASSIC_MODEL_MODE='0';
  // Run the exact production task with local clock and sealed provider/DB doubles.
  const ctx={classicTradingMinute,classicCronMinute,candleClock:steps,Date:{now:()=>clock},
    setTimeout:(fn,ms)=>{sleeps.push(ms);clock+=ms+(opts.late||0);fn()},
    scheduledCandleStep:(_,s,f,p,run)=>run(),
    freshBiQuote:async()=>{++checked;
      if(checked<=(opts.timeouts||0)){clock+=opts.timeoutMs||10000;throw Object.assign(Error('timeout'),{name:'TimeoutError'})}
      return opts.closed?false:clock-(opts.age||0)},
    collectFrame:async(e,f,m,s,c,o,scheduled)=>{
      assert.equal(e,env);assert.equal(m,true);assert.equal(s,'biquote');
      assert.equal(c,null);assert.equal(o,null);assert.equal(scheduled%60000,2000);
      calls.push([f,clock-close]);peak=Math.max(peak,++concurrent);
      await Promise.resolve(); --concurrent;
      if (f===opts.fail) throw Error('original collection failed');
      const step=60000*steps[f];
      heads[f]=(Math.floor(clock/step)-1)*step;
    }};
  const block=code.slice(code.indexOf('export function dueFrames'),code.indexOf('// Keep the backup source independent'));
  const run=runInNewContext(block.replace('export function dueFrames','function dueFrames')+'\ncollectBiQuoteFrames',ctx);
  return {calls,sleeps,heads,stats:()=>({reads,checked,peak}),
    tick:async(offset=0)=>{clock=close+2000+offset; await run(env,clock)}};
}
test('half hour and hour: previous delayed 30m and H1 moved before retry, no repeated requests',async()=>{
  for(const close of [start,hour]){
    const h=harness(close);
    await h.tick();
    assert.deepEqual(h.calls.map(x=>x[0]),['1m','5m','15m','30m',...(close===hour?['1h']:[])]);
    assert.ok(h.calls.slice(3).every(x=>x[1]===24000));
    await h.tick(60000);
    assert.deepEqual(h.calls.at(-1),['1m',62000]);
    assert.ok(h.calls.length<=6);
    assert.deepEqual(h.stats(),{reads:3,checked:2,peak:3});
  }
});
test('shared delivery and late database reads cancel reserved work',async()=>{
  for(const opts of [{arrived:['30m','1h']},{late:6000},{readDelay:6000},{age:49000}]){
    const h=harness(hour,opts);await h.tick();
    assert.deepEqual(h.calls.map(x=>x[0]),['1m','5m','15m']);
  }
  const h=harness(hour,{arrived:['30m']});await h.tick();
  assert.deepEqual(h.calls.map(x=>x[0]),['1m','5m','15m','1h']);
});
test('closed quote, older backlog, mode off, ordinary minutes, holiday and weekend',async()=>{
  const closed=harness(start,{closed:true});await closed.tick();assert.equal(closed.calls.length,0);
  for(const [time,opts] of [[start,{old:'30m'}],[hour,{disabled:true}],[start+900000,{}],
      [Date.parse('2026-12-11T22:30Z'),{}],[Date.parse('2026-12-24T12:30Z'),{}],[Date.parse('2026-12-12T12:30Z'),{}]]){
    const h=harness(time,opts);await h.tick();
    assert.equal(h.calls.length,3);assert.equal(h.sleeps.length,0);assert.equal(h.stats().reads,1);
  }
});
test('bounded conflicts: at most six across adjacent minutes, keep 1m when all slow series due',async()=>{
  for(const t of [start,hour,hour-3600000]){
    const h=harness(t);await h.tick();
    for (const f of Object.keys(steps)) h.heads[f]=t-9*3600000;
    await h.tick(60000);
    assert.ok(h.calls.length<=6);
    assert.ok(h.calls.some(([f,at])=>f==='1m'&&at===62000));
    assert.ok(h.stats().peak<=3);
  }
});
test('all errors retain failure status and never trigger a second attempt',async()=>{
  for (const f of ['1m','30m']) {
    const h=harness(start,{fail:f});await assert.rejects(h.tick(),/External candle collection failed/);
    assert.equal(h.calls.filter(([name])=>name===f).length,1);
    if(f==='1m')assert.equal(h.calls.length,3);
  }
});

test('one timed-out close quote uses a frame slot, never a third quote or a bypass',async()=>{
  for(const close of [start,hour]){
    const h=harness(close,{timeouts:1});await h.tick();
    assert.equal(h.stats().checked,2);
    assert.deepEqual(h.calls.map(x=>x[0]),close===hour?['1m','5m','15m','30m']:['1m','5m','15m']);
    await h.tick(60000);
    assert.ok(h.stats().checked+h.calls.length<=8);
  }
  const fail=harness(start,{timeouts:2});await assert.rejects(fail.tick(),/timeout/);
  assert.deepEqual(fail.calls,[]);assert.equal(fail.stats().checked,2);
  const late=harness(hour,{timeouts:1,timeoutMs:15000});await assert.rejects(late.tick(),/timeout/);
  assert.equal(late.stats().checked,1);
  const ordinary=harness(start+60000,{timeouts:1});await assert.rejects(ordinary.tick(),/timeout/);
  assert.equal(ordinary.stats().checked,1);
  const closed=harness(start,{timeouts:1,closed:true});await closed.tick();assert.deepEqual(closed.calls,[]);
});

test('a timeout does not suppress slow frames if shared originals already covered fast frames',async()=>{
  const h=harness(start,{timeouts:1,delivered:['1m','5m','15m']});
  await h.tick();assert.deepEqual(h.calls,[['30m',12000]]);assert.equal(h.stats().checked,2);
  const full=harness(hour,{timeouts:1,delivered:['1m','5m','15m','30m','1h']});
  await full.tick();assert.deepEqual(full.calls,[]);
});
