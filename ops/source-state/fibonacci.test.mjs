import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import {fibonacciCrossings} from './worker.mjs';

test('external crossings produce the original checkpoints, alert IDs and outage behaviour',()=>{
  const step=300000, now=1710000000000;
  const levels={r382:2010,r500:2012,r618:2014,r786:2016,e1272:2018,e1618:2020};
  for(const direction of ['LONG','SHORT']) {
    for(const offset of [0,1,5]) {
      const monitor={tradeId:'private',timeframe:'5m',direction,instrument:'XAU/USD',
        processedAt:now-step*(offset===1?20:4),previousClose:2000,levels,notifiedLevels:{}};
      const bars=[2008,2022,2001].map((close,i)=>({openTime:now-step*(3+offset-i),close,isOpen:false,instrument:'XAU/USD'}));
      const reply=fibonacciCrossings(monitor,bars,now);
      const py=spawnSync('python',['-c',`import json,sys
import fibonacci_monitor as f
m,b,r,t=json.load(sys.stdin); old=f.advance_monitor(m,b,t); new=f.unpack_result(m,r,t)[:3]
assert new==old, (new,old)`],{cwd:fileURLToPath(new URL('../../',import.meta.url)),input:JSON.stringify([monitor,bars,reply,now]),encoding:'utf8'});
      assert.equal(py.status,0,py.stderr);
    }
  }
});
