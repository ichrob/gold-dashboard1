import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import test from 'node:test';
import {externalMtf} from './worker.mjs';

test('external MTF matches the scanner calculation on identical closed bars',()=>{
  const frame='5m',step=300000,start=1710000000000;
  for(const [count,age,gap] of [[240,step,false],[240,step*3,false],[40,step,false],[200,step,true],[105,step,false]]) {
    const rows=Array.from({length:count},(_,i)=>{
      const close=2000+Math.sin(i/9)*5+i*(count===105?-0.12:0.04);
      return {instrument:'XAU/USD',openTime:start+(i+(gap&&i===count-1?1:0))*step,
        isOpen:false,open:close,high:close+1,low:close-1,close};
    });
    const now=rows.at(-1).openTime+age;
    const py=spawnSync('python',['-c',`
import ast,json,math,sys
from types import SimpleNamespace
rows,tf,now=json.load(sys.stdin)
time=SimpleNamespace(time=lambda: now/1000)
tree=ast.parse(open(sys.argv[1]).read());tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('_ema','_rsi','_mtf_score')]
exec(compile(tree,'server.py','exec'));print(json.dumps(_mtf_score(rows,tf)))
`,fileURLToPath(new URL('../../server.py',import.meta.url))],{input:JSON.stringify([rows,frame,now]),encoding:'utf8'});
    assert.equal(py.status,0,py.stderr);
    assert.deepEqual(externalMtf(rows.map(b=>JSON.stringify(b)),frame,now),JSON.parse(py.stdout));
  }
});
